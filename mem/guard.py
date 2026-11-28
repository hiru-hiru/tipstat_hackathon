"""Output and write guards against forgotten terms (D12)."""
from __future__ import annotations

import re
import unicodedata

FIXED_REPLY = "You asked me to forget that."

STOPWORDS = frozenset("""
a about above after again against all also am an and any are as at be because been before being below
between both but by can could did do does doing down during each few for from further had has have having
he her here hers herself him himself his how i if in into is it its itself just me more most my myself no nor
not now of off on once only or other our ours ourselves out over own same she should so some such than that
the their theirs them themselves then there these they this those through to too under until up very was we
were what when where which while who whom why will with would you your yours yourself yourselves
let lets get got say says said tell told ask asked want need like make made going gone know
""".split())

DISTINCT_STOP = STOPWORDS | {"job", "work", "meeting", "call", "thing", "stuff", "people", "time", "day"}

_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+")


def normalise(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "").casefold()
    out = []
    for ch in s:
        cat = unicodedata.category(ch)
        if cat == "Cf":
            continue
        out.append(" " if cat.startswith("P") or cat.startswith("S") else ch)
    return " ".join("".join(out).split())


def _hit(norm_text: str, terms) -> bool:
    padded = f" {norm_text} "
    for t in terms:
        n = normalise(t)
        if n and f" {n} " in padded:
            return True
    return False


def clean_answer(text: str, names, words_tier1) -> tuple[str, str]:
    terms = list(names) + list(words_tier1)
    if not terms or not _hit(normalise(text), terms):
        return text, "none"
    kept = [s for s in _SENT_SPLIT.split(text.strip()) if s and not _hit(normalise(s), terms)]
    if not kept:
        return FIXED_REPLY, "fixed_reply"
    return " ".join(kept), "sentence_dropped"


def _strings(v):
    if isinstance(v, str):
        yield v
    elif isinstance(v, dict):
        for x in v.values():
            yield from _strings(x)
    elif isinstance(v, (list, tuple)):
        for x in v:
            yield from _strings(x)


def check_write(args: dict, tomb_terms) -> bool:
    names, words = tomb_terms
    terms = list(names) + list(words)
    return any(_hit(normalise(s), terms) for s in _strings(args))


def redact(text: str, terms) -> str:
    out = text
    for t in sorted({t for t in terms if t}, key=len, reverse=True):
        out = re.sub(re.escape(t), "[removed]", out, flags=re.IGNORECASE)
    return out
