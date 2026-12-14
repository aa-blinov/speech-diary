"""Non-destructive noise cleanup for listening copies (and same filters for ASR).

Original chunks in `audio/rec` are never modified: cleaned copies are written
to `<root>/clean/<name>.opus` (48 kHz mono opus) and can be played side by side
with the original. The ASR pipeline uses the same "rnnoise"/"gentle" modes from
`config.denoise` on its temporary wav only; raw audio still feeds voice
embeddings. Two modes:

    rnnoise (default)  ffmpeg arnndn with the RNNoise model sh.rnnn, mix 0.8
                       (needs `--fetch-model` once; drops steady room/fan noise
                       by ~12 dB on a silent test chunk while speech RMS falls
                       by less than 1 dB)
    gentle             highpass=f=80,afftdn=nr=8:nf=-48:tn=1 (no model needed)

Transcription stays on the raw audio: in tests RNNoise/afftdn changed ASR
text on quiet phrases (similarity 0.84–0.96) with no measured accuracy gain,
and public comparisons report WER can get worse after denoising. Use cleaned
copies for listening, not as the archival recording.

Usage:
    python denoise.py --fetch-model
    python denoise.py 20261215-034521.opus
    python denoise.py --all [--mode gentle] [--force]
"""
import argparse
import concurrent.futures
import os
import subprocess
import sys
import urllib.request

import config

MODEL_URL = ("https://raw.githubusercontent.com/GregorR/rnnoise-models/master/"
             "somnolent-hogwash-2018-09-01/sh.rnnn")
MODEL = config.DENOISE_MODEL
OUT = config.ROOT / "clean"
NAME_SUFFIX = ".opus"


def fetch_model(force=False):
    if MODEL.exists() and not force and MODEL.stat().st_size > 10000:
        return MODEL
    MODEL.parent.mkdir(parents=True, exist_ok=True)
    tmp = str(MODEL) + ".tmp"
    print(f"fetching RNNoise model -> {MODEL}")
    urllib.request.urlretrieve(MODEL_URL, tmp)
    os.replace(tmp, MODEL)
    return MODEL


def filter_args(mode):
    if mode == "gentle":
        return ["-af", "highpass=f=80,afftdn=nr=8:nf=-48:tn=1"]
    return None  # rnnoise is relative to the model directory


def clean_file(path, mode="rnnoise", out_dir=None, force=False, mix=0.8):
    """Clean one chunk into out_dir; returns the output path or None if skipped."""
    path = str(path)
    name = os.path.basename(path)
    if not name.endswith(NAME_SUFFIX):
        raise ValueError("expected .opus chunk: " + name)
    out_dir = out_dir or OUT
    os.makedirs(str(out_dir), exist_ok=True)
    out = os.path.join(str(out_dir), name)
    if os.path.exists(out) and not force:
        return None
    tmp = out + ".tmp.opus"
    if mode == "rnnoise":
        model = fetch_model()
        # ffmpeg's arnndn model option is parsed with ':' separators, so a
        # Windows drive letter in an absolute path breaks it; run with cwd
        # at the model directory and pass the bare file name.
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", os.path.abspath(path),
               "-af", f"arnndn=m={model.name}:mix={mix}", "-ar", "48000", "-ac", "1",
               "-c:a", "libopus", "-b:a", "48k", tmp]
        cwd = str(model.parent)
    else:
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", os.path.abspath(path),
               "-af", "highpass=f=80,afftdn=nr=8:nf=-48:tn=1",
               "-ar", "48000", "-ac", "1", "-c:a", "libopus", "-b:a", "48k", tmp]
        cwd = None
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(tmp):
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise RuntimeError("ffmpeg failed: " + (r.stderr or "")[-300:])
    os.replace(tmp, out)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*", help="chunk names or paths (in audio/rec)")
    ap.add_argument("--all", action="store_true", help="clean every chunk in audio/rec")
    ap.add_argument("--mode", choices=("rnnoise", "gentle"), default="rnnoise")
    ap.add_argument("--mix", type=float, default=0.8, help="RNNoise mix 0..1 (default 0.8)")
    ap.add_argument("--out", default=None, help="output directory (default <root>/clean)")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--fetch-model", action="store_true")
    args = ap.parse_args()
    if args.fetch_model:
        print("model:", fetch_model(force=True))
        return 0
    targets = []
    if args.all:
        targets = sorted(config.AUDIO.glob("*.opus"))
    for item in args.files:
        p = item if os.path.exists(item) else config.AUDIO / item
        targets.append(p)
    targets = [p for p in targets if os.path.exists(str(p))]
    if not targets:
        ap.error("give chunk names, --all, or --fetch-model")
    if args.mode == "rnnoise":
        fetch_model()
    out_dir = args.out or str(OUT)
    done = skipped = 0
    errors = 0
    workers = min(4, max(1, (os.cpu_count() or 2) // 2))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(clean_file, p, args.mode, out_dir, args.force, args.mix) for p in targets]
        for p, fut in zip(targets, futs):
            try:
                res = fut.result()
                if res:
                    done += 1
                else:
                    skipped += 1
            except Exception as e:
                errors += 1
                print(f"FAIL {os.path.basename(str(p))}: {e}")
    print(f"cleaned {done}, skipped {skipped}, errors {errors} -> {out_dir}")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main() or 0)
