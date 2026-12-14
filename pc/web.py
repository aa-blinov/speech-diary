"""
Web dashboard: recording state, transcripts, voice profile.
Usage: python web.py --port 8090
"""
import argparse
import mimetypes
import datetime as dt
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

import speaker
import config
import profanity
import store

AUDIO = str(config.AUDIO)
TRANS = str(config.TRANS)
STATE = str(config.STATE)
PIPELINE_LOG = str(config.PIPELINE_LOG)
ST_CONFIG = str(config.SYNCTHING_CONFIG)
ST_API = config.SYNCTHING_API
PHONE_ID = config.PHONE_ID
CACHE = str(config.CACHE)
FFMPEG = config.FFMPEG
BUILD = str(config.UI_BUILD)
PHONE_OFFSET = str(config.PHONE_OFFSET)
ADB = config.ADB
SERIAL = config.SERIAL

_status_cache = {"at": 0.0, "val": None, "fail_until": 0.0}
STATUS_TTL = 5
STATUS_BACKOFF = 60


def phone_status():
    """Phone status over adb; the synced file is the fallback."""
    cached = _status_cache["val"]
    now = time.time()
    if cached is not None and now - _status_cache["at"] < STATUS_TTL:
        age = cached["age"]
        return {**cached, "age": (age + now - _status_cache["at"]) if age is not None else None}
    if cached is not None and now < _status_cache["fail_until"]:
        age = cached["age"]
        return {**cached, "age": (age + now - _status_cache["at"]) if age is not None else None}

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

NAME_RE = re.compile(r"^(\d{8})-(\d{6})\.opus$")
DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")


def st_connected():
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
        return bool(c and c.get("connected"))
    except Exception:
        return None


def audio_files():
    try:
        names = [n for n in os.listdir(AUDIO) if NAME_RE.match(n)]
    except OSError:
        return []
    out = []
    for n in names:
        try:
            st = os.stat(os.path.join(AUDIO, n))
        except OSError:
            continue
        out.append({"name": n, "size": st.st_size, "mtime": st.st_mtime})
    out.sort(key=lambda x: x["name"])
    return out


def done_files():
    try:
        with open(STATE, encoding="utf-8") as f:
            return set(json.load(f))
    except Exception:
        return set()


def load_segments(date):
    p = os.path.join(TRANS, date + ".jsonl")
    if not os.path.exists(p):
        return []
    segs = []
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
            segs.append({"t0": t0, "t1": t1, "text": (o.get("text") or "").strip(),
                         "file": o.get("file", ""), "sim": o.get("sim")})
    segs.sort(key=lambda s: s["t0"])
    return segs


def dates_available():
    ds = [os.path.basename(p)[:-6] for p in glob.glob(os.path.join(TRANS, "*.jsonl"))]
    return sorted(d for d in ds if DATE_RE.match(d))


def search_transcripts(term, offset=0, limit=50, max_scan=3000, shift=0):
    """Substring search across every day, newest first. Returns (hits, total).

    `shift` (minutes) moves the reported time of day the same way /api/day does,
    so a hit's time matches the row it points at; the date stays the file's date.
    """
    q = (term or "").strip().lower()
    if len(q) < 2:
        return [], 0
    hits = []
    total = 0
    for path in sorted(glob.glob(os.path.join(TRANS, "*.jsonl")), reverse=True):
        date = os.path.basename(path)[:-6]
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    if not line.strip() or q not in line.lower():
                        continue
                    row = json.loads(line)
                    text = row.get("text") or ""
                    if q not in text.lower():
                        continue
                    if offset <= total < offset + limit:
                        t = row["start"][11:19]
                        if shift:
                            t = (dt.datetime.fromisoformat(row["start"])
                                 + dt.timedelta(minutes=shift)).strftime("%H:%M:%S")
                        hits.append({"date": date, "t": t, "text": text})
                    total += 1
                    if total >= max_scan:
                        return hits, total
        except Exception:
            continue
    return hits, total


def tail(path, n=8):
    try:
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
    return out


def wav_for(name):
    os.makedirs(CACHE, exist_ok=True)
    out = os.path.join(CACHE, name + ".wav")
    if os.path.exists(out):
        return out
    src = os.path.join(AUDIO, name)
    r = subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", src,
                        "-ar", "16000", "-ac", "1", out], capture_output=True)
    return out if r.returncode == 0 and os.path.exists(out) else None


def slice_audio(wav, t0, t1):
    with wave.open(wav, "rb") as w:
        sr = w.getframerate()
        w.setpos(max(0, int(t0 * sr)))
        raw = w.readframes(max(0, int((t1 - t0) * sr)))
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def phone_offset():
    try:
        return int(open(PHONE_OFFSET, encoding="ascii").read().strip())
    except Exception:
        return 360


def rating_state():
    """Progress of the background similarity recompute."""
    try:
        with open(config.ROOT / "rerate.state.json", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def start_rerate():
    """Recalculate `sim` for stored transcripts in a separate process."""
    running = rating_state()
    if running and running.get("running") and time.time() - float(running.get("at", 0)) < 3600:
        return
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


def feed_row(s):
    # offsets come from the unshifted timestamps: with a client in another
    # timezone the "this is me" button would cut the wrong fragment
    m = NAME_RE.match(s["file"])
    off_a = off_b = None
    if m:
        fs = dt.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
        off_a = (s.get("raw0", s["t0"]) - fs).total_seconds()
        off_b = (s.get("raw1", s["t1"]) - fs).total_seconds()
    return {"t": s["t0"].strftime("%H:%M:%S"), "text": s["text"],
            "sim": s["sim"], "file": s["file"],
            "t0": s["t0"].isoformat(), "t1": s["t1"].isoformat(),
            "a": off_a, "b": off_b}


def day_feed(date, tz=None, offset=0, limit=200, around=None):
    """Newest-first page of a day, so history is not capped at the live feed.

    `around` ("HH:MM:SS", in the client's time) picks the page that holds the
    row nearest to that time; the page starts half a page above it and the
    response `offset` says where it starts.
    """
    shift = (tz - phone_offset()) if tz is not None else 0
    segs = load_segments(date)
    if shift:
        segs = [{"t0": s["t0"] + dt.timedelta(minutes=shift),
                 "t1": s["t1"] + dt.timedelta(minutes=shift),
                 "raw0": s["t0"], "raw1": s["t1"],
                 "text": s["text"], "file": s["file"], "sim": s["sim"]} for s in segs]
    rev = segs[::-1]
    if around:
        m = re.match(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$", around)
        if m and rev:
            want = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3) or 0)
            idx = min(range(len(rev)), key=lambda i: abs(
                rev[i]["t0"].hour * 3600 + rev[i]["t0"].minute * 60 + rev[i]["t0"].second - want))
            offset = max(0, idx - limit // 2)
    page = rev[offset:offset + limit]
    return {"date": date, "total": len(segs), "offset": offset, "limit": limit,
            "feed": [feed_row(s) for s in page]}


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
    feed = [feed_row(s) for s in segs[-80:][::-1]] if with_feed else []
    return {
        "date": date,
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
                  "chunkLen": config.CHUNK_SECONDS},
        "pipeline": {"done": len(done), "pending": len(pending),
                     "lastRun": (now - os.path.getmtime(PIPELINE_LOG)) if os.path.exists(PIPELINE_LOG) else None,
                     "tail": tail(PIPELINE_LOG, 6)},
        "diskFreeGB": free_gb,
        "rating": rating_state(),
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
a{color:var(--sage);font-size:12px;text-decoration:none;border-bottom:1px solid #a9bb9555}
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


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path == "/api/tasks":
            try:
                n = int(self.headers.get("Content-Length", 0))
                req = json.loads(self.rfile.read(n) or b"{}")
                store.set_task(req["date"], req["text"], bool(req.get("done")))
                self._json({"ok": True})
            except Exception as e:
                self._json({"ok": False, "error": str(e)}, 400)
            return
        if self.path == "/api/insights":
            try:
                n = int(self.headers.get("Content-Length", 0))
                req = json.loads(self.rfile.read(n) or b"{}")
            except Exception:
                req = {}
            date = req.get("date") or (dates_available() or [dt.date.today().isoformat()])[-1]
            force = bool(req.get("force"))
            full = bool(req.get("full"))
            current = store.get_insight(date) or {}
            if (not force and current.get("status") == "running"
                    and time.time() - float(current.get("at") or 0) < 1800):
                self._json({"status": "running"})
                return
            script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "insights.py")
            args = [sys.executable, script, date]
            if force:
                args.append("--force")
            if full:
                args.append("--full")
            try:
                subprocess.Popen(args, cwd=os.path.dirname(script),
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self._json({"status": "running"})
            except Exception as e:
                self._json({"status": "error", "error": str(e)}, 500)
            return
        if self.path != "/api/enroll":
            self.send_error(404)
            return
        try:
            n = int(self.headers.get("Content-Length", 0))
            req = json.loads(self.rfile.read(n) or b"{}")
            if req.get("action") == "reset":
                speaker.reset()
                start_rerate()
                self._json({"ok": True})
                return
            name = os.path.basename(req["file"])
            wav = wav_for(name)
            if not wav:
                self._json({"ok": False, "error": "decode"}, 400)
                return
            start = dt.datetime.fromisoformat(req["start"])
            end = dt.datetime.fromisoformat(req["end"])
            fname = NAME_RE.match(name)
            file_start = dt.datetime.strptime(fname.group(1) + fname.group(2), "%Y%m%d%H%M%S")
            if req.get("a") is not None and req.get("b") is not None:
                a = float(req["a"])
                b = float(req["b"])
            else:
                a = (start - file_start).total_seconds()
                b = (end - file_start).total_seconds()
            samples = slice_audio(wav, max(0, a), max(0, b))
            v = speaker.embed(samples)
            if v is None:
                self._json({"ok": False, "error": "short"}, 400)
                return
            if req.get("negative"):
                speaker.add_negative(v)
            else:
                speaker.add_to_profile(v)
            start_rerate()
            self._json({"ok": True, "threshold": speaker.suggest_threshold()})
        except Exception as e:
            self._json({"ok": False, "error": str(e)}, 500)

    def do_GET(self):
        if self.path.startswith("/api/state"):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            date = q.get("date", [""])[0]
            try:
                tz = int(q.get("tz", [""])[0])
            except ValueError:
                tz = None
            if not date:
                ds = dates_available()
                date = ds[-1] if ds else dt.date.today().isoformat()
            self._json(build_state(date, tz, q.get("feed", ["1"])[0] != "0"))
            return
        if self.path.startswith("/api/insights"):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            date = q.get("date", [""])[0] or (dates_available() or [dt.date.today().isoformat()])[-1]
            data = store.get_insight(date) or {"status": "none", "date": date}
            self._json(data)
            return
        if self.path == "/api/day" or self.path.startswith("/api/day?"):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            date = q.get("date", [""])[0] or (dates_available() or [dt.date.today().isoformat()])[-1]
            try:
                tz = int(q.get("tz", [""])[0])
            except ValueError:
                tz = None
            try:
                offset = max(0, int(q.get("offset", ["0"])[0]))
            except ValueError:
                offset = 0
            try:
                limit = min(500, max(1, int(q.get("limit", ["200"])[0])))
            except ValueError:
                limit = 200
            around = q.get("around", [""])[0] or None
            self._json(day_feed(date, tz, offset, limit, around))
            return
        if self.path.startswith("/api/days"):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            month = q.get("month", [""])[0]
            if not re.match(r"^\d{4}-\d{2}$", month):
                self._json({"days": {}})
                return
            self._json({"month": month, "days": month_minutes(month)})
            return
        if self.path.startswith("/api/search"):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            term = q.get("q", [""])[0]
            try:
                offset = max(0, int(q.get("offset", ["0"])[0]))
            except ValueError:
                offset = 0
            try:
                limit = min(100, max(1, int(q.get("limit", ["50"])[0])))
            except ValueError:
                limit = 50
            try:
                tz = int(q.get("tz", [""])[0])
                shift = tz - phone_offset()
            except ValueError:
                shift = 0
            hits, total = search_transcripts(term, offset, limit, shift=shift)
            self._json({"hits": hits, "total": total, "offset": offset})
            return
        if self.path.startswith("/api/versions"):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            date = q.get("date", [""])[0] or (dates_available() or [dt.date.today().isoformat()])[-1]
            self._json({"date": date, "versions": store.list_versions(date)})
            return
        if self.path.startswith("/api/builds"):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            date = q.get("date", [""])[0] or None
            self._json({"builds": store.list_builds(date, 20)})
            return
        if self.path.startswith("/api/tasks"):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            date = q.get("date", [""])[0]
            self._json({"tasks": store.get_tasks(date) if date else {}})
            return
        if self.path.startswith("/audio/"):
            name = os.path.basename(self.path[len("/audio/"):])
            p = os.path.join(AUDIO, name)
            if NAME_RE.match(name) and os.path.exists(p):
                data = open(p, "rb").read()
                self.send_response(200)
                self.send_header("Content-Type", "audio/ogg")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            else:
                self.send_error(404)
            return
        if self.path == "/app" or self.path.startswith("/app?"):
            body = render_phone().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        rel = urllib.parse.unquote(self.path.lstrip("/").split("?")[0])
        if not rel or rel.endswith("/"):
            rel = "index.html"
        p = os.path.normpath(os.path.join(BUILD, rel))
        if not p.startswith(BUILD):
            self.send_error(403)
            return
        if not os.path.isfile(p):
            p = os.path.join(BUILD, "index.html")
        if not os.path.isfile(p):
            self.send_error(404)
            return
        data = open(p, "rb").read()
        ctype = mimetypes.guess_type(p)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8090)
    args = ap.parse_args()
    try:
        store.migrate_json()
        store.seed_versions()
    except Exception:
        pass
    srv = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    print(f"dashboard on http://0.0.0.0:{args.port}")
    srv.serve_forever()


if __name__ == "__main__":
    main()



