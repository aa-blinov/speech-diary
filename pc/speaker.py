"""Голосовой профиль: эмбеддинги CAM++ и косинусная близость."""
import os

import numpy as np
import sherpa_onnx

import config

MODEL = str(config.MODELS / "campplus.onnx")
PROFILE = str(config.PROFILE)

_extractor = None


def extractor():
    global _extractor
    if _extractor is None:
        cfg = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=MODEL, num_threads=4)
        _extractor = sherpa_onnx.SpeakerEmbeddingExtractor(cfg)
    return _extractor


def embed(samples):
    """samples: float32 numpy, 16 kHz, [-1,1]. Возвращает нормированный вектор или None."""
    if samples is None or len(samples) < 8000:  # меньше 0.5 c — ненадёжно
        return None
    ext = extractor()
    s = ext.create_stream()
    s.accept_waveform(16000, samples.astype(np.float32))
    s.input_finished()
    v = np.array(ext.compute(s), dtype=np.float32)
    n = np.linalg.norm(v)
    return v / n if n > 0 else None


def load_profile():
    if os.path.exists(PROFILE):
        v = np.load(PROFILE)
        n = np.linalg.norm(v)
        return v / n if n > 0 else None
    return None


def save_profile(vec):
    np.save(PROFILE, vec)


def add_to_profile(vec):
    cur = load_profile()
    new = vec if cur is None else (cur + vec)
    save_profile(new / np.linalg.norm(new))
    return True


def similarity(vec):
    if vec is None:
        return None
    p = load_profile()
    if p is None:
        return None
    return float(np.dot(p, vec))
