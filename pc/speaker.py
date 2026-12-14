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
    arr = vec if arr.size == 0 else np.vstack([arr, vec])
    np.save(path, arr)
    return len(arr) - 1


def _file_sig(*paths):
    sig = []
    for path in paths:
        try:
            st = os.stat(path)
            sig.append((st.st_mtime_ns, st.st_size))
        except OSError:
            sig.append(None)
    return tuple(sig)


_profile_cache = {"sig": None, "vec": None}
_threshold_cache = {"sig": None, "value": None}


def load_profile():
    """Normalised voice vector, cached until the profile files change."""
    sig = _file_sig(PROFILE)
    if _profile_cache["sig"] == sig:
        return _profile_cache["vec"]
    vec = None
    if sig[0] is not None:
        v = np.load(PROFILE)
        n = np.linalg.norm(v)
        vec = v / n if n > 0 else None
    _profile_cache["sig"] = sig
    _profile_cache["vec"] = vec
    return vec


def save_profile(vec):
    np.save(PROFILE, vec)


def rebuild_profile():
    """Mean of the positive vectors; the only writer of voice_profile.npy."""
    arr = _load_list(POS)
    if arr.size == 0:
        try:
            os.remove(PROFILE)
        except OSError:
            pass
        return
    mean = arr.mean(axis=0)
    n = np.linalg.norm(mean)
    if n > 0:
        save_profile(mean / n)


def add_to_profile(vec):
    """Average a "this is me" vector into the profile; returns its index."""
    idx = _append(POS, vec)
    rebuild_profile()
    return idx


def add_negative(vec):
    """Keep a "not me" vector; it only informs the threshold."""
    return _append(NEG, vec)


def remove_at(kind, idx):
    """Drop one marked vector (toggling a mark off)."""
    path = POS if kind == "me" else NEG
    arr = _load_list(path)
    if 0 <= idx < len(arr):
        arr = np.delete(arr, idx, axis=0)
        if len(arr):
            np.save(path, arr)
        else:
            try:
                os.remove(path)
            except OSError:
                pass
    if kind == "me":
        rebuild_profile()


def _sims(vectors, profile):
    out = []
    for v in vectors:
        n = np.linalg.norm(v)
        if n > 0:
            out.append(float(np.dot(profile, v / n)))
    return out


def suggest_threshold():
    """A threshold between the weakest "me" and the strongest "not me"."""
    sig = _file_sig(PROFILE, POS, NEG)
    if _threshold_cache["sig"] == sig:
        return _threshold_cache["value"]
    value = _suggest_threshold()
    _threshold_cache["sig"] = sig
    _threshold_cache["value"] = value
    return value


def _suggest_threshold():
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
    return similarity_to(load_profile(), vec)


def similarity_to(profile, vec):
    """Cosine similarity to a preloaded profile (both vectors are normalised)."""
    if vec is None or profile is None:
        return None
    return float(np.dot(profile, vec))
