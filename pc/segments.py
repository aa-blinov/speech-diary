"""Edit or hide single transcript rows without racing the live watcher.

The day file is rewritten under `pipeline.lock` (the watcher holds the same
lock while appending a chunk), via temp file + retried replace. Only the
matching row is touched; the rest keeps its order and fields (`sim`, `hidden`).
"""
import datetime as dt
import json
import os
import re
import time

import config

PIPELINE_LOCK = config.ROOT / "pipeline.lock"
NAME_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})-\d{6}\.opus$")


class Busy(Exception):
    """The pipeline held its lock longer than we were willing to wait."""


def _acquire(limit=90):
    deadline = time.time() + limit
    while True:
        try:
            fd = os.open(str(PIPELINE_LOCK), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return
        except FileExistsError:
            try:
                with open(PIPELINE_LOCK, encoding="utf-8") as f:
                    owner = int((f.read().strip() or "0"))
            except Exception:
                owner = 0
            try:
                age = time.time() - os.path.getmtime(PIPELINE_LOCK)
            except OSError:
                continue
            # dead owner or a lock older than the stale limit: take over
            if not ((owner and config.pid_alive(owner)) or (not owner and age < 7200)):
                try:
                    os.remove(PIPELINE_LOCK)
                    continue
                except OSError:
                    pass
            if time.time() >= deadline:
                raise Busy("pipeline is busy, try again in a minute")
            time.sleep(0.25)
        except OSError as e:
            raise Busy(str(e))


def _release():
    try:
        os.remove(PIPELINE_LOCK)
    except OSError:
        pass


def day_for(file):
    m = NAME_RE.match(file or "")
    if not m:
        return None
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"


def _same_ts(a, b):
    """Compare ISO timestamps by value: '.274' and '.274000' are the same moment."""
    if a == b:
        return True
    try:
        return dt.datetime.fromisoformat(str(a)) == dt.datetime.fromisoformat(str(b))
    except Exception:
        return False


def edit_row(file, start, end, text=None, hidden=None):
    """Change the text and/or hidden flag of one row. Returns the new row or None."""
    date = day_for(file)
    if not date or not start or not end:
        return None
    path = config.TRANS / (date + ".jsonl")
    if not path.exists():
        return None
    _acquire()
    try:
        with open(path, encoding="utf-8") as f:
            rows = [json.loads(line) for line in f if line.strip()]
        target = None
        for r in rows:
            if r.get("file") != file:
                continue
            if _same_ts(r.get("start"), start) and _same_ts(r.get("end"), end):
                target = r
                break
        if target is None:
            return None
        if text is not None:
            new_text = re.sub(r"\s+", " ", str(text)).strip()
            if len(new_text) > 2000:
                raise ValueError("текст слишком длинный")
            if new_text:
                target["text"] = new_text
            else:
                target["text"] = ""
        if hidden is not None:
            if hidden:
                target["hidden"] = True
            else:
                target.pop("hidden", None)
        tmp = str(path) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        config.replace_retry(tmp, str(path))
        return {"file": target.get("file"), "start": target.get("start"),
                "end": target.get("end"), "text": target.get("text") or "",
                "hidden": bool(target.get("hidden"))}
    finally:
        _release()
