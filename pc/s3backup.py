"""Offsite backup to S3-compatible storage (Backblaze B2).

Uploaded into a dedicated bucket (`s3_bucket`, default prefix `diary`):
    diary/backups/diary-YYYYMMDD-HHMMSS.zip   fresh SQLite DB + transcripts + voice vectors
    diary/text/diary-text-YYYY-MM-DD.txt      human-readable text export
    diary/text/latest.txt                     the same export under a stable name

Audio is NOT uploaded by default: the backup is text only. The optional audio
upload (`s3_audio: true`) remains available but off; when enabled it uploads
chunks incrementally to `diary/audio/YYYY-MM-DD/` and the remote listing tells
which chunk names are already there.

S3 credentials come from config.local.json / ASR_S3_* and are never written
into the repository. Snapshot zips and dated text files older than `s3_keep`
days (default 30) are pruned remotely; tiny `.txt`/`.zip` snapshots are refreshed
on every sync so recent phrases and DB changes are offsite.

Usage:
    python s3backup.py              # sync now (snapshot zip + text; audio off by default)
    python s3backup.py --audio      # optional: also upload new audio chunks
    python s3backup.py --json       # machine-readable result
"""
import argparse
import concurrent.futures
import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import time

import config
import backup as backup_mod
import export as export_mod

NAME_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})-\d{6}\.opus$")
STATE = config.ROOT / "s3backup.state.json"
LOCK = config.ROOT / "s3backup.lock"
LOG = config.ROOT / "s3backup.log"
STALE_LOCK = 180


def configured():
    return bool(config.S3_ENDPOINT and config.S3_BUCKET and config.S3_KEY_ID and config.S3_SECRET_KEY)


def client():
    try:
        import boto3
        from botocore.config import Config as BotoConfig
    except ImportError as e:
        raise RuntimeError("boto3 is not installed (pip install boto3)") from e
    return boto3.client(
        "s3",
        endpoint_url=config.S3_ENDPOINT,
        region_name=config.S3_REGION or None,
        aws_access_key_id=config.S3_KEY_ID,
        aws_secret_access_key=config.S3_SECRET_KEY,
        config=BotoConfig(
            signature_version="s3v4",
            connect_timeout=10,
            read_timeout=120,
            max_pool_connections=8,
            retries={"max_attempts": 3, "mode": "standard"},
        ),
    )


def _log(msg, quiet=False):
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass
    if not quiet:
        print(line, flush=True)


def read_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def write_state(data):
    tmp = str(STATE) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    config.replace_retry(tmp, str(STATE))


def acquire_lock():
    for _ in range(2):
        try:
            fd = os.open(str(LOCK), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return True
        except FileExistsError:
            try:
                owner = int(LOCK.read_text(encoding="utf-8").strip() or "0")
            except Exception:
                owner = 0
            try:
                age = time.time() - os.path.getmtime(LOCK)
            except OSError:
                return False
            if owner and config.pid_alive(owner) and age < STALE_LOCK:
                return False
            if not owner and age < STALE_LOCK:
                return False
            try:
                os.remove(LOCK)
            except OSError:
                return False
        except OSError:
            return False
    return False


def release_lock():
    try:
        os.remove(LOCK)
    except OSError:
        pass


def heartbeat():
    try:
        os.utime(LOCK, None)
    except OSError:
        pass


def _md5_file(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _head(c, bucket, key):
    try:
        return c.head_object(Bucket=bucket, Key=key)
    except Exception as e:
        response = getattr(e, "response", {}) or {}
        code = str((response.get("Error") or {}).get("Code") or "")
        if code in ("404", "NoSuchKey", "NotFound"):
            return None
        raise


def _put_file(c, bucket, key, path, content_type):
    with open(path, "rb") as f:
        c.put_object(Bucket=bucket, Key=key, Body=f, ContentType=content_type)


def _upload_if_changed(c, bucket, key, path, content_type):
    """Upload unless the remote object already has the same MD5 and size."""
    size = os.path.getsize(path)
    md5 = _md5_file(path)
    head = _head(c, bucket, key)
    if head:
        etag = str(head.get("ETag") or "").strip('"')
        if etag == md5 and int(head.get("ContentLength") or -1) == size:
            return "skipped", md5
    _put_file(c, bucket, key, path, content_type)
    return "uploaded", md5


def _list_objects(c, bucket, prefix):
    out, token = [], None
    while True:
        kwargs = {"Bucket": bucket, "Prefix": prefix}
        if token:
            kwargs["ContinuationToken"] = token
        res = c.list_objects_v2(**kwargs)
        out.extend(res.get("Contents") or [])
        if not res.get("IsTruncated"):
            break
        token = res.get("NextContinuationToken")
        if not token:
            break
    return out


def _delete_object(c, bucket, key):
    try:
        c.delete_object(Bucket=bucket, Key=key)
        return True
    except Exception:
        return False


def sync_zip(c, bucket, prefix):
    """Make a fresh snapshot zip and upload it; prune remote snapshots older than s3_keep days."""
    import tempfile
    now = dt.datetime.now()
    with tempfile.TemporaryDirectory(prefix="diary-s3-") as td:
        local = os.path.join(td, "diary-" + now.strftime("%Y%m%d-%H%M%S") + ".zip")
        try:
            backup_mod.snapshot_zip(local)
        except Exception as e:
            return {"uploaded": 0, "skipped": 0, "key": None, "error": str(e)[:200]}
        name = os.path.basename(local)
        key = f"{prefix}/backups/{name}"
        status, md5 = _upload_if_changed(c, bucket, key, local, "application/zip")
    pruned = 0
    if config.S3_KEEP > 0:
        cutoff = (now.date() - dt.timedelta(days=config.S3_KEEP)).strftime("%Y%m%d")
        remote = _list_objects(c, bucket, f"{prefix}/backups/")
        for obj in remote:
            m = re.search(r"/diary-(\d{8})-\d{6}\.zip$", obj["Key"])
            if m and m.group(1) < cutoff:
                if _delete_object(c, bucket, obj["Key"]):
                    pruned += 1
    return {"uploaded": 1 if status == "uploaded" else 0,
            "skipped": 1 if status == "skipped" else 0,
            "key": key, "md5": md5, "pruned": pruned}


def sync_text(c, bucket, prefix):
    """Write the text export locally and upload dated + latest copies."""
    info = export_mod.write_export()
    dated_key = f"{prefix}/text/{os.path.basename(info['dated'])}"
    latest_key = f"{prefix}/text/latest.txt"
    status1, md5 = _upload_if_changed(c, bucket, dated_key, info["dated"],
                                      "text/plain; charset=utf-8")
    status2, _ = _upload_if_changed(c, bucket, latest_key, info["latest"],
                                    "text/plain; charset=utf-8")
    pruned = 0
    if config.S3_KEEP > 0:
        remote = _list_objects(c, bucket, f"{prefix}/text/")
        dated = sorted((o for o in remote if re.search(r"/diary-text-\d{4}-\d{2}-\d{2}\.txt$", o["Key"])),
                       key=lambda o: o["Key"], reverse=True)
        for obj in dated[config.S3_KEEP:]:
            if _delete_object(c, bucket, obj["Key"]):
                pruned += 1
    return {"datedKey": dated_key, "latestKey": latest_key, "bytes": info["bytes"],
            "md5": md5, "uploaded": 1 if status1 == "uploaded" else 0,
            "skipped": 1 if status1 == "skipped" else 0,
            "latestUploaded": status2 == "uploaded", "pruned": pruned}


def sync_audio(c, bucket, prefix, workers=4, quiet=False, enabled=None):
    """Optional (off by default): incrementally upload recorded opus chunks."""
    if enabled is None:
        enabled = config.S3_AUDIO
    if not enabled:
        return {"enabled": False, "uploaded": 0, "skipped": 0, "errors": []}
    local = []
    if config.AUDIO.exists():
        for p in sorted(config.AUDIO.glob("*.opus")):
            if not NAME_RE.match(p.name):
                continue
            date = f"{p.name[0:4]}-{p.name[4:6]}-{p.name[6:8]}"
            key = f"{prefix}/audio/{date}/{p.name}"
            local.append((p, key))
    remote = {o["Key"]: int(o.get("Size") or 0)
              for o in _list_objects(c, bucket, f"{prefix}/audio/")}
    todo = []
    skipped = 0
    for p, key in local:
        try:
            size = p.stat().st_size
        except OSError:
            continue
        if remote.get(key) == size:
            skipped += 1
        else:
            todo.append((p, key))
    uploaded = 0
    uploaded_bytes = 0
    errors = []
    t0 = time.time()

    def one(item):
        path, key = item
        cpu_path = str(path)
        try:
            size = os.path.getsize(cpu_path)
            _put_file(c, bucket, key, cpu_path, "audio/ogg")
            return key, size, None
        except Exception as e:
            return key, 0, str(e)[:200]

    if todo:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
            for key, size, err in ex.map(one, todo):
                heartbeat()
                if err:
                    errors.append({"key": key, "error": err})
                else:
                    uploaded += 1
                    uploaded_bytes += size
                    if not quiet and uploaded % 50 == 0:
                        _log(f"audio: {uploaded}/{len(todo)} uploaded ({uploaded_bytes / 1e6:.1f} MB)", quiet=True)
    pruned = 0
    if config.S3_AUDIO_KEEP_DAYS > 0:
        cutoff = (dt.date.today() - dt.timedelta(days=config.S3_AUDIO_KEEP_DAYS)).isoformat()
        for obj in _list_objects(c, bucket, f"{prefix}/audio/"):
            m = re.search(r"/audio/(\d{4}-\d{2}-\d{2})/", obj["Key"])
            if m and m.group(1) < cutoff:
                if _delete_object(c, bucket, obj["Key"]):
                    pruned += 1
    return {"enabled": True, "local": len(local), "uploaded": uploaded,
            "skipped": skipped, "bytes": uploaded_bytes, "pruned": pruned,
            "seconds": round(time.time() - t0, 1), "errors": errors[:10],
            "errorCount": len(errors)}


def run(quiet=False, audio=None):
    """Full sync under a lock. Returns the state dict (also written to disk)."""
    if not configured():
        return {"ok": False, "skipped": True, "reason": "S3 is not configured"}
    if not acquire_lock():
        return {"ok": False, "busy": True}
    t0 = time.time()
    try:
        bucket, prefix = config.S3_BUCKET, config.S3_PREFIX or "diary"
        try:
            prev = read_state()
            prev["attempt"] = time.time()
            write_state(prev)
        except Exception:
            pass
        c = client()
        _log(f"s3 sync start: bucket={bucket} prefix={prefix}", quiet=quiet)
        errors = []
        result = {"bucket": bucket, "prefix": prefix}
        for name, fn in (("zip", lambda: sync_zip(c, bucket, prefix)),
                         ("text", lambda: sync_text(c, bucket, prefix))):
            try:
                result[name] = fn()
                heartbeat()
            except Exception as e:
                errors.append(f"{name}: {str(e)[:200]}")
                result[name] = {"error": str(e)[:200]}
                _log(f"s3 {name} failed: {str(e)[:200]}", quiet=quiet)
        try:
            enabled = config.S3_AUDIO if audio is None else bool(audio)
            result["audio"] = sync_audio(c, bucket, prefix, quiet=quiet, enabled=enabled)
            if result["audio"].get("errorCount"):
                errors.append(f"audio: {result['audio']['errorCount']} upload(s) failed")
        except Exception as e:
            errors.append(f"audio: {str(e)[:200]}")
            result["audio"] = {"error": str(e)[:200]}
            _log(f"s3 audio failed: {str(e)[:200]}", quiet=quiet)
        result.update({"at": time.time(), "ok": not errors, "errors": errors[:10],
                       "seconds": round(time.time() - t0, 1)})
        write_state(result)
        zip_part = result.get("zip") or {}
        text_part = result.get("text") or {}
        aud = result.get("audio") or {}
        _log("s3 sync done in %.1fs: zip %s, text %s, audio %s uploaded/%s skipped%s" % (
            result["seconds"], zip_part.get("key") or zip_part.get("error"),
            text_part.get("datedKey") or text_part.get("error"),
            aud.get("uploaded", 0), aud.get("skipped", 0),
            ("; errors: " + "; ".join(errors)) if errors else ""), quiet=quiet)
        return result
    finally:
        release_lock()


def maybe_spawn(interval_hours=None):
    """Start a background text-only sync when configured and the last attempt is stale.

    Called from the watcher's backup hook; returns True when a subprocess was
    spawned, False otherwise. Never raises.
    """
    try:
        if not configured():
            return False
        hours = config.S3_SYNC_HOURS if interval_hours is None else float(interval_hours)
        st = read_state()
        last = max(float(st.get("at") or 0), float(st.get("attempt") or 0))
        if last and time.time() - last < hours * 3600:
            return False
        if LOCK.exists():
            try:
                owner = int(LOCK.read_text(encoding="utf-8").strip() or "0")
                age = time.time() - LOCK.stat().st_mtime
            except Exception:
                owner, age = 0, 0
            if owner and config.pid_alive(owner) and age < STALE_LOCK:
                return False
            if not owner and age < STALE_LOCK:
                return False
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "s3backup.py")
        kwargs = {"cwd": os.path.dirname(script), "stdout": subprocess.DEVNULL,
                  "stderr": subprocess.DEVNULL}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        args = [sys.executable, script, "--quiet"]
        if not config.S3_AUDIO:
            args.append("--no-audio")
        subprocess.Popen(args, **kwargs)
        return True
    except Exception:
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio", action="store_true", help="optional: also upload audio chunks")
    ap.add_argument("--no-audio", action="store_true", help="text only (default unless s3_audio is on)")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    if args.audio:
        audio = True
    elif args.no_audio:
        audio = False
    else:
        audio = config.S3_AUDIO
    res = run(quiet=args.quiet, audio=audio)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else (0 if res.get("skipped") else 1)


if __name__ == "__main__":
    sys.exit(main())
