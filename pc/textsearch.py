"""Lightweight Russian-aware matching for search and archive questions.

No external dictionaries: a small ending stripper turns a word into a stem, and
a query word matches a text word when either the word itself or its stem starts
with the query stem. That makes "Караганда" find "Караганду", "Караганде" and
"Караганды" without matching unrelated substrings.
"""
import re

WORD_RE = re.compile(r"[a-zа-я0-9]+")

# longest endings first so "ами" is tried before "и"
_ENDINGS = tuple(sorted({
    "иями", "ями", "ами", "ого", "его", "ому", "ему", "ыми", "ими",
    "ать", "ять", "ить", "еть", "уть", "ыть", "ешь", "ишь", "ете", "ите",
    "ала", "яла", "али", "яли", "ало", "яло", "ах", "ях", "ам", "ям",
    "ов", "ев", "ей", "ой", "ом", "ем", "им", "ым", "ий", "ый", "ая",
    "яя", "ое", "ее", "ые", "ие", "ую", "юю", "ия", "ие", "ию", "ии",
    "ья", "ье", "ьи", "ью",
    "у", "ю", "а", "я", "ы", "и", "е", "о", "ь",
}, key=len, reverse=True))


def norm(text):
    return (text or "").lower().replace("ё", "е")


def stem(word):
    w = norm(word)
    if len(w) > 5 and w.endswith(("ся", "сь")):
        w = w[:-2]
    for ending in _ENDINGS:
        if w.endswith(ending) and len(w) - len(ending) >= 3:
            return w[: -len(ending)]
    return w


def query_stems(term):
    """Distinct stems of the query words, in order."""
    out = []
    for word in WORD_RE.findall(norm(term)):
        s = stem(word)
        if len(s) >= 2 and s not in out:
            out.append(s)
    return out


def _pairs(text):
    return [(w, stem(w)) for w in WORD_RE.findall(norm(text))]


def _has(pairs, need):
    return any(w.startswith(need) or ws.startswith(need) for w, ws in pairs)


def text_matches(text, stems):
    """True when every required stem starts some word (or its stem) of the text."""
    if not stems:
        return False
    pairs = _pairs(text)
    return bool(pairs) and all(_has(pairs, need) for need in stems)


def match_score(text, stems):
    """How many of the required stems occur in the text (for ranking answers)."""
    if not stems:
        return 0
    pairs = _pairs(text)
    if not pairs:
        return 0
    return sum(1 for need in stems if _has(pairs, need))
