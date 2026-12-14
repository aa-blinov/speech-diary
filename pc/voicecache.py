"""Cache of CAM++ voice vectors, keyed by chunk and phrase offsets.

Embedding a phrase is cheap (~25 ms) but a full archive pass used to repeat it
after every voice mark, re-decoding every chunk and re-running the model on
thousands of phrases. Vectors are 192 float32 numbers (~0.8 KB per phrase, a
few MB for a year), so keeping them in `diary.db` turns a profile change into
a dot product per phrase.

The key is `(file, start_ms, end_ms)`: offsets relative to the start of the
chunk, stored as integer milliseconds so `.274` and `.274000` timestamps hit
the same cache row.
"""
import datetime as dt
import os
import re
import subprocess
import tempfile
import wave

import numpy as np

import config
import speaker
import store

NAME_RE = re.compile(r"^(\d{8})-(\d{6})\.opus$")
MODEL_ID = os.path.basename(speaker.MODEL)
SR = 16000


def _file_start(name):
    m = NAME_RE.match(name or "")
    if not m:
        return None
    try:
        return dt.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
    except ValueError:
        return None


def offsets(start, end, name):
    """Canonical cache key for a phrase, or None when timestamps are unusable."""
    fs = _file_start(name)
    if fs is None or not start or not end:
        return None
    try:
        a = (dt.datetime.fromisoformat(str(start)) - fs).total_seconds()
        b = (dt.datetime.fromisoformat(str(end)) - fs).total_seconds()
    except Exception:
        return None
    if not (a >= 0 and b > a):
        return None
    return name, int(round(a * 1000)), int(round(b * 1000))


def key_for_seconds(name, a, b):
    """Same key from numeric offsets in seconds (used by /api/enroll)."""
    if not _file_start(name):
        return None
    try:
        a, b = float(a), float(b)
    except (TypeError, ValueError):
        return None
    if not (a >= 0 and b > a):
        return None
    return name, int(round(a * 1000)), int(round(b * 1000))


def load(keys):
    """{key: float32 vector or None} for keys already cached.

    A key with an empty blob is a cached miss (the segment was too short for
    a reliable embedding); it is kept so the chunk is not decoded again on
    every rerate pass.
    """
    keys = [k for k in keys if k]
    if not keys:
        return {}
    raw = store.get_embeddings(keys)
    out = {}
    for k, v in raw.items():
        out[k] = np.frombuffer(v, dtype=np.float32) if len(v) >= 4 else None
    return out


def save_arrays(items):
    """items: [(key, normalised float32 vector or None)]; None = cached miss."""
    rows = []
    for key, vec in items:
        if key is None:
            continue
        if vec is None:
            rows.append((key, MODEL_ID, 0, b""))
            continue
        arr = np.asarray(vec, dtype=np.float32)
        rows.append((key, MODEL_ID, int(arr.shape[0]), arr.tobytes()))
    return store.put_embeddings(rows)


def save_bytes(items):
    """items: [(key, raw float32 bytes or None)] — no numpy conversion in workers."""
    rows = []
    for key, raw in items:
        if key is None:
            continue
        if not raw:
            rows.append((key, MODEL_ID, 0, b""))
            continue
        n = len(raw) // 4
        rows.append((key, MODEL_ID, n, bytes(raw)))
    return store.put_embeddings(rows)


def decode_chunk(name, warm_cache=None):
    """Decode one opus chunk to 16 kHz mono float32 samples, or None on failure.

    Decodes into a TemporaryDirectory (or reuses an existing WAV when one is
    passed), so nothing is left in the shared cache directory.
    """
    if warm_cache and os.path.exists(warm_cache):
        with wave.open(str(warm_cache), "rb") as w:
            raw = w.readframes(w.getnframes())
    else:
        src = config.AUDIO / name
        if not src.exists():
            return None
        temp = tempfile.TemporaryDirectory()
        try:
            wav = os.path.join(temp.name, "a.wav")
            r = subprocess.run(
                [config.FFMPEG, "-y", "-loglevel", "error", "-i", str(src),
                 "-ar", str(SR), "-ac", "1", wav],
                capture_output=True,
            )
            if r.returncode != 0 or not os.path.exists(wav):
                return None
            with wave.open(wav, "rb") as w:
                raw = w.readframes(w.getnframes())
        finally:
            temp.cleanup()
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def slice_samples(samples, a_ms, b_ms):
    """Slice by millisecond offsets from the start of the chunk."""
    if samples is None:
        return None
    a = max(0, int(round(a_ms * SR / 1000.0)))
    b = min(len(samples), int(round(b_ms * SR / 1000.0)))
    if b <= a:
        return None
    return samples[a:b]


def embed_key(name, key, samples=None):
    """Embed one cached-key phrase; decodes the chunk only when needed."""
    if samples is None:
        samples = decode_chunk(name)
    seg = slice_samples(samples, key[1], key[2])
    if seg is None:
        return None
    return speaker.embed(seg)
