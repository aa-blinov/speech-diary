"""Daily local backup of the diary database and transcripts.

The zip lands in `<root>/backups/` (git-ignored) and keeps the last N archives
(config `backup_keep`, default 10). `diary.db` is copied with the SQLite backup
API, so a WAL write in progress cannot produce a broken file. Audio is not
included: it is large and already duplicated on the phone by Syncthing.
"""
import datetime as dt
import os
import shutil
import sqlite3
import tempfile
import time
import zipfile
from pathlib import Path

import config

BACKUP_DIR = config.ROOT / "backups"
KEEP = int(getattr(config, "BACKUP_KEEP", 10))


def snapshot_zip(out):
    """Write a consistent backup zip to `out` atomically.

    Used by the local daily backup and by the hourly S3 snapshot, so both
    contain the same set: SQLite DB (backup API), transcripts, voice vectors.
    Audio is separate (incremental upload in s3backup.py).
    """
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmpdir = Path(tempfile.mkdtemp(prefix="diary-backup-"))
    try:
        db = config.ROOT / "diary.db"
        db_copy = tmpdir / "diary.db"
        if db.exists():
            src = sqlite3.connect(str(db), timeout=15)
            dst = sqlite3.connect(str(db_copy))
            try:
                with dst:
                    src.backup(dst)
            finally:
                dst.close()
                src.close()
        tmp_zip = Path(str(out) + ".tmp")
        with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as z:
            if db_copy.exists():
                z.write(db_copy, "diary.db")
            for p in sorted(config.TRANS.glob("*.jsonl")):
                z.write(p, "transcripts/" + p.name)
            for p in sorted(config.ROOT.glob("voice_*.npy")):
                z.write(p, p.name)
        os.replace(tmp_zip, out)
        return out
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def backup(force=False):
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    now = time.time()
    existing = sorted(BACKUP_DIR.glob("diary-*.zip"),
                      key=lambda p: p.stat().st_mtime, reverse=True)
    if not force and existing and now - existing[0].stat().st_mtime < 20 * 3600:
        return None
    out = BACKUP_DIR / ("diary-" + dt.datetime.now().strftime("%Y%m%d-%H%M%S") + ".zip")
    snapshot_zip(out)
    existing = sorted(BACKUP_DIR.glob("diary-*.zip"),
                      key=lambda p: p.stat().st_mtime, reverse=True)
    for old in existing[max(1, KEEP):]:
        try:
            old.unlink()
        except OSError:
            pass
    return str(out)


def maybe_backup():
    try:
        return backup(False)
    except Exception as e:
        print(f"backup failed: {e}", flush=True)
        return None
