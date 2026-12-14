"""Durable storage for insights, build history and task checkboxes.

JSON files next to the data were easy to lose: a half-written file, a copy
without the folder, two processes racing. Everything that must survive lives
in one SQLite database now, in WAL mode, so a crash costs at most the last
transaction.

Tables:
    insights  one row per day: the current build result
    builds    append-only log of every build attempt
    tasks     checkboxes for the tasks extracted from a day
"""
import json
import sqlite3
import time

import config

DB = config.ROOT / "diary.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS insights (
    date   TEXT PRIMARY KEY,
    hash   TEXT,
    status TEXT,
    model  TEXT,
    at     REAL,
    data   TEXT,
    errors TEXT
);
CREATE TABLE IF NOT EXISTS builds (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    date     TEXT NOT NULL,
    started  REAL NOT NULL,
    finished REAL,
    status   TEXT,
    model    TEXT,
    chunks   INTEGER,
    error    TEXT
);
CREATE INDEX IF NOT EXISTS builds_date ON builds(date);
CREATE TABLE IF NOT EXISTS tasks (
    date TEXT NOT NULL,
    text TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0,
    at   REAL,
    PRIMARY KEY (date, text)
);
"""

_ready = False


def conn():
    global _ready
    DB.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB, timeout=15)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA synchronous=NORMAL")
    if not _ready:
        c.executescript(SCHEMA)
        c.commit()
        _ready = True
    return c


def get_insight(date):
    with conn() as c:
        row = c.execute("SELECT * FROM insights WHERE date=?", (date,)).fetchone()
    if not row:
        return None
    out = {"date": row["date"], "hash": row["hash"], "status": row["status"],
           "model": row["model"], "at": row["at"], "data": None, "errors": []}
    try:
        out["data"] = json.loads(row["data"]) if row["data"] else None
    except Exception:
        out["data"] = None
    try:
        out["errors"] = json.loads(row["errors"]) if row["errors"] else []
    except Exception:
        out["errors"] = []
    return out


def put_insight(date, hash_, status, model, data, errors, at=None):
    at = at or time.time()
    with conn() as c:
        c.execute(
            "INSERT INTO insights(date, hash, status, model, at, data, errors) "
            "VALUES(?,?,?,?,?,?,?) ON CONFLICT(date) DO UPDATE SET "
            "hash=excluded.hash, status=excluded.status, model=excluded.model, "
            "at=excluded.at, data=excluded.data, errors=excluded.errors",
            (date, hash_, status, model, at,
             json.dumps(data, ensure_ascii=False) if data is not None else None,
             json.dumps(errors or [], ensure_ascii=False)),
        )


def start_build(date, chunks):
    with conn() as c:
        cur = c.execute("INSERT INTO builds(date, started, chunks, status) VALUES(?,?,?,?)",
                        (date, time.time(), chunks, "running"))
        return cur.lastrowid


def finish_build(build_id, status, model=None, error=None):
    with conn() as c:
        c.execute("UPDATE builds SET finished=?, status=?, model=?, error=? WHERE id=?",
                  (time.time(), status, model, error, build_id))


def list_builds(date=None, limit=20):
    with conn() as c:
        if date:
            rows = c.execute("SELECT * FROM builds WHERE date=? ORDER BY id DESC LIMIT ?",
                             (date, limit)).fetchall()
        else:
            rows = c.execute("SELECT * FROM builds ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_tasks(date):
    with conn() as c:
        rows = c.execute("SELECT text, done FROM tasks WHERE date=?", (date,)).fetchall()
    return {r["text"]: bool(r["done"]) for r in rows}


def set_task(date, text, done):
    with conn() as c:
        c.execute(
            "INSERT INTO tasks(date, text, done, at) VALUES(?,?,?,?) "
            "ON CONFLICT(date, text) DO UPDATE SET done=excluded.done, at=excluded.at",
            (date, text, 1 if done else 0, time.time()),
        )


def migrate_json():
    """Import legacy insights/*.json once, so nothing is left behind."""
    folder = config.ROOT / "insights"
    if not folder.exists():
        return 0
    moved = 0
    for path in sorted(folder.glob("*.json")):
        if path.name == "queue.json":
            continue
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        date = rec.get("date") or path.stem
        if get_insight(date):
            continue
        put_insight(date, rec.get("hash"), rec.get("status", "error"),
                    rec.get("model"), rec.get("data"), rec.get("errors"),
                    at=rec.get("at"))
        with conn() as c:
            c.execute(
                "INSERT INTO builds(date, started, finished, status, model, error) "
                "VALUES(?,?,?,?,?,?)",
                (date, rec.get("at") or time.time(), rec.get("at") or time.time(),
                 rec.get("status", "error"), rec.get("model"), None),
            )
        moved += 1
    return moved
