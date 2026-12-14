"""
Turn phone recordings into text: opus -> 16 kHz wav -> GigaAM v4 e2e RNNT + VAD -> JSONL.

Usage:
    python pipeline.py            # process everything new, then exit
    python pipeline.py --watch    # stay alive, process chunks as they arrive
    python pipeline.py --pull     # pull new files from the phone over adb first
    python pipeline.py --all      # reprocess every file

Phone files: /sdcard/rec/YYYYMMDD-HHMMSS.opus
Output: <ASR_HOME>/transcripts/YYYY-MM-DD.jsonl
"""
import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ProcessPoolExecutor, as_completed

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import time
import wave
import numpy as np
import backup
import speaker
import config
import junk
import voicecache

LOCK = str(config.ROOT / "pipeline.lock")
SRC = str(config.AUDIO)
OUT = str(config.TRANS)
STATE = str(config.STATE)
PHONE_OFFSET = str(config.PHONE_OFFSET)
FFMPEG = config.FFMPEG

NAME_RE = re.compile(r"^(\d{8})-(\d{6})\.opus$")

MODEL = config.ASR_MODEL
QUANT = config.ASR_QUANT
VAD_OPTS = {"min_silence_duration_ms": 450, "speech_pad_ms": 30}

# A chunk in `rec` is complete the moment it appears: the phone writes to
# rec_tmp and moves the finished file. So a couple of seconds is enough.
AGE_BATCH = 120
AGE_WATCH = 3
WATCH_INTERVAL = 4
WATCH_LOCK = str(config.ROOT / "watch.lock")
# Backlog threshold: a single live chunk is cheaper in-process (the model is
# already loaded); several waiting chunks after a PC-off period use workers.
PARALLEL_MIN = 6

# English fillers produced by the multilingual model -> Russian equivalents
FILLERS = {
    "mm-hmm": "Угу.", "mhm": "Угу.", "uh-huh": "Угу.", "uh": "Э.", "um": "Э.",
    "okay": "Ок.", "ok": "Ок.", "yeah": "Да.", "yes": "Да", "no": "Нет.",
    "er": "Э.", "ah": "А.", "oh": "О.", "ohh": "О.", "hmm": "М-м.", "mm": "М-м.",
}
CYR = re.compile(r"[А-Яа-яЁё]")

_model = None
_vad = None


def get_model():
    """Load the ASR model once, even when the pipeline runs in a loop."""
    global _model, _vad
    if _model is None:
        import onnx_asr
        _model = onnx_asr.load_model(MODEL, quantization=QUANT)
        _vad = onnx_asr.load_vad("silero-vad")
    return _model, _vad


def pull():
    os.makedirs(SRC, exist_ok=True)
    subprocess.run(config.adb_args() + ["pull", "/sdcard/rec/.", SRC],
                   check=False, capture_output=True)


def load_state():
    if os.path.exists(STATE):
        with open(STATE, encoding="utf-8") as f:
            return set(json.load(f))
    return set()


def save_state(done):
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(sorted(done), f, ensure_ascii=False, indent=0)
    config.replace_retry(tmp, STATE)


def file_start(name):
    m = NAME_RE.match(name)
    if not m:
        return None
    return dt.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")


def acquire_lock():
    """Atomic lock file: O_EXCL, with stale-takeover for dead owners."""
    for _ in range(2):
        try:
            fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return True
        except FileExistsError:
            try:
                with open(LOCK, encoding="utf-8") as f:
                    owner = int((f.read().strip() or "0"))
            except Exception:
                owner = 0
            try:
                age = time.time() - os.path.getmtime(LOCK)
            except OSError:
                return False
            # a lock left by a crashed/rebooted process must not block the
            # watcher for hours: the owner PID tells us at once
            if owner and config.pid_alive(owner):
                return False
            if not owner and age < 7200:
                return False
            try:
                os.remove(LOCK)
            except OSError:
                return False
        except OSError:
            return False
    return False


def files_in_transcript(path):
    """Chunk names already present in a day file (dedup / crash recovery)."""
    names = set()
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    name = json.loads(line).get("file")
                except Exception:
                    continue
                if name:
                    names.add(name)
    except OSError:
        pass
    return names


def clean_text(t):
    t = re.sub(r"\s+", " ", t).strip()
    low = t.lower().strip(" .,!?-")
    if low in FILLERS and not CYR.search(t):
        t = FILLERS[low]
    t = re.sub(r"\s+([,.!?;:])", r"\1", t)
    t = re.sub(r"([,.!?;:])([А-Яа-яЁёA-Za-z0-9])", r"\1 \2", t)
    return t


def update_phone_offset():
    try:
        out = subprocess.run(config.adb_args() + ["shell", "date", "+%z"],
                             capture_output=True, text=True, timeout=8).stdout.strip()
        if out and out[0] in "+-" and len(out) >= 5:
            mins = (1 if out[0] == "+" else -1) * (int(out[1:3]) * 60 + int(out[3:5]))
            with open(PHONE_OFFSET, "w", encoding="ascii") as f:
                f.write(str(mins))
    except Exception:
        pass


def wav_samples(wav):
    with wave.open(wav, "rb") as w:
        sr = w.getframerate()
        raw = w.readframes(w.getnframes())
    audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    return audio, sr


def denoise_plan(mode=None):
    """Return (ffmpeg_filter, cwd) for the temp ASR copy, or None for raw audio.

    "rnnoise" uses the RNNoise model (48 kHz, then back to 16 kHz for GigaAM);
    "gentle" is highpass + afftdn without any model. Originals stay untouched
    and speaker embeddings are still computed from the raw decode.
    """
    mode = (config.DENOISE if mode is None else mode) or "off"
    if mode == "rnnoise":
        model = config.DENOISE_MODEL
        if not model.exists():
            return None
        # arnndn parses ':' in its options, so run ffmpeg from the model folder
        # with a bare file name (a Windows drive letter in the path breaks it).
        af = ("aresample=48000,arnndn=m=%s:mix=%s,aresample=16000"
              % (model.name, config.DENOISE_MIX))
        return af, str(model.parent)
    if mode == "gentle":
        return "highpass=f=80,afftdn=nr=8:nf=-48:tn=1", None
    return None


def _decode(src, out, af=None, cwd=None):
    cmd = [FFMPEG, "-y", "-loglevel", "error", "-i", src]
    if af:
        cmd += ["-af", af]
    cmd += ["-ar", "16000", "-ac", "1", out]
    r = subprocess.run(cmd, capture_output=True, cwd=cwd)
    return r.returncode == 0 and os.path.exists(out)


_denoise_warned = False


def transcribe_chunk(name, src, model, vad):
    """Decode, recognise and embed one chunk.

    Returns [(rec, vector_bytes_or_None, cache_key_or_None)]. No SQLite or
    transcript writes happen here, so the same function runs in-process for a
    live chunk and in backlog worker processes. If denoising is enabled, only
    the temporary ASR wav is filtered; raw audio feeds the voice embedding.
    """
    global _denoise_warned
    with tempfile.TemporaryDirectory() as td:
        raw_wav = os.path.join(td, "raw.wav")
        if not _decode(src, raw_wav):
            raise RuntimeError("ffmpeg failed")
        asr_wav = raw_wav
        plan = denoise_plan()
        if plan:
            clean_wav = os.path.join(td, "a.wav")
            if _decode(src, clean_wav, af=plan[0], cwd=plan[1]):
                asr_wav = clean_wav
            elif not _denoise_warned:
                _denoise_warned = True
                print(f"{time.strftime('%H:%M:%S')} WARN denoise failed, using raw audio", flush=True)
        elif (config.DENOISE == "rnnoise" and not _denoise_warned
              and not config.DENOISE_MODEL.exists()):
            _denoise_warned = True
            print(f"{time.strftime('%H:%M:%S')} WARN denoise model missing, using raw audio", flush=True)
        segs = list(model.with_vad(vad, **VAD_OPTS).recognize(asr_wav))
        audio, sr = wav_samples(raw_wav)

    start = file_start(name)
    rules = junk.learned_set()
    items = []
    for s in segs:
        text = clean_text(s.text)
        # empty output and Latin-only hallucinations on noise or TV
        if not text:
            continue
        if not CYR.search(text) and re.search(r"[A-Za-z]", text):
            continue
        t0 = (start + dt.timedelta(seconds=float(s.start))).isoformat(timespec="milliseconds")
        t1 = (start + dt.timedelta(seconds=float(s.end))).isoformat(timespec="milliseconds")
        a = int(float(s.start) * sr)
        b = int(float(s.end) * sr)
        v = speaker.embed(audio[a:b])
        rec = {"file": name, "start": t0, "end": t1, "text": text}
        if junk.is_junk(text, rules):
            # keep the raw row for audit, but it is not shown/counted/exported
            rec["hidden"] = True
            rec["junk"] = "short"
        vec = v.tobytes() if v is not None else None
        items.append((rec, vec, voicecache.offsets(t0, t1, name)))
    return items


def _init_worker():
    get_model()


def _worker_chunk(payload):
    name, src = payload
    try:
        model, vad = get_model()
        return {"name": name, "items": transcribe_chunk(name, src, model, vad), "error": None}
    except Exception as e:
        return {"name": name, "items": [], "error": str(e)[:200]}


def worker_count(todo_len, configured=None):
    """How many worker processes to use for this batch.

    Auto mode only fans out for a real backlog; a live chunk stays in the
    watcher process whose model is already loaded.
    """
    if todo_len <= 1:
        return 1
    if configured is None:
        configured = config.ASR_WORKERS
    if configured and int(configured) > 0:
        return max(1, min(int(configured), todo_len))
    if todo_len < PARALLEL_MIN:
        return 1
    auto = min(3, max(1, (os.cpu_count() or 2) // 4))
    return max(1, min(auto, todo_len))


def ok_line(name, items):
    hidden = sum(1 for rec, _vec, _key in items if rec.get("hidden"))
    suffix = f" ({hidden} junk hidden)" if hidden else ""
    return f"{time.strftime('%H:%M:%S')} OK {name}: {len(items)} segments{suffix}"


def commit_items(name, items, existing, done):
    """Append one chunk's rows, cache vectors and mark the chunk done."""
    start = file_start(name)
    day_path = os.path.join(OUT, start.strftime("%Y-%m-%d.jsonl"))
    if day_path not in existing:
        existing[day_path] = files_in_transcript(day_path)
    profile = speaker.load_profile()
    embeddings = []
    with open(day_path, "a", encoding="utf-8") as f:
        for rec, vec, key in items:
            if vec:
                arr = np.frombuffer(vec, dtype=np.float32)
                sim = speaker.similarity_to(profile, arr)
                if sim is not None:
                    rec["sim"] = round(sim, 3)
                if key:
                    embeddings.append((key, vec))
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    if embeddings:
        try:
            voicecache.save_bytes(embeddings)
        except Exception as e:
            print(f"{time.strftime('%H:%M:%S')} WARN embeddings not cached for {name}: {e}", flush=True)
    existing[day_path].add(name)
    done.add(name)
    save_state(done)


def run_once(pull_first=False, reprocess_all=False, min_age=AGE_BATCH, workers=None):
    """One pass over the new chunks. Returns how many files were processed."""
    if not acquire_lock():
        return 0

    try:
        update_phone_offset()

        if pull_first:
            pull()

        os.makedirs(OUT, exist_ok=True)
        done = load_state()

        files = sorted(f for f in os.listdir(SRC) if NAME_RE.match(f))

        if reprocess_all:
            done = set()
            days = {file_start(f).strftime("%Y-%m-%d") for f in files if file_start(f)}
            for d in sorted(days):
                open(os.path.join(OUT, d + ".jsonl"), "w", encoding="utf-8").close()
            save_state(done)

        # skip files touched a moment ago: they may still be syncing
        now = time.time()
        stable = [f for f in files if now - os.path.getmtime(os.path.join(SRC, f)) > min_age]
        todo = [f for f in stable if f not in done]
        if not todo:
            return 0

        existing = {}
        pending = []
        for name in todo:
            day_path = os.path.join(OUT, file_start(name).strftime("%Y-%m-%d.jsonl"))
            if day_path not in existing:
                existing[day_path] = files_in_transcript(day_path)
            if name in existing[day_path]:
                # already transcribed: state was lost or rows were restored
                done.add(name)
                save_state(done)
                print(f"{time.strftime('%H:%M:%S')} SKIP {name}: already in transcript", flush=True)
                continue
            pending.append(name)
        todo = pending
        if not todo:
            return 0

        jobs = worker_count(len(todo), workers)
        if jobs > 1:
            print(f"{time.strftime('%H:%M:%S')} backlog {len(todo)} chunks: {jobs} workers", flush=True)
            with ProcessPoolExecutor(max_workers=jobs, initializer=_init_worker) as ex:
                futures = {ex.submit(_worker_chunk, (name, os.path.join(SRC, name))): name
                           for name in todo}
                for fut in as_completed(futures):
                    name = futures[fut]
                    try:
                        res = fut.result()
                    except Exception as e:
                        res = {"name": name, "items": [], "error": str(e)[:200]}
                    if res.get("error"):
                        print(f"{time.strftime('%H:%M:%S')} SKIP {name}: {res['error']}", flush=True)
                        continue
                    items = res["items"]
                    commit_items(name, items, existing, done)
                    print(ok_line(name, items), flush=True)
        else:
            model, vad = get_model()
            for name in todo:
                try:
                    items = transcribe_chunk(name, os.path.join(SRC, name), model, vad)
                except Exception as e:
                    print(f"{time.strftime('%H:%M:%S')} SKIP {name}: {e}", flush=True)
                    continue
                commit_items(name, items, existing, done)
                print(ok_line(name, items), flush=True)
        try:
            config.prune_cache()
        except Exception:
            pass
        try:
            backup.maybe_backup()
        except Exception:
            pass
        try:
            import s3backup
            s3backup.maybe_spawn()
        except Exception:
            pass
        return len(todo)
    finally:
        try:
            os.remove(LOCK)
        except OSError:
            pass


def watch_takeover():
    """Only one watcher at a time: a second one exits instead of doubling CPU and RAM."""
    try:
        fd = os.open(WATCH_LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return True
    except FileExistsError:
        try:
            with open(WATCH_LOCK, encoding="utf-8") as f:
                owner = int((f.read().strip() or "0"))
        except Exception:
            owner = 0
        try:
            age = time.time() - os.path.getmtime(WATCH_LOCK)
        except OSError:
            age = 1e9
        if owner and config.pid_alive(owner) and age <= 180:
            return False
        if not owner and age <= 180:
            return False
        try:
            os.remove(WATCH_LOCK)
            return watch_takeover()
        except OSError:
            return False
    except OSError:
        return True


def main():
    config.open_log()
    ap = argparse.ArgumentParser()
    ap.add_argument("--pull", action="store_true")
    ap.add_argument("--all", action="store_true", help="reprocess every file")
    ap.add_argument("--watch", action="store_true", help="stay alive and process chunks as they arrive")
    args = ap.parse_args()

    if not args.watch:
        run_once(args.pull, args.all)
        return

    if not watch_takeover():
        print("another watcher is already running")
        return 3

    print(f"{time.strftime('%H:%M:%S')} watching {SRC} every {WATCH_INTERVAL}s"
          + (f" (denoise={config.DENOISE})" if config.DENOISE not in ("", "off") else ""), flush=True)
    stop = threading.Event()

    def heartbeat():
        # keep watch.lock fresh even while a long backlog run is in progress
        while not stop.wait(5):
            try:
                os.utime(WATCH_LOCK, None)
            except OSError:
                pass

    threading.Thread(target=heartbeat, daemon=True).start()
    try:
        while True:
            try:
                os.utime(WATCH_LOCK)
                run_once(args.pull, args.all, min_age=AGE_WATCH)
            except Exception as e:
                print(f"{time.strftime('%H:%M:%S')} ERR {e}", flush=True)
            time.sleep(WATCH_INTERVAL)
    finally:
        stop.set()
        try:
            os.remove(WATCH_LOCK)
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main() or 0)
