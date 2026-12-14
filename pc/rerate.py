"""Recompute voice similarity for transcripts that were saved without a profile.

The pipeline writes `sim` only when a voice profile exists. After the first
enrollment, older rows keep `sim: null`, so the dashboard shows dashes and the
"my voice only" filter hides everything. This script fills those values in.

Run manually:
    python rerate.py
"""
import datetime as dt
import glob
import json
import os
import re
import subprocess
import time
import wave

import numpy as np

import config
import speaker

NAME_RE = re.compile(r"^(\d{8})-(\d{6})\.opus$")
STATE = config.ROOT / "rerate.state.json"
LOCK = config.ROOT / "rerate.lock"
PIPELINE_LOCK = config.ROOT / "pipeline.lock"


def write_state(running, done=0, total=0):
    data = {"running": running, "done": done, "total": total, "at": time.time()}
    tmp = str(STATE) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, STATE)


def wait_for_pipeline(limit=120):
    """Do not rewrite transcripts while the pipeline is appending to them."""
    deadline = time.time() + limit
    while time.time() < deadline:
        if not os.path.exists(PIPELINE_LOCK):
            return True
        try:
            if time.time() - os.path.getmtime(PIPELINE_LOCK) > 7200:
                return True
        except OSError:
            return True
        time.sleep(1)
    return False


def wav_for(name):
    config.CACHE.mkdir(parents=True, exist_ok=True)
    out = config.CACHE / (name + ".wav")
    if out.exists():
        return out
    src = config.AUDIO / name
    if not src.exists():
        return None
    r = subprocess.run(
        [config.FFMPEG, "-y", "-loglevel", "error", "-i", str(src),
         "-ar", "16000", "-ac", "1", str(out)],
        capture_output=True,
    )
    return out if r.returncode == 0 and out.exists() else None


def slice_audio(wav, t0, t1):
    with wave.open(str(wav), "rb") as w:
        sr = w.getframerate()
        w.setpos(max(0, int(t0 * sr)))
        raw = w.readframes(max(0, int((t1 - t0) * sr)))
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def offsets(row):
    m = NAME_RE.match(row["file"])
    if not m:
        return None
    file_start = dt.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
    a = (dt.datetime.fromisoformat(row["start"]) - file_start).total_seconds()
    b = (dt.datetime.fromisoformat(row["end"]) - file_start).total_seconds()
    return a, b


def row_key(r):
    return (r.get("file"), r.get("start"), r.get("end"))


def acquire_pipeline_lock(limit=300):
    """Short exclusive hold on the pipeline lock, so no rows are appended mid-merge."""
    deadline = time.time() + limit
    while time.time() < deadline:
        try:
            fd = os.open(PIPELINE_LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return True
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(PIPELINE_LOCK) > 7200:
                    os.remove(PIPELINE_LOCK)
                    continue
            except OSError:
                pass
            time.sleep(0.5)
        except OSError:
            return False
    return False


def release_pipeline_lock():
    try:
        os.remove(PIPELINE_LOCK)
    except OSError:
        pass


def apply_updates(path, updates):
    """Merge sim changes into the *current* day file under the pipeline lock.

    New rows appended by the watcher while we were decoding are kept: only the
    keys we computed are touched, never the whole snapshot.
    """
    if not updates:
        return 0
    if not acquire_pipeline_lock():
        raise TimeoutError("pipeline lock is busy")
    try:
        with open(path, encoding="utf-8") as f:
            rows = [json.loads(line) for line in f if line.strip()]
        changed = 0
        for r in rows:
            key = row_key(r)
            if key not in updates:
                continue
            sim = updates[key]
            if sim is None:
                r.pop("sim", None)
            else:
                r["sim"] = sim
            changed += 1
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        os.replace(tmp, path)
        return changed
    finally:
        release_pipeline_lock()


def process_day(path, on_progress):
    with open(path, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    if not rows:
        return 0

    by_file = {}
    for r in rows:
        by_file.setdefault(r["file"], []).append(r)

    updates = {}
    for name, group in by_file.items():
        wav = wav_for(name)
        if not wav:
            continue
        for r in group:
            off = offsets(r)
            if not off:
                continue
            seg = slice_audio(wav, off[0], off[1])
            sim = speaker.similarity(speaker.embed(seg))
            updates[row_key(r)] = None if sim is None else round(sim, 3)
            on_progress()

    return apply_updates(path, updates)


def clear_sims(days):
    """After a profile reset, no row may keep a stale score."""
    changed = 0
    for path in days:
        with open(path, encoding="utf-8") as f:
            rows = [json.loads(line) for line in f if line.strip()]
        if not any("sim" in r for r in rows):
            continue
        updates = {row_key(r): None for r in rows}
        changed += apply_updates(path, updates)
    return changed


def acquire_self_lock():
    for _ in range(2):
        try:
            fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return True
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(LOCK) < 3600:
                    return False
                os.remove(LOCK)
            except OSError:
                return False
        except OSError:
            return False
    return False


def main():
    if not wait_for_pipeline():
        write_state(False, 0, 0)
        return
    if not acquire_self_lock():
        return

    done = 0
    rows_total = 0
    try:
        days = sorted(glob.glob(str(config.TRANS / "*.jsonl")))
        if speaker.load_profile() is None:
            clear_sims(days)
            write_state(False, 0, 0)
            return

        for path in days:
            with open(path, encoding="utf-8") as f:
                rows_total += sum(1 for line in f if line.strip())

        write_state(True, 0, rows_total)

        def on_progress():
            nonlocal done
            done += 1
            if done % 25 == 0:
                write_state(True, done, rows_total)

        for path in days:
            process_day(path, on_progress)
        write_state(False, done, rows_total)
    except Exception as e:
        write_state(False, done, rows_total)
        print(f"rerate stopped: {e}", flush=True)
    finally:
        try:
            config.prune_cache()
        except Exception:
            pass
        try:
            os.remove(LOCK)
        except OSError:
            pass


if __name__ == "__main__":
    main()
