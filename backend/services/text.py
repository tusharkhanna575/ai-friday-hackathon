"""Tokenisation shared by the retriever and the guardrails (no downloads needed)."""

import re

STOPWORDS = frozenset(
    "a an and are as at be by can could did do does for from get go had has have how i if in into is it "
    "its me my of on or our should so that the their them then there these they this to up was we were "
    "what when where which who why will with would you your please tell explain mean stand about".split()
)

# Words users type -> the word the knowledge base uses.
SYNONYMS = {
    "maintainance": "maintenance", "maintenence": "maintenance",
    "equipement": "equipment", "machinary": "machine",
    "heat": "temperature", "hot": "temperature", "overheat": "temperature",
    "worn": "wear", "rotation": "rpm", "rotational": "rpm",
    "approve": "sign", "approval": "sign",
}

_SUFFIXES = ("ations", "ation", "ating", "ated", "ings", "ing", "ers", "ies", "ed", "es", "s", "e")


def _stem(word: str) -> str:
    for suffix in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 4 and not word.endswith("ss"):
            return word[: -len(suffix)]
    return word


_STEMMED_SYNONYMS = {_stem(k): _stem(v) for k, v in SYNONYMS.items()}


def words(text: str) -> list[str]:
    """Lower-cased words and numbers; '60Nm' -> ['60', 'nm']."""
    return re.findall(r"[a-z]+|\d+", (text or "").lower())


def normalize(word: str) -> str:
    stem = _stem(word)
    return _STEMMED_SYNONYMS.get(stem, stem)


def tokenize(text: str) -> list[str]:
    """Content terms, normalised. Keeps l/m/h because they name machine tiers."""
    return [
        normalize(w) for w in words(text)
        if w not in STOPWORDS and (len(w) > 1 or w in "lmh" or w.isdigit())
    ]
