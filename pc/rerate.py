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


def process_day(path, on_progress):
    with open(path, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    if not rows:
        return 0

    by_file = {}
    for r in rows:
        by_file.setdefault(r["file"], []).append(r)

    changed = 0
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
            if sim is None:
                r.pop("sim", None)
            else:
                r["sim"] = round(sim, 3)
            changed += 1
            on_progress()

    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    os.replace(tmp, path)
    return changed


def main():
    if speaker.load_profile() is None:
        write_state(False, 0, 0)
        return

    if not wait_for_pipeline():
        write_state(False, 0, 0)
        return

    with open(LOCK, "w") as f:
        f.write(str(os.getpid()))

    try:
        days = sorted(glob.glob(str(config.TRANS / "*.jsonl")))
        rows_total = 0
        for path in days:
            with open(path, encoding="utf-8") as f:
                rows_total += sum(1 for line in f if line.strip())

        done = 0
        write_state(True, 0, rows_total)

        def on_progress():
            nonlocal done
            done += 1
            if done % 25 == 0:
                write_state(True, done, rows_total)

        for path in days:
            process_day(path, on_progress)
        write_state(False, done, rows_total)
    finally:
        try:
            os.remove(LOCK)
        except OSError:
            pass


if __name__ == "__main__":
    main()
