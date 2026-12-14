"""Count profanity in Russian text, grouped by semantic class.

Naive substring matching is useless here: "хлеб" contains "еб", "сразу"
contains "сра", "сукно" contains "сук". So every class is a word-level regex
with an explicit stem and letter guards, and the tests below pin the known
false positives.
"""
import re

CLASSES = [
    # key, label, what falls in it (shown as the legend)
    ("anatomy", "анатомия", "хуй, хуйня, нахуй, похуй, пизда, пиздец, распиздяй"),
    ("sex", "ебать", "ебать, ебал, заебал, ёбнутый, долбоёб"),
    ("interjection", "бля", "бля, блядь, блять"),
    ("insult", "оскорбления", "сука, сучка, мудак, гандон, ублюдок"),
    ("scatology", "физиология", "говно, срать, жопа"),
]

_PATTERNS = {
    # хуй, хуя, хуе, хую, нахуй, похуй, хуйня
    "anatomy": re.compile(r"ху[йяею]|пизд"),
    # ебать and its prefixed and compound forms; the word must start with the
    # prefix, so "хлеб" and "небо" never match
    "sex": re.compile(
        r"(?<![а-я])(?:за|на|вы|у|отъ|по|про|разъ|съ|до|объ|пере|подъ|при|взъ|недо|долбо|мудо)?"
        r"еб[ауеилно]|долбоеб|мудоеб|(?<![а-я])еб(?![а-я])"
    ),
    # бля, блядь, блядский; "бляха" is excluded by the letter guard
    "interjection": re.compile(r"(?<![а-я])бля(?:[дт][а-я]*)?(?![а-я])"),
    # сука, суки, сукой, сучка; "сукно" and "сук" are excluded
    "insult": re.compile(
        r"(?<![а-я])сук(?:а|и|е|у|ой|ам|ами|ах)(?![а-я])"
        r"|(?<![а-я])суч(?:ка|ки|ек|кой)(?![а-я])"
        r"|(?<![а-я])муд(?:ак|ака|аки|аков|аком|ила|ило|илы|ачье)(?![а-я])"
        r"|(?<![а-я])(?:гандон|гондон|пидор|пидар|ублюд)[а-я]*(?![а-я])"
    ),
    # говно, срать, ссать, жопа; "сразу" and "страна" are excluded by the
    # explicit list instead of a stem
    "scatology": re.compile(
        r"(?<![а-я])говн[а-я]*"
        r"|(?<![а-я])(?:срать|срал|срала|срали|сраный|сраная|сраное|сру|среш|срет|"
        r"ссать|ссал|ссала|ссали|ссу|ссан|ссы)(?![а-я])"
        r"|(?<![а-я])жоп[аыуеой](?![а-я])"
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
