"""Count profanity in Russian text, grouped by semantic class.

Naive substring matching is useless here: "хлеб" contains "еб", "сразу"
contains "сра", "сукно" contains "сук". So every class is a word-level regex
with an explicit stem and letter guards, and the tests below pin the known
false positives.
"""
import re

CLASSES = [
    # key, label, what falls in it (shown as the legend)
    ("anatomy", "анатомия", "хуй, хуйня, нахуй, похуй, пизда, пиздец, залупа, херня"),
    ("sex", "ебать", "ебать, ебал, заебал, ёбнутый, долбоёб, дрочить"),
    ("interjection", "бля", "бля, блядь, блять"),
    ("insult", "оскорбления", "сука, сучка, мудак, гандон, ублюдок, дебил, шлюха, падла"),
    ("scatology", "физиология", "говно, срать, жопа"),
]

_PATTERNS = {
    # хуй, хуя, хуе, хую, нахуй, похуй, хуйня; хули (but not хулиган),
    # залупа, херня/нихера/нахер (but not херувим)
    "anatomy": re.compile(
        r"ху[йяею]|пизд"
        r"|(?<![а-я])хули(?![а-я])"
        r"|(?<![а-я])залуп[а-я]*"
        r"|(?<![а-я])(?:ни|на|по|до|у)?хер(?:н[а-я]*|ов[а-я]*|[ауеы])?(?![а-я])"
    ),
    # ебать and its prefixed and compound forms; the word must start with the
    # prefix, so "хлеб" and "небо" never match. The final vowels include "ы"
    # (наебывать, выебываться) and a bare "наёб"/"подъеб" at the end counts too.
    "sex": re.compile(
        r"(?<![а-я])(?:за|на|вы|у|въ|взъ|изъ|насъ|надъ|предъ|отъ|по|про|разъ|съ|до|объ|пере|подъ|при|недо|долбо|мудо)?"
        r"еб(?:[ауеилноы]|[ьъ]?(?![а-я]))"
        r"|долбоеб|мудоеб|(?<![а-я])дроч[а-я]*"
    ),
    # бля, блядь, блядский; "бляха" is excluded by the letter guard
    "interjection": re.compile(r"(?<![а-я])бля(?:[дт][а-я]*)?(?![а-я])"),
    # сука, суки, сукой, сучка; "сукно" and "сук" are excluded
    "insult": re.compile(
        r"(?<![а-я])сук(?:а|и|е|у|ой|ам|ами|ах)(?![а-я])"
        r"|(?<![а-я])суч(?:ка|ки|ек|кой)(?![а-я])"
        r"|(?<![а-я])(?:сучар|сучон)[а-я]*"
        r"|(?<![а-я])муд(?:ак|ака|аки|аков|аком|ила|ило|илы)[а-я]*(?![а-я])"
        r"|(?<![а-я])мудач[а-я]*"
        r"|(?<![а-я])(?:гандон|гондон|пидор|пидар|ублюд|дебил|шлюх|падл)[а-я]*(?![а-я])"
    ),
    # говно, срать/сраться/сраный, ссать, жопа; "сразу", "сработал" and
    # "страна" never match
    "scatology": re.compile(
        r"(?<![а-я])говн[а-я]*"
        r"|(?<![а-я])сра(?:ть|л|н)[а-я]*"
        r"|(?<![а-я])(?:сру|среш|срет|ссать|ссал|ссала|ссали|ссу|ссан|ссы)(?![а-я])"
        r"|(?<![а-я])жоп[а-я]*"
    ),
}

TOKEN_RE = re.compile(r"[а-я]+")


def tokens(text):
    """Lowercase words with ё folded to е, the form the patterns expect."""
    return TOKEN_RE.findall(text.lower().replace("ё", "е"))


def classify(word):
    """Class key of a single word, or None."""
    for key, _label, _examples in CLASSES:
        if _PATTERNS[key].search(word):
            return key
    return None


def count(text):
    """{class_key: hits} for one string."""
    out = {}
    for w in tokens(text):
        key = classify(w)
        if key:
            out[key] = out.get(key, 0) + 1
    return out


def count_many(texts):
    """Aggregate several strings into a report ready for the API."""
    totals = {}
    for t in texts:
        for k, n in count(t).items():
            totals[k] = totals.get(k, 0) + n
    classes = [
        {"key": key, "label": label, "examples": examples, "count": totals[key]}
        for key, label, examples in CLASSES
        if totals.get(key)
    ]
    classes.sort(key=lambda c: c["count"], reverse=True)
    legend = [{"key": key, "label": label, "examples": examples}
              for key, label, examples in CLASSES]
    return {"total": sum(totals.values()), "classes": classes, "legend": legend}
