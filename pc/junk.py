"""Short-garbage filter learned from the diary history.

Short ASR fragments ("Ок.", "Угу.", "Ту.", "Тут.", "Ну ладно") clutter the
feed, counts, search and exports. The filter is non-destructive: matching rows
get `hidden: true` and `junk: "short"`, so they stay in the raw JSONL, are
visible under the dashboard's "скрытые" toggle, and can be restored.

Rules (applied only to phrases of 1–2 words):
  * single words <= 3 letters, or words in the filler lexicon;
  * known two-word fillers ("ну да", "ну ладно", "ха ха", ...);
  * short phrases repeated at least `min_count` (3) times in the history.

`learn()` scans every transcript, stores the learned short-phrase list in the
`junk_filter` setting of diary.db (so pipeline workers use the same list for
new phrases), and `apply_history()` hides matching rows under pipeline.lock.
A row already carrying `junk` (including one restored by hand) is never
touched again unless `--restore` / re-learning is requested.

Usage:
    python junk.py --list          # show rules and learned phrases
    python junk.py --apply         # learn from history + hide matches
    python junk.py --apply --dry-run
    python junk.py --restore       # unhide rows marked by this filter
"""
import argparse
import json
import os
import re
import sys
import time

import config
import store

WORD_RE = re.compile(r"[a-zа-я0-9]+")
PIPELINE_LOCK = config.ROOT / "pipeline.lock"
SETTING_KEY = "junk_filter"
MIN_COUNT = 3
MAX_WORDS = 2
SHORT_WORD_CHARS = 3

# Explicit filler words and two-word filler phrases (Russian + common ASR
# artefacts). Learned history phrases are added on top of these.
FILLER_WORDS = {
    "ок", "окей", "оке", "угу", "угусь", "ага", "мм", "м", "э", "ээ", "а", "о",
    "ну", "хм", "хмм", "да", "нет", "давай", "ладно", "хорошо", "понял", "ясно",
}
FILLER_PHRASES = {
    "ну да", "ну ладно", "да да", "ну типа", "да нет", "ну вот", "вот так",
    "ну все", "ха ха", "да блять", "о бля", "м м", "да да да", "ага да", "это я",
}
_learned_cache = {"at": 0.0, "val": None}


def norm(text):
    return (text or "").lower().replace("ё", "е")


def words(text):
    return WORD_RE.findall(norm(text))


def key_of(text):
    return " ".join(words(text))


def learned_data():
    try:
        raw = store.get_setting(SETTING_KEY)
        data = json.loads(raw) if raw else {}
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def learned_set():
    """Learned short-phrase keys from diary.db (cached for 30 seconds)."""
    now = time.time()
    if _learned_cache["val"] is not None and now - _learned_cache["at"] < 30:
        return _learned_cache["val"]
    data = learned_data()
    val = set(str(x) for x in (data.get("learned") or []) if isinstance(x, str))
    _learned_cache["at"] = now
    _learned_cache["val"] = val
    return val


def learn(min_count=MIN_COUNT, save=True):
    """Scan all transcripts and learn frequent 1–2 word phrases."""
    counts = {}
    rows_total = 0
    short_total = 0
    if config.TRANS.exists():
        for path in sorted(config.TRANS.glob("*.jsonl")):
            try:
                f = open(path, encoding="utf-8")
            except OSError:
                continue
            with f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        r = json.loads(line)
                    except Exception:
                        continue
                    rows_total += 1
                    ws = words(r.get("text") or "")
                    if not ws or len(ws) > MAX_WORDS:
                        continue
                    short_total += 1
                    k = " ".join(ws)
                    counts[k] = counts.get(k, 0) + 1
    learned = sorted(k for k, n in counts.items() if n >= max(1, int(min_count)))
    data = {
        "learned": learned,
        "min_count": int(min_count),
        "rows": rows_total,
        "short_rows": short_total,
        "at": time.time(),
    }
    if save:
        store.set_setting(SETTING_KEY, json.dumps(data, ensure_ascii=False))
        _learned_cache["at"] = 0.0
        _learned_cache["val"] = None
    return data


def is_junk(text, learned=None):
    """True when a 1–2 word phrase is filler/short garbage according to the rules."""
    ws = words(text)
    if not ws or len(ws) > MAX_WORDS:
        return False
    k = " ".join(ws)
    if learned is None:
        learned = learned_set()
    if len(ws) == 1:
        w = ws[0]
        if w in FILLER_WORDS or len(w) <= SHORT_WORD_CHARS:
            return True
    elif k in FILLER_PHRASES:
        return True
    return k in learned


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
                owner = int((PIPELINE_LOCK.read_text(encoding="utf-8").strip() or "0"))
            except Exception:
                owner = 0
            try:
                age = time.time() - PIPELINE_LOCK.stat().st_mtime
            except OSError:
                continue
            if not ((owner and config.pid_alive(owner)) or (not owner and age < 7200)):
                try:
                    os.remove(PIPELINE_LOCK)
                    continue
                except OSError:
                    pass
            if time.time() >= deadline:
                raise TimeoutError("pipeline lock is busy, try again in a minute")
            time.sleep(0.25)
        except OSError as e:
            raise TimeoutError(str(e))


def _release():
    try:
        os.remove(PIPELINE_LOCK)
    except OSError:
        pass


def apply_history(dry_run=False, restore=False, min_count=MIN_COUNT):
    """Hide learned short garbage in every day file, or restore it."""
    if restore:
        data = learned_data()
        rules = set(str(x) for x in (data.get("learned") or []))
    else:
        data = learn(min_count=min_count, save=not dry_run)
        rules = set(data.get("learned") or [])
    marked = restored = 0
    files_changed = 0
    files = sorted(config.TRANS.glob("*.jsonl")) if config.TRANS.exists() else []
    _acquire()
    try:
        for path in files:
            with open(path, encoding="utf-8") as f:
                rows = [json.loads(line) for line in f if line.strip()]
            changed = 0
            for r in rows:
                if restore:
                    if r.get("junk") and r.get("hidden"):
                        r.pop("hidden", None)
                        r.pop("junk", None)
                        restored += 1
                        changed += 1
                    continue
                # never touch user-hidden rows or rows already classified
                if r.get("hidden") or "junk" in r:
                    continue
                if is_junk(r.get("text") or "", rules):
                    r["hidden"] = True
                    r["junk"] = "short"
                    marked += 1
                    changed += 1
            if changed and not dry_run:
                tmp = str(path) + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    for r in rows:
                        f.write(json.dumps(r, ensure_ascii=False) + "\n")
                config.replace_retry(tmp, str(path))
                files_changed += 1
            elif changed:
                files_changed += 1
    finally:
        _release()
    return {"marked": marked, "restored": restored, "files": files_changed,
            "learned": len(rules), "dry_run": bool(dry_run)}


def _counts_for_report():
    """Visible and hidden-by-junk counts without touching files."""
    vis = hid = junk_hidden = 0
    if config.TRANS.exists():
        for path in sorted(config.TRANS.glob("*.jsonl")):
            with open(path, encoding="utf-8") as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        r = json.loads(line)
                    except Exception:
                        continue
                    if r.get("junk") and r.get("hidden"):
                        junk_hidden += 1
                    elif r.get("hidden"):
                        hid += 1
                    else:
                        vis += 1
    return vis, hid, junk_hidden


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="learn from history and hide matching short rows")
    ap.add_argument("--restore", action="store_true", help="unhide rows marked by this filter")
    ap.add_argument("--list", action="store_true", help="show learned phrases and counts")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--min-count", type=int, default=MIN_COUNT)
    args = ap.parse_args()
    if args.list:
        data = learned_data()
        learned = list(data.get("learned") or [])
        vis, hid, jh = _counts_for_report()
        print("rows: visible %d, hidden by user %d, hidden as junk %d" % (vis, hid, jh))
        print("learned short phrases (%d, min_count=%s): %s" % (
            len(learned), data.get("min_count", MIN_COUNT), ", ".join(learned)))
        return 0
    if args.restore:
        res = apply_history(restore=True, dry_run=args.dry_run)
        print("restored %d rows in %d files%s" % (
            res["restored"], res["files"], " (dry run)" if res["dry_run"] else ""))
        return 0
    if args.apply:
        res = apply_history(dry_run=args.dry_run, min_count=args.min_count)
        vis, hid, jh = _counts_for_report()
        print("marked %d rows as short junk in %d files (learned %d phrases, min_count=%d)%s" % (
            res["marked"], res["files"], res["learned"], args.min_count,
            " (dry run)" if res["dry_run"] else ""))
        print("rows now: visible %d, hidden by user %d, hidden as junk %d" % (vis, hid, jh))
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
