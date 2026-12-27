"""Language-specific tokenisation and stemming (build-plan §8.2).

Never applies English Porter stemming to non-English or Indic scripts.
"""

from __future__ import annotations

import re
import unicodedata

# Preserve Indic combining marks (matras, nukta, virama) attached to base letters.
def tokenize_for_language(text: str, language: str = "en") -> list[str]:
    """Tokenise text respecting script combining marks for Indic languages."""
    tokens: list[str] = []
    current: list[str] = []
    for ch in text:
        cat = unicodedata.category(ch)
        if cat[0] in ("L", "N") or (cat[0] == "M" and current):
            current.append(ch.casefold() if language in {"en", "und", "mixed"} else ch)
        else:
            if current:
                tokens.append("".join(current))
                current = []
    if current:
        tokens.append("".join(current))
    return tokens


_EN_SIMPLE_SUFFIXES: tuple[tuple[str, str, int], ...] = (
    ("ational", "ate", 4),
    ("ization", "ize", 4),
    ("fulness", "ful", 4),
    ("ousness", "ous", 4),
    ("iveness", "ive", 4),
    ("ement", "", 4),
    ("ment", "", 4),
    ("ness", "", 4),
    ("able", "", 4),
    ("ible", "", 4),
    ("tion", "t", 3),
    ("sion", "s", 3),
    ("ing", "", 3),
    ("ies", "y", 2),
    ("ied", "y", 2),
    ("ers", "", 3),
    ("est", "", 3),
    ("ed", "", 3),
    ("ly", "", 3),
    ("es", "", 3),
)

_EN_NO_STEM = frozenset(
    {
        "this", "his", "was", "has", "does", "goes", "yes", "bus", "gas", "plus",
        "news", "paris", "mars", "physics", "maths", "series", "species", "lens",
    }
)


def stem_english(token: str) -> str:
    """Lightweight deterministic English stemmer (Porter-inspired, zero deps)."""
    w = token.casefold()
    if len(w) <= 3 or w in _EN_NO_STEM or not w.isascii() or not w.isalpha():
        return w
    for suffix, replacement, min_stem in _EN_SIMPLE_SUFFIXES:
        if w.endswith(suffix):
            stem = w[: -len(suffix)]
            if len(stem) >= min_stem:
                out = stem + replacement
                # Collapse trailing doubled consonant (running -> run, stopped -> stop).
                if suffix in ("ing", "ed") and len(out) >= 3 and out[-1] == out[-2] and out[-1] not in "lsz":
                    out = out[:-1]
                return out
    if w.endswith("s") and not w.endswith("ss") and len(w) > 4:
        return w[:-1]
    return w


_INDIC_LIGHT_SUFFIXES = (
    "ों", "ियां", "ियाँ", "ना", "ने", "नी",
    "માં", "થી", "નું", "ની", "નો", "ના", "ઓ",
)


def stem_token(token: str, language: str = "en") -> str:
    """Dispatch stemming strictly by language; never run English stemmer on non-English."""
    if language == "en":
        return stem_english(token)
    if language in {"hi", "gu"} and not token.isascii():
        for suf in _INDIC_LIGHT_SUFFIXES:
            if token.endswith(suf) and len(token) > len(suf) + 2:
                return token[: -len(suf)]
        return token
    # Unsupported or romanized: preserve verbatim.
    return token.casefold() if token.isascii() else token


def stemmed_tokens(text: str, language: str = "en") -> list[str]:
    return [stem_token(tok, language) for tok in tokenize_for_language(text, language)]
