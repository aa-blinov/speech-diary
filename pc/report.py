"""Daily summary from transcripts: how long, when, and about what (word frequency)."""
import argparse
import collections
import datetime as dt
import json
import os

import config

OUT = str(config.TRANS)

STOP = set("""и в во не что он на я с со как а то все она так его но да ты к у же вы за бы по только ее мне
было вот от меня еще нет о из ему теперь когда даже ну вдруг ли если уже или ни быть был него до вас нибудь
опять уж вам ведь там потом себя ничего ей может они тут где есть надо ней для мы тебя их чем была сам чтоб
без будто чего раз тоже себе под будет ж тогда кто этот того потому этого какой совсем ним здесь этом один
почти мой тем чтобы нее сейчас были куда зачем всех никогда можно при наконец два об другой хоть после над
больше тот через эти нас про всего них какая много разве три эту моя впрочем хорошо свою этой перед иногда
лучше чуть том нельзя такой им более всегда конечно всю между это как-то тоже просто очень всё ещё
""".split())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("date", nargs="?", default=dt.date.today().isoformat())
    args = ap.parse_args()

    path = os.path.join(OUT, args.date + ".jsonl")
    if not os.path.exists(path):
        print("no data for", args.date)
        return

    rows = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    if not rows:
        print("empty")
        return

    segs = []
    for r in rows:
        t0 = dt.datetime.fromisoformat(r["start"])
        t1 = dt.datetime.fromisoformat(r["end"])
        segs.append((t0, t1, r["text"].strip(), r["file"]))

    total = sum((t1 - t0).total_seconds() for t0, t1, _, _ in segs)
    first, last = min(s[0] for s in segs), max(s[1] for s in segs)

    per_hour = collections.Counter()
    for t0, t1, _, _ in segs:
        per_hour[t0.hour] += (t1 - t0).total_seconds()

    words = collections.Counter()
    for _, _, text, _ in segs:
        for w in text.lower().replace("ё", "е").split():
            w = "".join(ch for ch in w if ch.isalpha() or ch == "-")
            if len(w) > 2 and w not in STOP:
                words[w] += 1

    gaps = []
    for a, b in zip(segs, segs[1:]):
        d = (b[0] - a[1]).total_seconds()
        if d > 600:
            gaps.append((a[1], b[0], d))

    print(f"# {args.date}")
    print(f"Speech: {total/3600:.2f} h, {len(segs)} segments, window {first:%H:%M}-{last:%H:%M}")
    print("\nPer hour (minutes of speech):")
    for h in range(24):
        if per_hour.get(h):
            bar = "#" * int(per_hour[h] / 60)
            print(f"  {h:02d}:00  {per_hour[h]/60:5.1f}  {bar}")
    print("\nFrequent words:")
    for w, c in words.most_common(25):
        print(f"  {c:4d}  {w}")
    if gaps:
        print("\nPauses over 10 minutes:")
        for a, b, d in gaps[:20]:
            print(f"  {a:%H:%M}-{b:%H:%M}  {d/60:.0f} min")


if __name__ == "__main__":
    main()
