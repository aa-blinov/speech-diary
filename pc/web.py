"""
Web dashboard: recording state, transcripts, voice profile.
Usage: python web.py --port 8090
"""
import argparse
import hmac
import ipaddress
import math
import mimetypes
import datetime as dt
import glob
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import speaker
import config
import insights
import mobile
import profanity
import searchindex
import segments
import store
import textsearch
import voicecache

AUDIO = str(config.AUDIO)
TRANS = str(config.TRANS)
STATE = str(config.STATE)
PIPELINE_LOG = str(config.PIPELINE_LOG)
ST_CONFIG = str(config.SYNCTHING_CONFIG)
ST_API = config.SYNCTHING_API
PHONE_ID = config.PHONE_ID
BUILD = str(config.UI_BUILD)
PHONE_OFFSET = str(config.PHONE_OFFSET)
ADB = config.ADB
SERIAL = config.SERIAL
WEB_LOCK = config.ROOT / "web.lock"

_status_cache = {"at": 0.0, "val": None, "fail_until": 0.0}
_status_lock = threading.Lock()
_st_cache = {"at": 0.0, "val": None}
STATUS_TTL = 5
STATUS_BACKOFF = 60


def _aged_status(now):
    cached = _status_cache["val"]
    if cached is None:
        return None
    age = cached["age"]
    return {**cached, "age": (age + now - _status_cache["at"]) if age is not None else None}


def phone_status():
    """Phone status over adb; the synced file is the fallback.

    Only one request at a time runs adb; others reuse the cached value, so a
    stalled phone never piles up subprocesses.
    """
    now = time.time()
    if (_status_cache["val"] is not None
            and (now - _status_cache["at"] < STATUS_TTL or now < _status_cache["fail_until"])):
        return _aged_status(now)
    if not _status_lock.acquire(blocking=False):
        return _aged_status(now)
    try:
        now = time.time()
        if (_status_cache["val"] is not None
                and (now - _status_cache["at"] < STATUS_TTL or now < _status_cache["fail_until"])):
            return _aged_status(now)

        val = None
        try:
            raw = subprocess.run(
                config.adb_args() + ["shell", "cat /sdcard/rec/status.json; echo '@@'; date +%s"],
                capture_output=True, text=True, timeout=4,
            ).stdout
            head, _, tail = raw.partition("@@")
            data = json.loads(head.strip())
            phone_now = float(tail.strip())
            ts = data.get("ts")
            val = {
                "chunk": data.get("chunk") or "",
                "age": max(0.0, phone_now - float(ts)) if isinstance(ts, (int, float)) else None,
                "src": "adb",
            }
        except Exception:
            val = None

        if val is None:
            _status_cache["fail_until"] = now + STATUS_BACKOFF
            try:
                path = os.path.join(AUDIO, "status.json")
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
                val = {"chunk": data.get("chunk") or "", "age": now - os.path.getmtime(path), "src": "file"}
            except Exception:
                val = None

        _status_cache["at"] = time.time()
        _status_cache["val"] = val
        return val
    finally:
        _status_lock.release()

NAME_RE = re.compile(r"^(\d{8})-(\d{6})\.opus$")
DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
# App shell metadata with no diary content; the browser fetches the manifest
# without cookies, so requiring a token there would only break installation.
PUBLIC_PATHS = {"/manifest.webmanifest", "/robots.txt"}


def st_connected():
    now = time.time()
    if now - _st_cache["at"] < STATUS_TTL:
        return _st_cache["val"]
    val = None
    try:
        with open(ST_CONFIG, encoding="utf-8") as f:
            key = re.search(r"<apikey>([^<]+)</apikey>", f.read())
        if not key:
            return None
        req = urllib.request.Request(ST_API + "/system/connections",
                                     headers={"X-API-Key": key.group(1)})
        with urllib.request.urlopen(req, timeout=2) as r:
            data = json.load(r)
        c = (data.get("connections") or {}).get(PHONE_ID)
        val = bool(c and c.get("connected"))
    except Exception:
        val = None
    _st_cache["at"] = time.time()
    _st_cache["val"] = val
    return val


_audio_cache = {"at": 0.0, "val": []}
AUDIO_POLL_TTL = 1.0


def audio_files():
    """Chunk list, cached for a second: /api/state polls every 5 s."""
    now = time.time()
    if now - _audio_cache["at"] < AUDIO_POLL_TTL:
        return _audio_cache["val"]
    try:
        names = [n for n in os.listdir(AUDIO) if NAME_RE.match(n)]
    except OSError:
        names = []
    out = []
    for n in names:
        try:
            st = os.stat(os.path.join(AUDIO, n))
        except OSError:
            continue
        out.append({"name": n, "size": st.st_size, "mtime": st.st_mtime})
    out.sort(key=lambda x: x["name"])
    _audio_cache["at"] = time.time()
    _audio_cache["val"] = out
    return out


_done_cache = {"key": None, "val": set()}


def done_files():
    try:
        st = os.stat(STATE)
        key = (st.st_mtime_ns, st.st_size)
    except OSError:
        return set()
    if _done_cache["key"] == key:
        return _done_cache["val"]
    try:
        with open(STATE, encoding="utf-8") as f:
            data = set(json.load(f))
    except Exception:
        data = set()
    _done_cache["key"] = key
    _done_cache["val"] = data
    return data


_seg_cache = {}
_seg_lock = threading.Lock()
SEG_CACHE_DAYS = 90


def _day_segments_all(date):
    """All parseable rows of a day, cached until the file's mtime/size changes."""
    p = os.path.join(TRANS, date + ".jsonl")
    try:
        st = os.stat(p)
        key = (st.st_mtime_ns, st.st_size)
    except OSError:
        return []
    with _seg_lock:
        hit = _seg_cache.get(date)
    if hit and hit[0] == key:
        return hit[1]
    segs = []
    try:
        with open(p, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    o = json.loads(line)
                    t0 = dt.datetime.fromisoformat(o["start"])
                    t1 = dt.datetime.fromisoformat(o["end"])
                except Exception:
                    continue
                text = (o.get("text") or "").strip()
                # rows without a single letter or digit are silence artefacts;
                # dropping them here keeps /api/day.total equal to state.segments
                if not re.search(r"[0-9A-Za-zА-Яа-яЁё]", text):
                    continue
                segs.append({"t0": t0, "t1": t1, "text": text,
                             "hidden": bool(o.get("hidden")),
                             "file": o.get("file", ""), "sim": o.get("sim")})
    except OSError:
        segs = []
    segs.sort(key=lambda s: s["t0"])
    with _seg_lock:
        if len(_seg_cache) >= SEG_CACHE_DAYS and date not in _seg_cache:
            try:
                _seg_cache.pop(next(iter(_seg_cache)))
            except StopIteration:
                pass
        _seg_cache[date] = (key, segs)
    return segs


def load_segments(date, include_hidden=False):
    segs = _day_segments_all(date)
    if include_hidden:
        return list(segs)
    return [s for s in segs if not s["hidden"]]


def dates_available():
    ds = [os.path.basename(p)[:-6] for p in glob.glob(os.path.join(TRANS, "*.jsonl"))]
    return sorted(d for d in ds if DATE_RE.match(d))


def _search_cutoff(days):
    if not days:
        return None
    try:
        return (dt.date.fromisoformat(phone_today())
                - dt.timedelta(days=int(days) - 1)).isoformat()
    except Exception:
        return None


def _format_hit(date, start_ts, text, shift):
    try:
        t = dt.datetime.fromisoformat(start_ts).strftime("%H:%M:%S")
        if shift:
            t = (dt.datetime.fromisoformat(start_ts)
                 + dt.timedelta(minutes=shift)).strftime("%H:%M:%S")
    except Exception:
        return None
    return {"date": date, "t": t, "text": text}


def search_transcripts(term, offset=0, limit=50, max_scan=None, shift=0, days=None):
    """Word search with Russian endings, across days newest first.

    "Караганда" finds "Караганду" and "Караганде"; several words are combined
    with AND. Hidden rows are skipped. `days` limits the search to the last N
    days ending today (phone date). `shift` moves the reported time of day the
    same way /api/day does.

    Served from the SQLite FTS5 index (`searchindex`); if FTS5 is not
    available in this Python build, falls back to the linear scan.
    """
    q = (term or "").strip()
    if len(q) < 2 or not textsearch.query_stems(q):
        return [], 0
    if max_scan is None:
        res = searchindex.search(q, offset, limit, _search_cutoff(days))
        if res is not None:
            hits = []
            for date, start_ts, text in res[0]:
                hit = _format_hit(date, start_ts, text, shift)
                if hit:
                    hits.append(hit)
            return hits, res[1]
    return _scan_search(q, offset, limit, max_scan=max_scan, shift=shift, days=days)


def _scan_search(term, offset=0, limit=50, max_scan=None, shift=0, days=None):
    q = (term or "").strip()
    stems = textsearch.query_stems(q)
    if len(q) < 2 or not stems:
        return [], 0
    cutoff = _search_cutoff(days)
    hits = []
    total = 0
    for path in sorted(glob.glob(os.path.join(TRANS, "*" + ".jsonl")), reverse=True):
        date = os.path.basename(path)[:-6]
        if cutoff and date < cutoff:
            continue
        try:
            with open(path, encoding="utf-8") as f:
                lines = f.readlines()
        except Exception:
            continue
        found = []
        for line in lines:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except Exception:
                continue
            if row.get("hidden"):
                continue
            text = row.get("text") or ""
            if not textsearch.text_matches(text, stems):
                continue
            found.append((row.get("start") or "", text))
        # a day file is appended in processing order, which can differ from
        # recording order (late sync, recovered chunks); sort by time explicitly
        found.sort(key=lambda x: x[0], reverse=True)
        for start_ts, text in found:
            if offset <= total < offset + limit:
                hit = _format_hit(date, start_ts, text, shift)
                if hit:
                    hits.append(hit)
            total += 1
            if max_scan and total >= max_scan:
                return hits, total
    return hits, total


_tail_cache = {"key": None, "val": []}


def tail(path, n=8):
    try:
        st = os.stat(path)
        key = (path, st.st_mtime_ns, st.st_size, n)
        if _tail_cache["key"] == key:
            return _tail_cache["val"]
        data = open(path, "rb").read()
    except OSError:
        return []
    out = []
    for b in data.splitlines()[-n:]:
        for enc in ("utf-8", "cp866"):
            try:
                out.append(b.decode(enc))
                break
            except UnicodeDecodeError:
                continue
        else:
            out.append(b.decode("utf-8", "replace"))
    _tail_cache["key"] = key
    _tail_cache["val"] = out
    return out


def phone_offset():
    try:
        return int(open(PHONE_OFFSET, encoding="ascii").read().strip())
    except Exception:
        return 360


def phone_today():
    """The current date on the phone: the diary day is decided by its clock."""
    try:
        return (dt.datetime.now(dt.timezone.utc)
                + dt.timedelta(minutes=phone_offset())).strftime("%Y-%m-%d")
    except Exception:
        return dt.date.today().isoformat()


def audio_is_today(name):
    """Playback is allowed only for chunks recorded today (phone date)."""
    return bool(NAME_RE.match(name or "")) and name[:8] == phone_today().replace("-", "")


RERATE_STALE_SEC = 180
_rerate_resume = {"at": 0.0}


def rating_state():
    """Progress of the background similarity recompute.

    A state file that still says "running" without a fresh lock heartbeat or
    progress for RERATE_STALE_SEC belongs to a dead worker. Report it as stale
    and not running, so the dashboard never hangs on "считаю близость".
    """
    try:
        with open(config.ROOT / "rerate.state.json", encoding="utf-8") as f:
            st = json.load(f)
    except Exception:
        return None
    if not st.get("running"):
        return st
    lock = config.ROOT / "rerate.lock"
    now = time.time()
    try:
        locked = lock.exists() and (now - lock.stat().st_mtime) < RERATE_STALE_SEC
    except OSError:
        locked = False
    if locked and now - float(st.get("at") or 0) < RERATE_STALE_SEC:
        return st
    return {**st, "running": False, "stale": True}


def start_rerate():
    """Recalculate `sim` for stored transcripts in a separate process."""
    st = rating_state()
    again = config.ROOT / "rerate.again"
    if st and st.get("running"):
        # a live worker is using the old profile: ask it to make one more pass
        try:
            again.touch()
        except OSError:
            pass
        return
    lock = config.ROOT / "rerate.lock"
    try:
        if lock.exists():
            try:
                owner = int((lock.read_text(encoding="utf-8").strip() or "0"))
            except Exception:
                owner = 0
            age = time.time() - lock.stat().st_mtime
            alive = bool(owner and config.pid_alive(owner))
            if alive and age < RERATE_STALE_SEC:
                again.touch()
                return
            if not owner and age < RERATE_STALE_SEC:
                again.touch()
                return
            # dead owner or stale heartbeat: take over
            lock.unlink()
    except OSError:
        pass
    try:
        again.unlink()
    except OSError:
        pass
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rerate.py")
    try:
        subprocess.Popen(
            [sys.executable, script],
            cwd=os.path.dirname(script),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        pass


def mark_off(a):
    return None if a is None else round(float(a), 3)


def feed_marks(segs):
    try:
        return store.get_marks(sorted({s["file"] for s in segs if s.get("file")}))
    except Exception:
        return {}


def task_key(text):
    return re.sub(r"\s+", " ", str(text)).strip().lower().rstrip(" .!?")


def build_all_tasks():
    """Open tasks across all days, deduplicated by text; done ones at the end."""
    done_map = store.get_all_tasks()
    merged = {}
    for date, data in store.insights_ok():
        for raw in data.get("tasks") or []:
            text = re.sub(r"\s+", " ", str(raw)).strip()
            key = task_key(text)
            if not key:
                continue
            item = merged.setdefault(key, {"key": key, "text": text, "dates": [], "doneDates": []})
            if date not in item["dates"]:
                item["dates"].append(date)
            if done_map.get((date, text), False) and date not in item["doneDates"]:
                item["doneDates"].append(date)
    open_items, done_items = [], []
    for item in merged.values():
        item["dates"].sort(reverse=True)
        item["done"] = len(item["doneDates"]) >= len(item["dates"])
        (done_items if item["done"] else open_items).append(item)
    open_items.sort(key=lambda x: x["dates"][0], reverse=True)
    done_items.sort(key=lambda x: x["dates"][0], reverse=True)
    return open_items + done_items


def task_occurrences(text):
    """Every (date, exact_text) of a task matching the text, ignoring case/dots."""
    key = task_key(text)
    out = []
    for date, data in store.insights_ok():
        for raw in data.get("tasks") or []:
            t = re.sub(r"\s+", " ", str(raw)).strip()
            if task_key(t) == key:
                out.append((date, t))
    return out


def build_review(days=7, end=None):
    """Local multi-day review built from the latest insight of each day."""
    days = max(1, min(365, int(days or 7)))
    end = clean_date(end) or phone_today()
    start = (dt.date.fromisoformat(end) - dt.timedelta(days=days - 1)).isoformat()
    done_map = store.get_all_tasks()
    counters = {k: {} for k in ("people", "places", "topics", "money", "health",
                                "curious", "promises", "open")}
    mood_labels, energies = {}, []
    tasks_total = tasks_done = 0
    open_tasks, seen_tasks, dates = [], set(), []
    for date, data in store.insights_ok():
        if date < start or date > end:
            continue
        dates.append(date)
        for field, counter in counters.items():
            for raw in data.get(field) or []:
                s = re.sub(r"\s+", " ", str(raw)).strip()
                if s:
                    counter[s] = counter.get(s, 0) + 1
        mood = data.get("mood") if isinstance(data.get("mood"), dict) else {}
        if mood.get("label"):
            mood_labels[str(mood["label"])] = mood_labels.get(str(mood["label"]), 0) + 1
        if isinstance(mood.get("energy"), (int, float)):
            energies.append(float(mood["energy"]))
        for raw in data.get("tasks") or []:
            t = re.sub(r"\s+", " ", str(raw)).strip()
            if not t:
                continue
            tasks_total += 1
            if done_map.get((date, t), False):
                tasks_done += 1
            else:
                key = task_key(t)
                if key not in seen_tasks:
                    seen_tasks.add(key)
                    open_tasks.append({"text": t, "date": date})

    def top(counter, n=8):
        return [{"text": k, "count": v}
                for k, v in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))[:n]]

    return {
        "days": days, "from": start, "to": end, "dates": dates,
        "mood": {
            "top": top(mood_labels, 3),
            "energyAvg": round(sum(energies) / len(energies), 1) if energies else None,
        },
        "topics": top(counters["topics"]), "people": top(counters["people"]),
        "places": top(counters["places"]), "money": top(counters["money"], 10),
        "health": top(counters["health"]), "curious": top(counters["curious"]),
        "promises": top(counters["promises"], 10), "open": top(counters["open"], 10),
        "tasks": {"total": tasks_total, "done": tasks_done, "open": open_tasks[:30]},
    }


def feed_row(s, marks=None):
    # offsets come from the unshifted timestamps: with a client in another
    # timezone the "this is me" button would cut the wrong fragment
    m = NAME_RE.match(s["file"])
    off_a = off_b = None
    if m:
        fs = dt.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
        off_a = (s.get("raw0", s["t0"]) - fs).total_seconds()
        off_b = (s.get("raw1", s["t1"]) - fs).total_seconds()
    mark = marks.get((s["file"], mark_off(off_a))) if marks else None
    raw_t0 = s.get("raw0", s["t0"])
    raw_t1 = s.get("raw1", s["t1"])
    return {"t": s["t0"].strftime("%H:%M:%S"), "text": s["text"],
            "sim": s["sim"], "file": s["file"], "mark": mark,
            "hidden": bool(s.get("hidden")),
            "t0": s["t0"].isoformat(), "t1": s["t1"].isoformat(),
            # unshifted phone-time timestamps: the key for editing/hiding a row
            "r0": raw_t0.isoformat(), "r1": raw_t1.isoformat(),
            "a": off_a, "b": off_b}


def day_feed(date, tz=None, offset=0, limit=200, around=None, include_hidden=False):
    """Newest-first page of a day, so history is not capped at the live feed.

    `around` ("HH:MM:SS", in the client's time) picks the page that holds the
    row nearest to that time; the page starts half a page above it and the
    response `offset` says where it starts.
    """
    shift = (tz - phone_offset()) if tz is not None else 0
    segs = load_segments(date, include_hidden=include_hidden)
    if shift:
        segs = [{"t0": s["t0"] + dt.timedelta(minutes=shift),
                 "t1": s["t1"] + dt.timedelta(minutes=shift),
                 "raw0": s["t0"], "raw1": s["t1"],
                 "text": s["text"], "file": s["file"], "sim": s["sim"],
                 "hidden": s.get("hidden", False)} for s in segs]
    rev = segs[::-1]
    if around:
        m = re.match(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$", around)
        if m and rev:
            want = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3) or 0)
            idx = min(range(len(rev)), key=lambda i: abs(
                rev[i]["t0"].hour * 3600 + rev[i]["t0"].minute * 60 + rev[i]["t0"].second - want))
            offset = max(0, idx - limit // 2)
    page = rev[offset:offset + limit]
    marks = feed_marks(page)
    return {"date": date, "total": len(segs), "offset": offset, "limit": limit,
            "feed": [feed_row(s, marks) for s in page]}


_days_cache = {}


def day_minutes(date):
    """Minutes of speech in a day file, cached until the file changes."""
    p = os.path.join(TRANS, date + ".jsonl")
    try:
        stt = os.stat(p)
    except OSError:
        return 0
    key = (stt.st_mtime, stt.st_size)
    hit = _days_cache.get(date)
    if hit and hit[0] == key:
        return hit[1]
    sec = sum((s["t1"] - s["t0"]).total_seconds() for s in load_segments(date))
    val = round(sec / 60)
    _days_cache[date] = (key, val)
    return val


def month_minutes(month):
    """{date: minutes} for the days of YYYY-MM that have a transcript."""
    return {d: day_minutes(d) for d in dates_available() if d.startswith(month + "-")}


def build_state(date, tz=None, with_feed=True):
    shift = (tz - phone_offset()) if tz is not None else 0
    segs = load_segments(date)
    if shift:
        segs = [{"t0": s["t0"] + dt.timedelta(minutes=shift),
                 "t1": s["t1"] + dt.timedelta(minutes=shift),
                 "raw0": s["t0"], "raw1": s["t1"],
                 "text": s["text"], "file": s["file"], "sim": s["sim"]} for s in segs]
    hours = [0.0] * 24
    for s in segs:
        hours[s["t0"].hour] += (s["t1"] - s["t0"]).total_seconds()

    files = audio_files()
    done = done_files()
    pending = [f for f in files if f["name"] not in done]
    last_chunk = files[-1] if files else None
    now = time.time()

    status = phone_status() or {}
    beat_age = status.get("age")
    chunk_age = None
    chunk = status.get("chunk") or ""
    if chunk:
        try:
            t = dt.datetime.strptime(chunk, "%Y%m%d-%H%M%S").replace(
                tzinfo=dt.timezone(dt.timedelta(minutes=phone_offset())))
            chunk_age = now - t.timestamp()
        except Exception:
            chunk_age = None

    try:
        free_gb = round(shutil.disk_usage(str(config.ROOT)).free / 1e9, 1)
    except Exception:
        free_gb = None

    last = segs[-1] if segs else None
    recent = segs[-80:][::-1] if with_feed else []
    marks = feed_marks(recent)
    feed = [feed_row(s, marks) for s in recent]
    try:
        watcher_age = max(0.0, now - os.path.getmtime(str(config.ROOT / "watch.lock")))
    except OSError:
        watcher_age = None

    rating = rating_state()
    if rating and rating.get("stale") and os.path.exists(speaker.PROFILE):
        # a worker died mid-run: resume once, at most every 10 minutes, so a
        # repeatedly crashing pass cannot become a spawn loop
        if now >= _rerate_resume["at"]:
            _rerate_resume["at"] = now + 600
            start_rerate()
    return {
        "date": date,
        "today": phone_today(),
        "dates": dates_available(),
        "hours": hours,
        "totalSec": sum(hours),
        "segments": sum(1 for s in segs if re.search(r"[0-9A-Za-zА-Яа-яЁё]", s["text"])),
        "feed": feed,
        "profile": os.path.exists(speaker.PROFILE),
        "threshold": speaker.suggest_threshold(),
        "last": ({"t": last["t0"].strftime("%H:%M:%S"), "text": last["text"]} if last else None),
        "phone": {"chunks": len(files),
                  "lastAge": (now - last_chunk["mtime"]) if last_chunk else None,
                  "synced": st_connected(),
                  "beatAge": beat_age, "beatSrc": status.get("src"), "chunkAge": chunk_age,
                  "chunkLen": config.CHUNK_SECONDS, "watcherAge": watcher_age},
        "pipeline": {"done": len(done), "pending": len(pending),
                     "lastRun": (now - os.path.getmtime(PIPELINE_LOG)) if os.path.exists(PIPELINE_LOG) else None,
                     "tail": tail(PIPELINE_LOG, 6)},
        "diskFreeGB": free_gb,
        "rating": rating,
        "profanity": profanity.count_many(s["text"] for s in segs),
    }




APP_HTML = """<!doctype html>
<html lang="ru"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#070a0e">
<meta http-equiv="refresh" content="5">
<title>Дневник речи</title>
<style>
:root{--bg:#070a0e;--paper:#f2ecdd;--dim:#a49e8e;--line:#26313a;--red:#e2674c;--sage:#a9bb95}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--paper);font:15px/1.45 -apple-system,Segoe UI,Roboto,sans-serif;-webkit-font-smoothing:antialiased}
.wrap{max-width:520px;margin:0 auto;padding:14px 16px 40px}
header{display:flex;align-items:baseline;border-bottom:1px solid var(--line);padding-bottom:10px}header>.date{margin-left:auto}
h1{font-size:15px;font-weight:500;margin:0}
.date{margin-left:auto;color:var(--dim);font-size:12px}
.state{display:flex;align-items:center;margin:12px 0 4px;font-size:14px}.state>*{margin-right:8px}
.dot{width:8px;height:8px;border-radius:50%;background:#5b5446;flex:none}
.dot.live{background:var(--red)}
.dot.warn{background:#d9a441}
.mono{font-variant-numeric:tabular-nums;font-family:ui-monospace,Consolas,monospace}
.dim{color:var(--dim)}
.row{display:flex;justify-content:space-between;font-size:13px;padding:2px 0}.row>*{margin-left:12px}
.big{display:flex;margin:12px 0 6px}.big>div{margin-right:24px}
.big div{font-size:22px;font-variant-numeric:tabular-nums}
.big span{display:block;font-size:11px;color:var(--dim);margin-bottom:2px}
ul{list-style:none;margin:10px 0 0;padding:0}
li{display:flex;padding:8px 0;border-top:1px solid var(--line);font-size:14px;line-height:1.35}li>.t{margin-right:10px}
li .t{color:var(--dim);font-size:12px;min-width:58px;font-variant-numeric:tabular-nums;padding-top:2px}
a{color:var(--sage);font-size:12px;text-decoration:none;border-bottom:1px solid #a9bb9555;display:inline-block;padding:11px 0}
footer{margin-top:18px;font-size:11px;color:#6f7768}
</style></head><body><div class="wrap">
<header><h1>Дневник речи</h1><span class="date">@@DATE@@</span></header>
<div class="state"><span class="dot @@DOT@@"></span><b>@@STATE@@</b><span class="mono dim" id="chunk" data-age="@@AGE@@" data-len="@@LEN@@">@@CHUNK@@</span><span class="dim">@@SYNCED@@</span></div>
<div class="big">
  <div><span>речи</span>@@MINUTES@@</div>
  <div><span>фраз</span>@@SEGMENTS@@</div>
  <div><span>мат</span>@@MAT@@</div>
  <div><span>очередь</span>@@QUEUE@@</div>
</div>
<div class="row"><span class="dim">синхронизация</span><span>@@SYNCED_DETAIL@@</span></div>
<div class="row"><span class="dim">кусков в архиве</span><span class="mono">@@CHUNKS@@</span></div>
<ul>@@FEED@@</ul>
<p><a href="/">полный дашборд</a></p>
<footer>обновляется само · звук и текст остаются на твоих устройствах</footer>
</div><script>(function(){var el=document.getElementById("chunk");if(!el||!el.dataset.age)return;var age=parseFloat(el.dataset.age),len=parseFloat(el.dataset.len),at=Date.now();function f(s){var m=Math.floor(s/60),x=Math.floor(s%60);return m+":"+(x<10?"0":"")+x}setInterval(function(){var a=age+(Date.now()-at)/1000;el.textContent=a<len+2?f(a)+" / "+f(len):"новый кусок"},1000)})();</script></body></html>"""


def render_phone():
    date = (dates_available() or [dt.date.today().isoformat()])[-1]
    st = build_state(date)
    phone = st["phone"]
    beat = phone.get("beatAge")
    src = phone.get("beatSrc")
    live = beat is not None and beat < (90 if src == "file" else 32)
    warn = not live and beat is not None and beat < 900
    age_attr = ""
    len_attr = str(phone.get("chunkLen") or 60)
    if live:
        state = "пишет"
        dot = "live"
        chunk = ""
        if phone.get("chunkAge") is not None:
            age = int(phone["chunkAge"])
            length = phone.get("chunkLen") or 60
            age_attr = str(age)
            if age < length + 2:
                chunk = f"{age // 60}:{age % 60:02d} / {length // 60}:{length % 60:02d}"
            else:
                chunk = "новый кусок"
    else:
        state = "молчит" if warn else "не на связи"
        dot = "warn" if warn else ""
        ago = phone.get("lastAge")
        chunk = f"{int(ago)} с" if ago is not None and ago < 120 else (f"{int(ago / 60)} мин" if ago else "")

    def esc(s):
        return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    rows = []
    for item in st["feed"][:8]:
        if not item["text"].strip():
            continue
        rows.append(f'<li><span class="t mono">{item["t"]}</span><span>{esc(item["text"])}</span></li>')

    minutes = round(st["totalSec"] / 60)
    synced = "синк ок" if phone.get("synced") else ("нет синка" if phone.get("synced") is False else "синк ?")
    values = {
        "@@DATE@@": date,
        "@@DOT@@": dot,
        "@@STATE@@": state,
        "@@CHUNK@@": chunk,
        "@@AGE@@": age_attr,
        "@@LEN@@": len_attr,
        "@@SYNCED@@": synced,
        "@@MINUTES@@": f"{minutes} мин",
        "@@SEGMENTS@@": str(st["segments"]),
        "@@MAT@@": str((st.get("profanity") or {}).get("total", 0)),
        "@@QUEUE@@": str(st["pipeline"]["pending"]),
        "@@CHUNKS@@": str(phone["chunks"]),
        "@@SYNCED_DETAIL@@": "да" if phone.get("synced") else "нет",
        "@@FEED@@": "\n".join(rows) or '<li class="dim">за сегодня ещё нет фраз</li>',
    }
    html = APP_HTML
    for token, value in values.items():
        html = html.replace(token, value)
    return html


def clean_date(raw):
    """Empty -> None, valid YYYY-MM-DD -> itself, anything else -> ''."""
    if raw in (None, ""):
        return None
    return raw if isinstance(raw, str) and DATE_RE.match(raw) else ""


def latest_date():
    ds = dates_available()
    return ds[-1] if ds else dt.date.today().isoformat()


def parse_tz(q):
    """Client timezone offset in minutes; None when absent, error str when bad."""
    raw = q.get("tz", [""])[0]
    if raw == "":
        return None, None
    try:
        tz = int(raw)
    except ValueError:
        return None, "bad tz"
    if tz < -720 or tz > 840:
        return None, "bad tz"
    return tz, None


def parse_around(raw):
    """'HH:MM[:SS]' -> itself; empty -> None; bad or out of range -> error str."""
    if not raw:
        return None, None
    m = re.match(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$", raw)
    if not m:
        return None, "bad around"
    h, mi, s = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
    if h > 23 or mi > 59 or s > 60:
        return None, "bad around"
    return raw, None


class Handler(BaseHTTPRequestHandler):
    _set_token_cookie = False

    def log_message(self, *a):
        pass

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        if self._set_token_cookie and config.ACCESS_TOKEN:
            self.send_header("Set-Cookie", f"diary_token={config.ACCESS_TOKEN}; Path=/; HttpOnly; SameSite=Lax; Max-Age=31536000")
        super().end_headers()

    def _host_ok(self):
        """Only local/LAN names are accepted, so DNS rebinding cannot reach us."""
        raw = (self.headers.get("Host") or "").strip().lower()
        if not raw:
            return False
        if raw.startswith("["):
            host = raw[1:].split("]")[0]
        elif raw.count(":") == 1:
            host = raw.rsplit(":", 1)[0]
        else:
            host = raw
        if host in ("localhost", "127.0.0.1", "::1") or host == socket.gethostname().lower():
            return True
        try:
            ip = ipaddress.ip_address(host)
            return ip.is_private or ip.is_loopback or ip.is_link_local
        except ValueError:
            return host.endswith(".local") or "." not in host

    def _auth_ok(self):
        token = config.ACCESS_TOKEN
        if not token:
            return True
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        given = q.get("token", [""])[0]
        if given and hmac.compare_digest(given, token):
            self._set_token_cookie = True
            return True
        auth = self.headers.get("Authorization", "")
        if auth.startswith("Bearer ") and hmac.compare_digest(auth[7:], token):
            return True
        for part in self.headers.get("Cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "diary_token" and hmac.compare_digest(v, token):
                return True
        return False

    def _origin_ok(self):
        origin = self.headers.get("Origin")
        if not origin:
            return True
        host = self.headers.get("Host", "")
        return origin in (f"http://{host}", f"https://{host}")

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _body(self, limit=1_000_000):
        n = int(self.headers.get("Content-Length", 0) or 0)
        if n < 0 or n > limit:
            raise ValueError("bad body")
        return json.loads(self.rfile.read(n) or b"{}")

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        if not self._host_ok():
            self._json({"ok": False, "error": "bad host"}, 403)
            return
        if not self._auth_ok():
            self._json({"ok": False, "error": "unauthorized"}, 401)
            return
        if not self._origin_ok():
            self._json({"ok": False, "error": "bad origin"}, 403)
            return
        if "application/json" not in self.headers.get("Content-Type", ""):
            self._json({"ok": False, "error": "json expected"}, 415)
            return
        if path == "/api/tasks":
            try:
                req = self._body()
                if not isinstance(req, dict):
                    raise ValueError("bad json")
                text = req.get("text")
                done = req.get("done")
                if not isinstance(text, str) or not text.strip() or len(text) > 500:
                    raise ValueError("bad task")
                if not isinstance(done, bool):
                    raise ValueError("bad done")
                if req.get("global") is True:
                    # one checkbox in the cross-day task list ticks every day
                    for d, t in task_occurrences(text):
                        store.set_task(d, t, done)
                else:
                    d = clean_date(req.get("date"))
                    if not d:
                        raise ValueError("bad task")
                    store.set_task(d, text, done)
                self._json({"ok": True})
            except Exception as e:
                self._json({"ok": False, "error": str(e)}, 400)
            return
        if path == "/api/segment":
            try:
                req = self._body()
                if not isinstance(req, dict):
                    raise ValueError("bad json")
                file = os.path.basename(str(req.get("file") or ""))
                start, end = str(req.get("start") or ""), str(req.get("end") or "")
                if not NAME_RE.match(file) or not start or not end:
                    raise ValueError("bad segment")
                text = req.get("text") if "text" in req else None
                if text is not None and not isinstance(text, str):
                    raise ValueError("bad text")
                hidden = req.get("hidden") if "hidden" in req else None
                if hidden is not None and not isinstance(hidden, bool):
                    raise ValueError("bad hidden")
                row = segments.edit_row(file, start, end, text=text, hidden=hidden)
                if row is None:
                    self._json({"ok": False, "error": "not found"}, 404)
                    return
                self._json({"ok": True, "row": row})
            except segments.Busy as e:
                self._json({"ok": False, "error": str(e)}, 503)
            except Exception as e:
                self._json({"ok": False, "error": str(e)}, 400)
            return
        if path == "/api/ask":
            try:
                req = self._body()
                q = str((req if isinstance(req, dict) else {}).get("q") or "").strip()
                if len(q) < 2 or len(q) > 300:
                    raise ValueError("вопрос должен быть от 2 до 300 символов")
            except Exception as e:
                self._json({"ok": False, "error": str(e)}, 400)
                return
            try:
                self._json({"ok": True, **insights.answer_question(q)})
            except Exception as e:
                self._json({"ok": False, "error": str(e)}, 500)
            return
        if path == "/api/insights":
            try:
                req = self._body()
            except Exception:
                self._json({"ok": False, "error": "bad json"}, 400)
                return
            if not isinstance(req, dict):
                self._json({"ok": False, "error": "bad json"}, 400)
                return
            d = clean_date(req.get("date"))
            if not d:
                self._json({"ok": False, "error": "date required"}, 400)
                return
            date = d
            force = req.get("force") is True
            full = req.get("full") is True
            try:
                current = store.get_insight(date) or {}
            except Exception as e:
                self._json({"ok": False, "error": str(e)}, 500)
                return
            if (not force and current.get("status") == "running"
                    and time.time() - float(current.get("at") or 0) < 1800):
                self._json({"status": "running"})
                return
            script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "insights.py")
            args = [sys.executable, script]
            if force:
                args.append("--force")
            if full:
                args.append("--full")
            args += ["--", date]
            try:
                subprocess.Popen(args, cwd=os.path.dirname(script),
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self._json({"status": "running"})
            except Exception as e:
                self._json({"status": "error", "error": str(e)}, 500)
            return
        if path == "/api/llm/models":
            try:
                req = self._body()
                if not isinstance(req, dict):
                    raise ValueError("bad json")
                key = req.get("key")
                if key is not None and not isinstance(key, str):
                    raise ValueError("bad key")
                models = insights.fetch_models(key.strip() if key and key.strip() else None)
                self._json({"ok": True, "models": models, "llm": insights.llm_status()})
            except insights.LlmError as e:
                if e.status in (401, 403):
                    msg = "токен OpenCode Go не принят"
                elif e.status:
                    msg = f"OpenCode Go ответил HTTP {e.status}"
                else:
                    msg = "не удалось связаться с OpenCode Go"
                self._json({"ok": False, "error": msg, "status": e.status}, 400)
            except ValueError as e:
                self._json({"ok": False, "error": str(e)}, 400)
            except Exception as e:
                self._json({"ok": False, "error": str(e)}, 500)
            return
        if path == "/api/llm/check":
            try:
                req = self._body()
                if not isinstance(req, dict):
                    raise ValueError("bad json")
                key = req.get("key")
                model = req.get("model")
                if key is not None and not isinstance(key, str):
                    raise ValueError("bad key")
                if model is not None and not isinstance(model, str):
                    raise ValueError("bad model")
                res = insights.check_llm(
                    model=model.strip() if model and model.strip() else None,
                    key=key.strip() if key and key.strip() else None,
                )
                self._json({"ok": True, **res, "llm": insights.llm_status()})
            except insights.LlmError as e:
                if e.status in (401, 403):
                    msg = "токен OpenCode Go не принят"
                elif e.status == 429:
                    msg = "модель сейчас перегружена (HTTP 429)"
                elif e.status:
                    msg = f"модель ответила HTTP {e.status}"
                elif "empty answer" in e.body:
                    msg = "модель вернула пустой ответ"
                elif "bad answer" in e.body:
                    msg = "модель ответила не JSON"
                else:
                    msg = "модель не ответила: " + e.body[:120]
                self._json({"ok": False, "error": msg, "status": e.status}, 400)
            except ValueError as e:
                self._json({"ok": False, "error": str(e)}, 400)
            except Exception as e:
                self._json({"ok": False, "error": str(e)}, 500)
            return
        if path == "/api/settings":
            try:
                req = self._body()
                if not isinstance(req, dict):
                    raise ValueError("Настройки должны быть JSON-объектом")
                if req.get("action") == "preview":
                    # build the prompt for unsaved edits without storing anything
                    cfg = insights.validate_config(req.get("config"))
                    self._json({"ok": True, "preview": insights.prompts_for(cfg),
                                "hash": insights.config_hash(cfg)})
                    return
                if req.get("llm") is not None:
                    llm_req = req.get("llm")
                    if not isinstance(llm_req, dict):
                        raise ValueError("LLM: неверный формат настроек")
                    insights.set_llm_settings(
                        key=llm_req.get("key") if "key" in llm_req else None,
                        model=llm_req.get("model") if "model" in llm_req else None,
                    )
                if req.get("action") == "reset":
                    cfg = insights.reset_config()
                elif "config" in req:
                    cfg = insights.save_config(req.get("config"))
                else:
                    cfg = insights.get_config()
                self._json({
                    "ok": True,
                    "config": cfg,
                    "defaults": insights.default_config(),
                    "preview": insights.prompts_for(cfg),
                    "hash": insights.config_hash(cfg),
                    "llm": insights.llm_status(),
                })
            except ValueError as e:
                self._json({"ok": False, "error": str(e)}, 400)
            except Exception as e:
                self._json({"ok": False, "error": str(e)}, 500)
            return
        if path == "/api/enroll":
            self._enroll()
            return
        self._json({"ok": False, "error": "not found"}, 404)

    def _enroll(self):
        try:
            req = self._body()
        except Exception:
            self._json({"ok": False, "error": "bad json"}, 400)
            return
        if not isinstance(req, dict):
            self._json({"ok": False, "error": "bad json"}, 400)
            return
        action = req.get("action")
        if action not in (None, "reset", "unmark"):
            self._json({"ok": False, "error": "bad action"}, 400)
            return
        try:
            if action == "reset":
                speaker.reset()
                store.clear_marks()
                start_rerate()
                self._json({"ok": True, "threshold": None, "mark": None})
                return
            if "negative" in req and not isinstance(req["negative"], bool):
                raise ValueError("bad negative")
            name = os.path.basename(str(req.get("file") or ""))
            fname = NAME_RE.match(name)
            if not fname:
                raise ValueError("bad file")
            file_start = dt.datetime.strptime(fname.group(1) + fname.group(2), "%Y%m%d%H%M%S")
            if req.get("a") is not None or req.get("b") is not None:
                a = float(req["a"])
                b = float(req["b"])
            else:
                start = dt.datetime.fromisoformat(req["start"])
                end = dt.datetime.fromisoformat(req["end"])
                a = (start - file_start).total_seconds()
                b = (end - file_start).total_seconds()
            if not (math.isfinite(a) and math.isfinite(b) and a >= 0 and b > a
                    and b - a <= 30 and b <= 600):
                raise ValueError("bad range")
            off = mark_off(a)
            if action == "unmark":
                existing = store.get_mark(name, off)
                if existing:
                    speaker.remove_at(existing["kind"], existing["idx"])
                    store.delete_mark(name, off)
                    store.reindex_marks(existing["kind"], existing["idx"])
                    start_rerate()
                self._json({"ok": True, "mark": None, "threshold": speaker.suggest_threshold()})
                return
            kind = "neg" if req.get("negative") is True else "me"
            existing = store.get_mark(name, off)
            if existing and existing["kind"] == kind:
                speaker.remove_at(existing["kind"], existing["idx"])
                store.delete_mark(name, off)
                store.reindex_marks(existing["kind"], existing["idx"])
                start_rerate()
                self._json({"ok": True, "mark": None, "threshold": speaker.suggest_threshold()})
                return
            key = None
            if req.get("a") is not None and req.get("b") is not None:
                key = voicecache.key_for_seconds(name, a, b)
            elif isinstance(req.get("start"), str) and isinstance(req.get("end"), str):
                key = voicecache.offsets(req["start"], req["end"], name)
            v = None
            if key:
                try:
                    v = voicecache.load([key]).get(key)
                except Exception:
                    v = None
            if v is None:
                samples = voicecache.decode_chunk(name)
                if samples is None:
                    self._json({"ok": False, "error": "decode"}, 400)
                    return
                seg = voicecache.slice_samples(samples, int(round(a * 1000)), int(round(b * 1000)))
                v = speaker.embed(seg) if seg is not None else None
                if v is None:
                    self._json({"ok": False, "error": "short"}, 400)
                    return
                if key:
                    try:
                        voicecache.save_arrays([(key, v)])
                    except Exception:
                        pass
            if existing:
                speaker.remove_at(existing["kind"], existing["idx"])
                store.delete_mark(name, off)
                store.reindex_marks(existing["kind"], existing["idx"])
            idx = speaker.add_negative(v) if kind == "neg" else speaker.add_to_profile(v)
            store.set_mark(name, off, kind, idx)
            start_rerate()
            self._json({"ok": True, "mark": kind, "threshold": speaker.suggest_threshold()})
        except (ValueError, KeyError, TypeError) as e:
            self._json({"ok": False, "error": str(e)}, 400)
        except Exception as e:
            self._json({"ok": False, "error": str(e)}, 500)

    def do_HEAD(self):
        self.do_GET()

    def _send_bytes(self, data, ctype, cache=None):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        if cache:
            self.send_header("Cache-Control", cache)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def do_GET(self):
        if not self._host_ok():
            if self.path.startswith("/api/"):
                self._json({"ok": False, "error": "bad host"}, 403)
            else:
                self.send_error(403, "bad host")
            return
        parts = urllib.parse.urlsplit(self.path)
        path = parts.path
        if path not in PUBLIC_PATHS and not self._auth_ok():
            if self.path.startswith("/api/"):
                self._json({"ok": False, "error": "unauthorized"}, 401)
            else:
                self.send_error(401, "unauthorized")
            return
        q = urllib.parse.parse_qs(parts.query)
        if (self._set_token_cookie and "token" in q
                and not path.startswith("/api/") and not path.startswith("/audio/")):
            # the cookie is set now; drop the secret from the address bar and history
            rest = [(k, v) for k, vs in q.items() if k != "token" for v in vs]
            qs = urllib.parse.urlencode(rest)
            self.send_response(302)
            self.send_header("Location", path + ("?" + qs if qs else ""))
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path == "/api/state":
            d = clean_date(q.get("date", [""])[0])
            if d == "":
                self._json({"error": "bad date"}, 400)
                return
            tz, terr = parse_tz(q)
            if terr:
                self._json({"error": terr}, 400)
                return
            self._json(build_state(d or latest_date(), tz, q.get("feed", ["1"])[0] != "0"))
            return
        if path == "/api/insights":
            d = clean_date(q.get("date", [""])[0])
            if d == "":
                self._json({"error": "bad date"}, 400)
                return
            date = d or latest_date()
            ins = store.get_insight(date) or {"status": "none", "date": date}
            if ins.get("status") == "none":
                try:
                    if len("\n".join(insights.day_lines(date))) < 400:
                        ins = {"status": "empty", "date": date}
                except Exception:
                    pass
            if ins.get("status") == "running" and time.time() - float(ins.get("at") or 0) > 60:
                lock = config.ROOT / "insights.lock"
                alive = False
                try:
                    owner = int(lock.read_text(encoding="utf-8").strip() or "0")
                    age = time.time() - lock.stat().st_mtime
                    alive = bool(owner and config.pid_alive(owner) and age < 1800)
                except Exception:
                    alive = False
                if not alive:
                    ins["status"] = "error"
                    ins["errors"] = [{"error": "сборка прервана, нажми пересобрать"}]
            self._json(ins)
            return
        if path == "/api/day":
            d = clean_date(q.get("date", [""])[0])
            if d == "":
                self._json({"error": "bad date"}, 400)
                return
            date = d or latest_date()
            tz, terr = parse_tz(q)
            if terr:
                self._json({"error": terr}, 400)
                return
            try:
                offset = max(0, int(q.get("offset", ["0"])[0]))
            except ValueError:
                offset = 0
            try:
                limit = min(500, max(1, int(q.get("limit", ["200"])[0])))
            except ValueError:
                limit = 200
            around, aerr = parse_around(q.get("around", [""])[0])
            if aerr:
                self._json({"error": aerr}, 400)
                return
            include_hidden = q.get("hidden", ["0"])[0] == "1"
            self._json(day_feed(date, tz, offset, limit, around, include_hidden=include_hidden))
            return
        if path == "/api/days":
            month = q.get("month", [""])[0]
            if not re.match(r"^\d{4}-\d{2}$", month):
                self._json({"days": {}})
                return
            self._json({"month": month, "days": month_minutes(month)})
            return
        if path == "/api/search":
            term = q.get("q", [""])[0]
            try:
                offset = max(0, int(q.get("offset", ["0"])[0]))
            except ValueError:
                offset = 0
            try:
                limit = min(100, max(1, int(q.get("limit", ["50"])[0])))
            except ValueError:
                limit = 50
            tz, terr = parse_tz(q)
            if terr:
                self._json({"error": terr}, 400)
                return
            try:
                days = int(q.get("days", ["0"])[0])
            except ValueError:
                days = 0
            if days < 0 or days > 3650:
                days = 0
            shift = (tz - phone_offset()) if tz is not None else 0
            hits, total = search_transcripts(term, offset, limit, shift=shift, days=days or None)
            self._json({"hits": hits, "total": total, "offset": offset, "days": days})
            return
        if path == "/api/versions":
            d = clean_date(q.get("date", [""])[0])
            if d == "":
                self._json({"error": "bad date"}, 400)
                return
            date = d or latest_date()
            self._json({"date": date, "versions": store.list_versions(date)})
            return
        if path == "/api/builds":
            d = clean_date(q.get("date", [""])[0])
            if d == "":
                self._json({"error": "bad date"}, 400)
                return
            self._json({"builds": store.list_builds(d, 20)})
            return
        if path == "/api/tasks/all":
            self._json({"tasks": build_all_tasks()})
            return
        if path == "/api/tasks":
            d = clean_date(q.get("date", [""])[0])
            if d == "":
                self._json({"error": "bad date"}, 400)
                return
            self._json({"tasks": store.get_tasks(d) if d else {}})
            return
        if path == "/api/review":
            try:
                days = int(q.get("days", ["7"])[0])
            except ValueError:
                days = 7
            d = clean_date(q.get("end", [""])[0])
            if d == "":
                self._json({"error": "bad date"}, 400)
                return
            self._json(build_review(days, d or None))
            return
        if path == "/api/settings":
            cfg = insights.get_config()
            self._json({
                "config": cfg,
                "defaults": insights.default_config(),
                "preview": insights.prompts_for(cfg),
                "hash": insights.config_hash(cfg),
                "llm": insights.llm_status(),
            })
            return
        if path.startswith("/api/"):
            self._json({"error": "not found"}, 404)
            return
        if path == "/audio" or path.startswith("/audio/"):
            name = os.path.basename(urllib.parse.unquote(path[len("/audio/"):])) if path.startswith("/audio/") else ""
            p = os.path.join(AUDIO, name)
            if not (NAME_RE.match(name) and audio_is_today(name) and os.path.isfile(p)):
                self.send_error(404)
                return
            size = os.path.getsize(p)
            start, end, status = 0, size - 1, 200
            rng = self.headers.get("Range", "")
            if rng:
                m = re.match(r"^bytes=(\d*)-(\d*)$", rng.strip())
                if not m or (not m.group(1) and not m.group(2)):
                    self.send_error(416)
                    return
                if m.group(1):
                    start = int(m.group(1))
                    end = int(m.group(2)) if m.group(2) else size - 1
                else:
                    start = max(0, size - int(m.group(2)))
                    end = size - 1
                if start >= size or end < start:
                    self.send_error(416)
                    return
                end = min(end, size - 1)
                status = 206
            length = end - start + 1
            self.send_response(status)
            self.send_header("Content-Type", "audio/ogg")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(length))
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            if self.command != "HEAD":
                with open(p, "rb") as f:
                    f.seek(start)
                    left = length
                    while left > 0:
                        chunk = f.read(min(65536, left))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        left -= len(chunk)
            return
        if path in ("/app", "/app/"):
            self._send_bytes(mobile.HTML.encode("utf-8"), "text/html; charset=utf-8", cache="no-store")
            return
        rel = urllib.parse.unquote(path.lstrip("/"))
        if not rel or rel.endswith("/"):
            rel = "index.html"
        root = os.path.realpath(BUILD)
        p = os.path.realpath(os.path.join(BUILD, rel))
        try:
            inside = os.path.commonpath([root, p]) == root
        except ValueError:
            inside = False
        if not inside:
            self.send_error(403)
            return
        if not os.path.isfile(p):
            p = os.path.join(root, "index.html")
        if not os.path.isfile(p):
            self.send_error(404)
            return
        with open(p, "rb") as f:
            data = f.read()
        ctype = mimetypes.guess_type(p)[0] or "application/octet-stream"
        # hashed bundle files can be cached forever; index.html must always be
        # revalidated so a browser does not keep running yesterday's app after
        # a deploy (stale index + stale hashed JS was one way to miss updates)
        immutable = "_app/immutable/" in p.replace("\\", "/")
        cache = "public, max-age=31536000, immutable" if immutable else "no-cache"
        self._send_bytes(data, ctype, cache=cache)

def acquire_web_lock():
    """Single dashboard instance: a second launch exits with code 3."""
    for _ in range(2):
        try:
            fd = os.open(str(WEB_LOCK), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return True
        except FileExistsError:
            try:
                owner = int(WEB_LOCK.read_text(encoding="utf-8").strip() or "0")
            except Exception:
                owner = 0
            if owner and config.pid_alive(owner):
                return False
            try:
                os.remove(WEB_LOCK)
            except OSError:
                return False
        except OSError:
            return False
    return False


def release_web_lock():
    try:
        os.remove(str(WEB_LOCK))
    except OSError:
        pass


def main():
    config.open_log()
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8090)
    args = ap.parse_args()
    if not acquire_web_lock():
        print("another dashboard is already running")
        return 3
    try:
        try:
            store.migrate_json()
            store.seed_versions()
        except Exception:
            pass
        try:
            srv = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
        except OSError as e:
            print(f"cannot listen on port {args.port}: {e}")
            return 3
        print(f"dashboard on http://0.0.0.0:{args.port}", flush=True)
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        release_web_lock()
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)



