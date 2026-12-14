"""Human-readable text export of the diary: daily insights + all phrases.

Plain UTF-8 text that opens anywhere: first a short summary per day (from the
latest successful insights), then the full transcript by day. Written to
`backups/diary-text-YYYY-MM-DD.txt` and `backups/diary-text-latest.txt`, and
uploaded to S3 by `s3backup.py`. This is the "text backup" that survives even
if SQLite or JSONL tooling is unavailable.

Usage:
    python export.py            # write the two files, print size
    python export.py --stdout   # print the text to stdout
"""
import argparse
import datetime as dt
import hashlib
import json
import re
import sys

import config

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ALNUM_RE = re.compile(r"[0-9A-Za-zА-Яа-яЁё]")

LIST_FIELDS = [
    ("topics", "Темы"),
    ("tasks", "Задачи"),
    ("promises", "Обещания"),
    ("decisions", "Решения"),
    ("ideas", "Идеи"),
    ("curious", "Необычное"),
    ("people", "Люди"),
    ("places", "Места"),
    ("money", "Деньги"),
    ("health", "Здоровье"),
    ("open", "Открытые вопросы"),
]


def dates():
    if not config.TRANS.exists():
        return []
    return sorted(p.stem for p in config.TRANS.glob("*.jsonl") if DATE_RE.match(p.stem))


def phrases(date):
    """[(HH:MM:SS, text)] of visible phrases for one day, sorted by time."""
    path = config.TRANS / (date + ".jsonl")
    out = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    for line in lines:
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        if r.get("hidden"):
            continue
        text = (r.get("text") or "").strip()
        if not text or not ALNUM_RE.search(text):
            continue
        ts = (r.get("start") or "")
        out.append((ts[11:19] if len(ts) >= 19 else ts, text))
    out.sort(key=lambda x: x[0])
    return out


def _insight(date):
    try:
        import store
        ins = store.get_insight(date) or {}
        if ins.get("status") == "ok" and isinstance(ins.get("data"), dict):
            return ins["data"], store.get_tasks(date)
        return None, {}
    except Exception:
        return None, {}


def _summary_block(date, data, done_tasks, count):
    lines = [f"--- {date} ({count} фраз) ---"]
    if not data:
        lines.append("Итоги дня ещё не собраны.")
        lines.append("")
        return lines
    summary = (data.get("summary") or "").strip()
    if summary:
        lines.append("Сводка: " + summary)
    mood = data.get("mood") if isinstance(data.get("mood"), dict) else {}
    if mood.get("label") or mood.get("energy") is not None:
        parts = []
        if mood.get("label"):
            parts.append(str(mood["label"]))
        if mood.get("energy") is not None:
            parts.append("энергия " + str(mood["energy"]))
        lines.append("Настроение: " + ", ".join(parts))
    quote = (data.get("quote") or "").strip()
    if quote:
        lines.append("Цитата дня: «" + quote + "»")
    for key, label in LIST_FIELDS:
        items = data.get(key) or []
        if not isinstance(items, list) or not items:
            continue
        lines.append(label + ":")
        for item in items:
            s = str(item).strip()
            if not s:
                continue
            if key == "tasks":
                mark = "x" if done_tasks.get(s, False) else " "
                lines.append(f"  [{mark}] {s}")
            else:
                lines.append("  - " + s)
    lines.append("")
    return lines


def generate_text():
    days = dates()
    day_items = [(d, phrases(d)) for d in days]
    total = sum(len(ps) for _d, ps in day_items)
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [
        "ДНЕВНИК РЕЧИ. ТЕКСТОВАЯ ВЫЖИМКА",
        "Сформировано: " + now,
        f"Дней: {len(days)}, фраз: {total}",
        "",
        "=" * 60,
        "КРАТКАЯ ВЫЖИМКА ПО ДНЯМ",
        "=" * 60,
        "",
    ]
    for date, ps in day_items:
        data, done_tasks = _insight(date)
        lines.extend(_summary_block(date, data, done_tasks, len(ps)))
    lines += [
        "=" * 60,
        "ПОЛНЫЙ ТЕКСТ ПО ДНЯМ",
        "=" * 60,
        "",
    ]
    for date, ps in day_items:
        lines.append(f"--- {date} ---")
        for t, text in ps:
            lines.append(f"{t}  {text}")
        lines.append("")
    return "\n".join(lines) + "\n"


def write_export(out_dir=None):
    """Write dated + latest text files atomically and return their metadata."""
    out_dir = out_dir or (config.ROOT / "backups")
    out_dir.mkdir(parents=True, exist_ok=True)
    text = generate_text()
    raw = text.encode("utf-8")
    stamp = dt.datetime.now().strftime("%Y-%m-%d")
    dated = out_dir / ("diary-text-" + stamp + ".txt")
    latest = out_dir / "diary-text-latest.txt"
    for path in (dated, latest):
        tmp = str(path) + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        config.replace_retry(tmp, str(path))
    return {
        "dated": str(dated),
        "latest": str(latest),
        "date": stamp,
        "bytes": len(raw),
        "md5": hashlib.md5(raw).hexdigest(),
        "days": len(dates()),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stdout", action="store_true")
    args = ap.parse_args()
    if args.stdout:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stdout.write(generate_text())
        return 0
    info = write_export()
    print(f"text export: {info['dated']} ({info['bytes']} bytes, {info['days']} days)")
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
