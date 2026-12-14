"""Paths and phone settings.

Values come from `ASR_*` environment variables or from `config.local.json`
next to this file (git-ignored). By default everything lives next to the code:

    <ASR_HOME>/
        pipeline.py  web.py  speaker.py  report.py  rerate.py
        audio/rec/          # chunks delivered by Syncthing
        transcripts/        # YYYY-MM-DD.jsonl
        models/             # campplus.onnx
        ui/build/           # compiled dashboard
"""
import json
import os
from pathlib import Path

BASE = Path(__file__).resolve().parent


def _file_cfg():
    path = Path(os.environ.get("ASR_CONFIG", BASE / "config.local.json"))
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


_CFG = _file_cfg()


def opt(name, default=None):
    """Env var ASR_<NAME> first, then config.local.json, then the default."""
    env = os.environ.get("ASR_" + name.upper())
    if env:
        return env
    val = _CFG.get(name)
    if val not in (None, ""):
        return val
    return default


ROOT = Path(opt("root", BASE))
AUDIO = Path(opt("audio", ROOT / "audio" / "rec"))
TRANS = Path(opt("transcripts", ROOT / "transcripts"))
STATE = Path(opt("state", ROOT / "state.json"))
CACHE = Path(opt("cache", ROOT / "cache"))
MODELS = Path(opt("models", ROOT / "models"))
PROFILE = Path(opt("profile", ROOT / "voice_profile.npy"))
PHONE_OFFSET = Path(opt("phone_offset", ROOT / "phone_offset.txt"))
PIPELINE_LOG = Path(opt("pipeline_log", ROOT / "pipeline.log"))
UI_BUILD = Path(opt("ui_build", BASE / "ui" / "build"))
TMP = Path(opt("tmp", ROOT / "tmp"))

ADB = opt("adb", "adb")
SERIAL = opt("serial", "")
SYNCTHING_CONFIG = Path(opt("syncthing_config", ROOT / "syncthing" / "config.xml"))
SYNCTHING_API = opt("syncthing_api", "http://127.0.0.1:8384/rest")
PHONE_ID = opt("phone_id", "")
FFMPEG = opt("ffmpeg", "ffmpeg")
ASR_MODEL = opt("asr_model", "gigaam-v4-e2e-rnnt")
ASR_QUANT = opt("asr_quant", "int8")
CHUNK_SECONDS = int(opt("chunk_seconds", 60))


def adb_args():
    """adb command line, with the serial when one is configured."""
    return [ADB, "-s", SERIAL] if SERIAL else [ADB]
