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
import sys
import time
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
PROFILE_POS = Path(opt("profile_pos", ROOT / "voice_pos.npy"))
PROFILE_NEG = Path(opt("profile_neg", ROOT / "voice_neg.npy"))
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
# Optional denoising of the temp ASR copy (raw opus is never changed; voice
# embeddings still use raw audio): "off", "rnnoise" or "gentle".
DENOISE = str(opt("denoise", "off")).strip().lower()
DENOISE_MIX = float(opt("denoise_mix", 0.8))
DENOISE_MODEL = Path(opt("denoise_model", str(MODELS / "sh.rnnn")))
# 0 = auto: several worker processes only for a backlog (see pipeline.worker_count)
ASR_WORKERS = int(opt("asr_workers", 0))
CHUNK_SECONDS = int(opt("chunk_seconds", 60))
BACKUP_KEEP = int(opt("backup_keep", 10))

# Offsite backup to S3-compatible storage (Backblaze B2 in this install).
# Secrets live in config.local.json or ASR_S3_* environment variables only.
S3_ENDPOINT = opt("s3_endpoint", "")
S3_REGION = opt("s3_region", "")
S3_KEY_ID = opt("s3_key_id", "")
S3_SECRET_KEY = opt("s3_secret_key", "")
S3_BUCKET = opt("s3_bucket", "")
S3_PREFIX = str(opt("s3_prefix", "diary")).strip("/")
S3_KEEP = int(opt("s3_keep", 30))            # days of snapshot zips / dated text kept remotely
# Offsite audio upload is opt-in and OFF by default: only texts (zip + text export).
S3_AUDIO = str(opt("s3_audio", "0")).strip().lower() in ("1", "true", "yes", "on")
S3_AUDIO_KEEP_DAYS = int(opt("s3_audio_keep_days", 0))  # 0 = keep every chunk
S3_SYNC_HOURS = float(opt("s3_sync_hours", 1))

# Optional access token. Empty means the dashboard trusts the local network.
ACCESS_TOKEN = opt("access_token", "")

# OpenCode Go gateway, OpenAI-compatible. The key can also come from
# OPENCODE_GO_KEY or from the OpenCode auth store.
LLM_BASE = opt("llm_base", "https://opencode.ai/inference/go/openai/v1")
LLM_KEY = opt("llm_key", "")
# Fast models first: try the quickest one, fall back to the slower chain
# members on 429/5xx/empty answers instead of waiting on the slowest model.
LLM_MODELS = [m.strip() for m in str(opt(
    "llm_models",
    "muse-ember-1.1-free,subq-savant-1.4-free,muse-spark-1.3-contributor",
)).split(",") if m.strip()]
LLM_TIMEOUT = int(opt("llm_timeout", 120))
LLM_MAX_TOKENS = int(opt("llm_max_tokens", 6000))
LLM_DELAY = float(opt("llm_delay", 8))
LLM_REFRESH_HOURS = float(opt("llm_refresh_hours", 6))
LLM_DAYS = int(opt("llm_days", 3))
# Only the diarist's own phrases go to the LLM (voice profile + "не я" marks).
# Without a voice profile there is nothing to filter by, so all visible rows go.
LLM_ONLY_MY = str(opt("llm_only_my", "1")).strip().lower() not in ("0", "false", "no", "off")
LLM_VOICE_THRESHOLD = float(opt("llm_voice_threshold", 0.45))


def adb_args():
    """adb command line, with the serial when one is configured."""
    return [ADB, "-s", SERIAL] if SERIAL else [ADB]


def open_log(env="DIARY_LOG"):
    """Redirect stdout/stderr to the file named by `env` (set by the .bat launchers).

    Logging is opened by Python rather than by cmd's `>>`: the cmd redirection
    of a second instance fails while the first one holds the log open, which
    used to leave duplicate launchers spinning forever instead of exiting on
    the "already running" code 3. Python opens the file with share-write, so
    the second instance can still log its reason and exit.
    """
    path = os.environ.get(env)
    if not path:
        return None
    try:
        f = open(path, "a", encoding="utf-8", buffering=1, errors="replace")
        sys.stdout = f
        sys.stderr = f
        return f
    except Exception:
        return None


def pid_alive(pid):
    """Whether a process with this PID is still running (for stale lock files)."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            STILL_ACTIVE = 259
            k32 = ctypes.windll.kernel32
            handle = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if not handle:
                return False
            try:
                code = wintypes.DWORD()
                if not k32.GetExitCodeProcess(handle, ctypes.byref(code)):
                    return False
                return code.value == STILL_ACTIVE
            finally:
                k32.CloseHandle(handle)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def replace_retry(src, dst, tries=40, delay=0.05):
    """os.replace with short retries.

    On Windows replacing a file fails with PermissionError while another
    process (dashboard, search, antivirus) has the target open for reading.
    Those reads last milliseconds, so a few retries make the swap reliable.
    """
    for i in range(tries):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(delay)


def prune_cache(max_bytes=150_000_000, max_age_days=1):
    """Drop decoded WAVs: old ones by age, then oldest until under the cap.

    Last-resort hygiene: decoding now goes to a TemporaryDirectory, so the
    cache should stay empty; this cleans leftovers from older versions.
    Only the cache is touched; audio and transcripts are never deleted here.
    """
    try:
        items = [(p, p.stat()) for p in CACHE.glob("*.wav") if p.is_file()]
    except OSError:
        return 0
    now = time.time()
    removed = 0
    keep = []
    for p, st in items:
        if now - st.st_mtime > max_age_days * 86400:
            try:
                p.unlink()
                removed += 1
                continue
            except OSError:
                pass
        keep.append([st.st_mtime, st.st_size, p])
    total = sum(x[1] for x in keep)
    if total > max_bytes:
        keep.sort(key=lambda x: x[0])
        for mtime, size, p in keep:
            if total <= max_bytes:
                break
            try:
                p.unlink()
                total -= size
                removed += 1
            except OSError:
                pass
    return removed
