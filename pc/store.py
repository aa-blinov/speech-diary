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
CREATE TABLE IF NOT EXISTS insight_versions (
    id    INTEGER PRIMARY KEY AUTOINCREMENT,
    date  TEXT NOT NULL,
    at    REAL NOT NULL,
    model TEXT,
    hash  TEXT,
    data  TEXT
);
CREATE INDEX IF NOT EXISTS versions_date ON insight_versions(date);
CREATE TABLE IF NOT EXISTS voice_marks (
    file TEXT NOT NULL,
    off  REAL NOT NULL,
    kind TEXT NOT NULL,
    idx  INTEGER,
    at   REAL,
    PRIMARY KEY (file, off)
);
CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT,
    at    REAL
);
CREATE TABLE IF NOT EXISTS voice_embeddings (
    file  TEXT NOT NULL,
    a     INTEGER NOT NULL,
    b     INTEGER NOT NULL,
    model TEXT,
    dim   INTEGER,
    vec   BLOB NOT NULL,
    at    REAL,
    PRIMARY KEY (file, a, b)
);
CREATE TABLE IF NOT EXISTS search_days (
    date     TEXT PRIMARY KEY,
    mtime_ns INTEGER,
    size     INTEGER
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
        _migrate_columns(c)
        c.commit()
        _ready = True
    return c


def _migrate_columns(c):
    """Add columns that older databases do not have yet."""
    additions = {
        "insights": [("covered", "INTEGER DEFAULT 0"), ("kind", "TEXT")],
        "insight_versions": [("covered", "INTEGER DEFAULT 0"), ("kind", "TEXT")],
    }
    for table, cols in additions.items():
        have = {row[1] for row in c.execute("PRAGMA table_info(%s)" % table)}
        for name, decl in cols:
            if name not in have:
                c.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, name, decl))


def get_insight(date):
    with conn() as c:
        row = c.execute("SELECT * FROM insights WHERE date=?", (date,)).fetchone()
    if not row:
        return None
    out = {"date": row["date"], "hash": row["hash"], "status": row["status"],
           "model": row["model"], "at": row["at"], "data": None, "errors": [],
           "covered": row["covered"] if "covered" in row.keys() else 0,
           "kind": row["kind"] if "kind" in row.keys() else None}
    try:
        out["data"] = json.loads(row["data"]) if row["data"] else None
    except Exception:
        out["data"] = None
    try:
        out["errors"] = json.loads(row["errors"]) if row["errors"] else []
    except Exception:
        out["errors"] = []
    return out


def put_insight(date, hash_, status, model, data, errors, at=None, covered=0, kind="full"):
    at = at or time.time()
    with conn() as c:
        c.execute(
            "INSERT INTO insights(date, hash, status, model, at, data, errors, covered, kind) "
            "VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(date) DO UPDATE SET "
            "hash=excluded.hash, status=excluded.status, model=excluded.model, "
            "at=excluded.at, data=excluded.data, errors=excluded.errors, "
            "covered=excluded.covered, kind=excluded.kind",
            (date, hash_, status, model, at,
             json.dumps(data, ensure_ascii=False) if data is not None else None,
             json.dumps(errors or [], ensure_ascii=False), covered, kind),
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


def get_all_tasks():
    """{(date, text): done} across every day."""
    with conn() as c:
        rows = c.execute("SELECT date, text, done FROM tasks").fetchall()
    return {(r["date"], r["text"]): bool(r["done"]) for r in rows}


def insights_ok():
    """Latest successful insight per day as (date, data), oldest first."""
    with conn() as c:
        rows = c.execute(
            "SELECT date, data FROM insights WHERE status='ok' AND data IS NOT NULL ORDER BY date"
        ).fetchall()
    out = []
    for r in rows:
        try:
            data = json.loads(r["data"])
        except Exception:
            continue
        if isinstance(data, dict):
            out.append((r["date"], data))
    return out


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
    # everything imported (or already in the DB): keep the folder as an archive
    # outside the active name so the import does not run again
    if folder.exists():
        target = config.ROOT / "insights.imported"
        if not target.exists():
            try:
                folder.rename(target)
            except OSError:
                pass
    return moved


def add_version(date, at, model, hash_, data, covered=0, kind="full"):
    """Append-only: every successful build keeps its own snapshot."""
    with conn() as c:
        c.execute(
            "INSERT INTO insight_versions(date, at, model, hash, data, covered, kind) "
            "VALUES(?,?,?,?,?,?,?)",
            (date, at, model, hash_, json.dumps(data, ensure_ascii=False) if data is not None else None,
             covered, kind),
        )


def list_versions(date, limit=50):
    with conn() as c:
        rows = c.execute(
            "SELECT id, date, at, model, data, covered, kind FROM insight_versions "
            "WHERE date=? ORDER BY id DESC LIMIT ?",
            (date, limit),
        ).fetchall()
    out = []
    for r in rows:
        try:
            data = json.loads(r["data"]) if r["data"] else None
        except Exception:
            data = None
        out.append({"id": r["id"], "date": r["date"], "at": r["at"],
                    "model": r["model"], "data": data,
                    "covered": r["covered"], "kind": r["kind"] or "full"})
    return out


def seed_versions():
    """Give the current result a version row once, so the switcher is never empty."""
    with conn() as c:
        # legacy rows had no kind; a stored result is always a full snapshot
        c.execute("UPDATE insights SET kind='full' WHERE kind IS NULL OR kind=''")
        c.execute("UPDATE insight_versions SET kind='full' WHERE kind IS NULL OR kind=''")
        current = c.execute(
            "SELECT date, at, model, hash, data, covered, kind FROM insights"
        ).fetchall()
        for r in current:
            has = c.execute("SELECT 1 FROM insight_versions WHERE date=? LIMIT 1",
                            (r["date"],)).fetchone()
            if has:
                continue
            c.execute(
                "INSERT INTO insight_versions(date, at, model, hash, data, covered, kind) "
                "VALUES(?,?,?,?,?,?,?)",
                (r["date"], r["at"] or 0, r["model"], r["hash"], r["data"],
                 r["covered"] or 0, r["kind"] or "full"),
            )


def get_setting(key, default=None):
    with conn() as c:
        row = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(key, value):
    with conn() as c:
        c.execute(
            "INSERT INTO settings(key, value, at) VALUES(?,?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, at=excluded.at",
            (key, value, time.time()),
        )


def delete_setting(key):
    with conn() as c:
        c.execute("DELETE FROM settings WHERE key=?", (key,))


def set_mark(file, off, kind, idx):
    with conn() as c:
        c.execute(
            "INSERT INTO voice_marks(file, off, kind, idx, at) VALUES(?,?,?,?,?) "
            "ON CONFLICT(file, off) DO UPDATE SET kind=excluded.kind, idx=excluded.idx, at=excluded.at",
            (file, off, kind, idx, time.time()),
        )


def get_marks(files=None):
    with conn() as c:
        if files:
            q = ",".join("?" for _ in files)
            rows = c.execute("SELECT file, off, kind FROM voice_marks WHERE file IN (%s)" % q,
                             list(files)).fetchall()
        else:
            rows = c.execute("SELECT file, off, kind FROM voice_marks").fetchall()
    return {(r["file"], round(float(r["off"]), 3)): r["kind"] for r in rows}


def get_mark(file, off):
    with conn() as c:
        r = c.execute("SELECT kind, idx FROM voice_marks WHERE file=? AND off=?",
                      (file, off)).fetchone()
    return dict(r) if r else None


def delete_mark(file, off):
    with conn() as c:
        c.execute("DELETE FROM voice_marks WHERE file=? AND off=?", (file, off))


def reindex_marks(kind, removed_idx):
    with conn() as c:
        c.execute("UPDATE voice_marks SET idx = idx - 1 WHERE kind=? AND idx > ?", (kind, removed_idx))


def clear_marks():
    with conn() as c:
        c.execute("DELETE FROM voice_marks")


def get_embeddings(keys):
    """Cached CAM++ vectors for (file, off_a_ms, off_b_ms) keys: {key: bytes}."""
    keys = list(dict.fromkeys(keys))
    if not keys:
        return {}
    out = {}
    with conn() as c:
        for i in range(0, len(keys), 300):
            part = keys[i:i + 300]
            values = ",".join("(?,?,?)" for _ in part)
            params = [x for k in part for x in k]
            rows = c.execute(
                "SELECT file, a, b, vec FROM voice_embeddings "
                "WHERE (file, a, b) IN (VALUES %s)" % values,
                params,
            ).fetchall()
            for r in rows:
                out[(r["file"], r["a"], r["b"])] = bytes(r["vec"])
    return out


def put_embeddings(items):
    """items: [((file, off_a_ms, off_b_ms), model, dim, bytes), ...]."""
    items = list(items)
    if not items:
        return 0
    now = time.time()
    with conn() as c:
        c.executemany(
            "INSERT INTO voice_embeddings(file, a, b, model, dim, vec, at) "
            "VALUES(?,?,?,?,?,?,?) ON CONFLICT(file, a, b) DO UPDATE SET "
            "model=excluded.model, dim=excluded.dim, vec=excluded.vec, at=excluded.at",
            [(k[0], k[1], k[2], model, dim, vec, now)
             for k, model, dim, vec in items],
        )
    return len(items)
