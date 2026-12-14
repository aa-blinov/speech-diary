"""
Обработка записей с телефона: opus -> wav 16k -> GigaAM v4 e2e RNNT int8 + VAD -> JSONL.

Запуск:
    python pipeline.py            # обработать всё новое
    python pipeline.py --pull     # сначала забрать новые файлы с телефона через adb
    python pipeline.py --all      # перегнать заново все файлы

Файлы на телефоне: /sdcard/rec/YYYYMMDD-HHMMSS.opus
Результат: <ASR_HOME>/transcripts/YYYY-MM-DD.jsonl
"""
import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import time
import wave
import numpy as np
import speaker
import config

LOCK = str(config.ROOT / "pipeline.lock")
SRC = str(config.AUDIO)
OUT = str(config.TRANS)
STATE = str(config.STATE)
PHONE_OFFSET = str(config.PHONE_OFFSET)
FFMPEG = config.FFMPEG
ADB = config.ADB
SERIAL = config.SERIAL

NAME_RE = re.compile(r"^(\d{8})-(\d{6})\.opus$")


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
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(sorted(done), f, ensure_ascii=False, indent=0)


def file_start(name):
    m = NAME_RE.match(name)
    if not m:
        return None
    return dt.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")


def acquire_lock():
    if os.path.exists(LOCK):
        try:
            if time.time() - os.path.getmtime(LOCK) < 7200:
                return False
        except OSError:
            pass
        try:
            os.remove(LOCK)
        except OSError:
            return False
    try:
        with open(LOCK, "w") as f:
            f.write(str(os.getpid()))
        return True
    except OSError:
        return False


MODEL = config.ASR_MODEL
QUANT = config.ASR_QUANT
VAD_OPTS = {"min_silence_duration_ms": 450, "speech_pad_ms": 30}

# английские «заполнители» от мультиязычной модели — приводим к русским
FILLERS = {
    "mm-hmm": "Угу.", "mhm": "Угу.", "uh-huh": "Угу.", "uh": "Э.", "um": "Э.",
    "okay": "Ок.", "ok": "Ок.", "yeah": "Да.", "yes": "Да", "no": "Нет.",
    "er": "Э.", "ah": "А.", "oh": "О.", "ohh": "О.", "hmm": "М-м.", "mm": "М-м.",
}
CYR = re.compile(r"[А-Яа-яЁё]")


def clean_text(t):
    t = re.sub(r"\s+", " ", t).strip()
    low = t.lower().strip(" .,!?-")
    if low in FILLERS and not CYR.search(t):
        t = FILLERS[low]
    t = re.sub(r"\s+([,.!?;:])", r"\1", t)
    t = re.sub(r"([,.!?;:])([А-Яа-яЁёA-Za-z0-9])", r"\1 \2", t)
    return t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pull", action="store_true")
    ap.add_argument("--all", action="store_true", help="перегнать все файлы заново")
    args = ap.parse_args()

    if not acquire_lock():
        print("уже выполняется")
        return

    try:
        out = subprocess.run(config.adb_args() + ["shell", "date", "+%z"],
                             capture_output=True, text=True, timeout=8).stdout.strip()
        if out and out[0] in "+-" and len(out) >= 5:
            mins = (1 if out[0] == "+" else -1) * (int(out[1:3]) * 60 + int(out[3:5]))
            with open(PHONE_OFFSET, "w", encoding="ascii") as f:
                f.write(str(mins))
    except Exception:
        pass

    if args.pull:
        pull()

    os.makedirs(OUT, exist_ok=True)
    done = load_state()

    files = sorted(f for f in os.listdir(SRC) if NAME_RE.match(f))

    if args.all:
        done = set()
        days = {file_start(f).strftime("%Y-%m-%d") for f in files if file_start(f)}
        for d in sorted(days):
            open(os.path.join(OUT, d + ".jsonl"), "w", encoding="utf-8").close()
        save_state(done)

    # не трогаем файлы, которые изменились только что (ещё могут досылаться)
    now = time.time()
    stable = [f for f in files if now - os.path.getmtime(os.path.join(SRC, f)) > 120]
    todo = [f for f in stable if f not in done]
    if not todo:
        print(f"новых нет (всего {len(files)}, готовых {len(stable)})")
        return

    import onnx_asr
    model = onnx_asr.load_model(MODEL, quantization=QUANT)
    vad = onnx_asr.load_vad("silero-vad")

    for name in todo:
        start = file_start(name)
        src = os.path.join(SRC, name)
        with tempfile.TemporaryDirectory() as td:
            wav = os.path.join(td, "a.wav")
            r = subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", src,
                                "-ar", "16000", "-ac", "1", wav], capture_output=True)
            if r.returncode != 0 or not os.path.exists(wav):
                print(f"SKIP {name}: ffmpeg failed")
                continue
            segs = list(model.with_vad(vad, **VAD_OPTS).recognize(wav))
            with wave.open(wav, "rb") as w:
                sr = w.getframerate()
                raw = w.readframes(w.getnframes())
            audio = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0

        out_path = os.path.join(OUT, start.strftime("%Y-%m-%d.jsonl"))
        kept = 0
        with open(out_path, "a", encoding="utf-8") as f:
            for s in segs:
                text = clean_text(s.text)
                # латиница без кириллицы — галлюцинация на шуме или телевизоре
                if text and not CYR.search(text) and re.search(r"[A-Za-z]", text):
                    continue
                t0 = (start + dt.timedelta(seconds=float(s.start))).isoformat(timespec="milliseconds")
                t1 = (start + dt.timedelta(seconds=float(s.end))).isoformat(timespec="milliseconds")
                a = int(float(s.start) * sr)
                b = int(float(s.end) * sr)
                sim = speaker.similarity(speaker.embed(audio[a:b]))
                rec = {"file": name, "start": t0, "end": t1, "text": text}
                if sim is not None:
                    rec["sim"] = round(sim, 3)
                f.write(json.dumps(rec,
                                   ensure_ascii=False) + "\n")
                kept += 1
        done.add(name)
        save_state(done)
        print(f"OK {name}: {kept} сегментов")


if __name__ == "__main__":
    try:
        main()
    finally:
        try:
            os.remove(LOCK)
        except OSError:
            pass





