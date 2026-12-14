"""Voice profile: CAM++ embeddings, cosine similarity, calibration.

The profile is an average of the vectors you marked "это я"; the vectors you
marked "не я" are kept separately and never enter the average. Both lists are
used only to suggest a threshold that separates you from the room.
"""
import os

import numpy as np
import sherpa_onnx

import config

MODEL = str(config.MODELS / "campplus.onnx")
PROFILE = str(config.PROFILE)
POS = str(config.PROFILE_POS)
NEG = str(config.PROFILE_NEG)
MAX_SAMPLES = 30

_extractor = None


def extractor():
    global _extractor
    if _extractor is None:
        cfg = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=MODEL, num_threads=4)
        _extractor = sherpa_onnx.SpeakerEmbeddingExtractor(cfg)
    return _extractor


def embed(samples):
    """samples: float32 numpy, 16 kHz, [-1,1]. Returns a normalised vector or None."""
    if samples is None or len(samples) < 8000:  # under 0.5 s: unreliable
        return None
    ext = extractor()
    s = ext.create_stream()
    s.accept_waveform(16000, samples.astype(np.float32))
    s.input_finished()
    v = np.array(ext.compute(s), dtype=np.float32)
    n = np.linalg.norm(v)
    return v / n if n > 0 else None


def _load_list(path):
    if os.path.exists(path):
        try:
            arr = np.load(path)
            return arr if arr.ndim == 2 else arr.reshape(1, -1)
        except Exception:
            return np.zeros((0, 0), dtype=np.float32)
    return np.zeros((0, 0), dtype=np.float32)


def _append(path, vec):
    arr = _load_list(path)
    vec = vec.reshape(1, -1).astype(np.float32)
    if arr.size == 0:
        arr = vec
    else:
        arr = np.vstack([arr, vec])[-MAX_SAMPLES:]
    np.save(path, arr)


def load_profile():
    if os.path.exists(PROFILE):
        v = np.load(PROFILE)
        n = np.linalg.norm(v)
        return v / n if n > 0 else None
    return None


def save_profile(vec):
    np.save(PROFILE, vec)


def add_to_profile(vec):
    """Average a "this is me" vector into the profile and keep it for calibration."""
    _append(POS, vec)
    cur = load_profile()
    new = vec if cur is None else (cur + vec)
    save_profile(new / np.linalg.norm(new))
    return True


def add_negative(vec):
    """Keep a "not me" vector; it only informs the threshold."""
    _append(NEG, vec)
    return True


def _sims(vectors, profile):
    out = []
    for v in vectors:
        n = np.linalg.norm(v)
        if n > 0:
            out.append(float(np.dot(profile, v / n)))
    return out


def suggest_threshold():
    """A threshold between the weakest "me" and the strongest "not me"."""
    profile = load_profile()
    if profile is None:
        return None
    pos = _sims(_load_list(POS), profile)
    neg = _sims(_load_list(NEG), profile)
    if not pos:
        return None
    low = min(pos)
    high = max(neg) if neg else None
    if high is None:
        thr = max(0.35, low - 0.15)
    elif low > high:
        thr = (low + high) / 2
    else:
        # no clean gap: stay just above the loudest "not me"
        thr = min(0.85, high + 0.05)
    return round(min(0.9, max(0.2, thr)), 2)


def reset():
    for path in (PROFILE, POS, NEG):
        try:
            os.remove(path)
        except OSError:
            pass


def similarity(vec):
    if vec is None:
        return None
    p = load_profile()
    if p is None:
        return None
    return float(np.dot(p, vec))
