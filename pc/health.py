"""One-command health check before shutting the PC down or leaving home.

    python health.py            # human-readable checklist, exit 1 on failure
    python health.py --json     # machine-readable

Checks: watcher heartbeat, dashboard API, Syncthing connection and pending
files, transcription backlog, latest backup age and free disk space.
"""
import argparse
import glob
import json
import os
import re
import shutil
import sys
import time
import urllib.request

import config


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _age(path):
    try:
        return max(0.0, time.time() - os.path.getmtime(path))
    except OSError:
        return None


def _syncthing():
    out = {"ok": False, "connected": None, "needFiles": None, "state": None}
    try:
        cfg = open(config.SYNCTHING_CONFIG, encoding="utf-8").read()
        key = re.search(r"<apikey>([^<]+)</apikey>", cfg)
        if not key:
            out["error"] = "no apikey in syncthing config"
            return out
        base = config.SYNCTHING_API.rstrip("/")
        headers = {"X-API-Key": key.group(1)}

        def get(path):
            req = urllib.request.Request(base + path, headers=headers)
            with urllib.request.urlopen(req, timeout=4) as r:
                return json.load(r)

        conns = (get("/system/connections").get("connections") or {})
        conn = conns.get(config.PHONE_ID) if config.PHONE_ID else None
        if conn is None and conns:
            conn = next(iter(conns.values()))
        out["connected"] = bool(conn and conn.get("connected"))
        folders = get("/config/folders")
        fid = None
        for f in folders:
            if f.get("path") and os.path.normcase(os.path.abspath(f["path"])) == os.path.normcase(os.path.abspath(str(config.AUDIO))):
                fid = f["id"]
                break
        if fid is None and folders:
            fid = folders[0]["id"]
        if fid:
            st = get("/db/status?folder=" + fid)
            out["needFiles"] = int(st.get("needFiles") or 0)
            out["state"] = st.get("state")
        out["ok"] = bool(out["connected"]) and out["needFiles"] == 0
    except Exception as e:
        out["error"] = str(e)[:200]
    return out


def _api(port):
    out = {"ok": False, "status": None}
    token = config.ACCESS_TOKEN
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/state?feed=0",
        headers={"Authorization": "Bearer " + token} if token else {},
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            data = json.load(r)
            out["ok"] = r.status == 200
            out["status"] = r.status
            out["segments"] = data.get("segments")
            out["pending"] = (data.get("pipeline") or {}).get("pending")
            out["watcherAge"] = (data.get("phone") or {}).get("watcherAge")
    except Exception as e:
        out["error"] = str(e)[:200]
    return out


def collect(port=8090):
    checks = []

    def add(name, ok, detail):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    w = _age(config.ROOT / "watch.lock")
    add("watcher", w is not None and w <= 30, f"heartbeat {w:.1f}s ago" if w is not None else "no watch.lock")

    api = _api(port)
    add("dashboard", api["ok"], "API ok" if api["ok"] else api.get("error", "unreachable"))

    st = _syncthing()
    if st["ok"]:
        detail = f"connected, needFiles={st['needFiles']}, state={st['state']}"
    else:
        detail = st.get("error") or (
            f"connected={st['connected']}, needFiles={st['needFiles']}, state={st['state']}")
    add("syncthing", st["ok"], detail)

    try:
        names = [n for n in os.listdir(config.AUDIO) if re.match(r"^\d{8}-\d{6}\.opus$", n)]
        done = set(_read_json(config.STATE) or [])
        pending = len([n for n in names if n not in done])
    except OSError:
        pending = None
    add("transcription queue", pending is not None and pending <= 5,
        f"{pending} chunk(s) waiting" if pending is not None else "audio folder unreadable")

    backups = sorted(glob.glob(str(config.ROOT / "backups" / "diary-*.zip")))
    if backups:
        age = _age(backups[-1]) or 0
        ok = age <= 26 * 3600
        detail = f"{os.path.basename(backups[-1])}, {age / 3600:.1f}h ago"
    else:
        ok, detail = False, "no backup zip yet (watcher makes one a day)"
    add("backup", ok, detail)

    try:
        free = shutil.disk_usage(str(config.ROOT)).free / 1e9
        add("disk", free >= 5.0, f"{free:.1f} GB free")
    except OSError as e:
        add("disk", False, str(e))

    if getattr(config, "S3_ENDPOINT", "") and getattr(config, "S3_BUCKET", ""):
        st = _read_json(config.ROOT / "s3backup.state.json") or {}
        at = float(st.get("at") or 0)
        age = (time.time() - at) if at else None
        limit_h = max(3.0, float(getattr(config, "S3_SYNC_HOURS", 1)) * 3)
        ok = bool(st.get("ok")) and age is not None and age <= limit_h * 3600
        if not st:
            detail = "no sync yet"
        else:
            detail = "bucket %s, last sync %s, audio %s%s" % (
                st.get("bucket") or config.S3_BUCKET,
                ("%.0f min ago" % (age / 60)) if age is not None else "never",
                "on" if (st.get("audio") or {}).get("enabled") else "off",
                (", errors: " + "; ".join(st.get("errors") or [])) if st.get("errors") else "")
        add("s3 backup", ok, detail)

    return {"ok": all(c["ok"] for c in checks), "at": time.time(), "checks": checks}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8090)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    res = collect(args.port)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        for c in res["checks"]:
            print(f"{'OK  ' if c['ok'] else 'FAIL'} {c['name']}: {c['detail']}")
        print("all good" if res["ok"] else "attention needed")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
