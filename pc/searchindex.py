"""SQLite FTS5 index for transcripts (Russian endings via the local stemmer).

FTS5's `unicode61` tokenizer has no Russian stemming, so each day's rows are
indexed as pre-stemmed tokens (`textsearch.stem`), and a query stem `S` is
sent as the prefix query `"S"*`: a phrase matches when every query stem is a
prefix of some indexed stem, the same rule as the linear scanner but served
from an inverted index.

The index lives in `diary.db` next to insights and voice vectors. Each
transcript file is re-read only when its `(mtime_ns, size)` changes, which
covers pipeline appends, text edits and hiding rows (`segments.py` rewrites
the file, so hidden rows drop out on the next sync).
"""
import json
import threading

import config
import store
import textsearch

_lock = threading.RLock()
_fts_ok = None

FTS_SCHEMA = (
    "CREATE VIRTUAL TABLE IF NOT EXISTS search_fts USING fts5("
    "stems, date UNINDEXED, start UNINDEXED, text UNINDEXED, "
    "tokenize='unicode61')"
)
DAYS_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS search_days ("
    "date TEXT PRIMARY KEY, mtime_ns INTEGER, size INTEGER)"
)


def stem_text(text):
    """Space-joined stems of all words in the text (index tokens)."""
    out = []
    for word in textsearch.WORD_RE.findall(textsearch.norm(text)):
        s = textsearch.stem(word)
        if len(s) >= 2 and s not in out:
            out.append(s)
    return " ".join(out)


def _ensure(c):
    c.execute(DAYS_SCHEMA)
    c.execute(FTS_SCHEMA)


def _read_day(path, date):
    rows = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                if r.get("hidden"):
                    continue
                text = (r.get("text") or "").strip()
                if not text:
                    continue
                stems = stem_text(text)
                if not stems:
                    continue
                rows.append((stems, date, r.get("start") or "", text))
    except OSError:
        return []
    return rows


def _sync(c):
    """Bring the FTS index in line with the day files. Returns days refreshed."""
    files = {}
    for p in config.TRANS.glob("*.jsonl"):
        try:
            st = p.stat()
        except OSError:
            continue
        files[p.stem] = (p, st.st_mtime_ns, st.st_size)
    known = {r["date"]: (r["mtime_ns"], r["size"])
             for r in c.execute("SELECT date, mtime_ns, size FROM search_days")}
    changed = 0
    for date, (path, mtime_ns, size) in files.items():
        if known.get(date) == (mtime_ns, size):
            continue
        rows = _read_day(path, date)
        c.execute("DELETE FROM search_fts WHERE date=?", (date,))
        if rows:
            c.executemany(
                "INSERT INTO search_fts(stems, date, start, text) VALUES(?,?,?,?)",
                rows,
            )
        c.execute(
            "INSERT INTO search_days(date, mtime_ns, size) VALUES(?,?,?) "
            "ON CONFLICT(date) DO UPDATE SET mtime_ns=excluded.mtime_ns, size=excluded.size",
            (date, mtime_ns, size),
        )
        changed += 1
    for date in [d for d in known if d not in files]:
        c.execute("DELETE FROM search_fts WHERE date=?", (date,))
        c.execute("DELETE FROM search_days WHERE date=?", (date,))
        changed += 1
    c.commit()
    return changed


def sync():
    """Explicit sync (also used by tests and warm-up). Returns 0 when unavailable."""
    global _fts_ok
    with _lock:
        try:
            c = store.conn()
            _ensure(c)
            n = _sync(c)
            _fts_ok = True
            return n
        except Exception:
            _fts_ok = False
            return 0


def _match_all(stems):
    # stems come from textsearch.WORD_RE: [a-zа-я0-9], no FTS syntax characters
    return " AND ".join('"%s"*' % s for s in stems)


def search(term, offset=0, limit=50, cutoff=None):
    """Rows matching every query stem, newest day/time first.

    Returns ([(date, start, text)], total) or None when FTS5 is unavailable.
    """
    global _fts_ok
    stems = textsearch.query_stems(term)
    if not stems:
        return [], 0
    match = _match_all(stems)
    with _lock:
        try:
            c = store.conn()
            _ensure(c)
            _sync(c)
            where = "search_fts MATCH ?"
            params = [match]
            if cutoff:
                where += " AND date >= ?"
                params.append(cutoff)
            total = c.execute(
                "SELECT COUNT(*) FROM search_fts WHERE " + where, params
            ).fetchone()[0]
            rows = c.execute(
                "SELECT date, start, text FROM search_fts WHERE " + where +
                " ORDER BY date DESC, start DESC LIMIT ? OFFSET ?",
                params + [int(limit), int(offset)],
            ).fetchall()
            _fts_ok = True
            return [(r["date"], r["start"], r["text"]) for r in rows], int(total)
        except Exception:
            _fts_ok = False
            return None


def search_any(stems, limit=1500):
    """Candidate rows containing any stem, best BM25 first (for archive Q&A).

    Returns [(date, start, text)] or None when FTS5 is unavailable.
    """
    stems = [s for s in stems if s]
    if not stems:
        return []
    match = " OR ".join('"%s"*' % s for s in stems)
    with _lock:
        try:
            c = store.conn()
            _ensure(c)
            _sync(c)
            rows = c.execute(
                "SELECT date, start, text FROM search_fts "
                "WHERE search_fts MATCH ? ORDER BY bm25(search_fts) LIMIT ?",
                (match, int(limit)),
            ).fetchall()
            return [(r["date"], r["start"], r["text"]) for r in rows]
        except Exception:
            return None
