"""Stage 1: Normalisation (build-plan §8.1).

Keeps original text intact and never translates or transliterates input.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

_CONTRACTIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bcan't\b", re.IGNORECASE), "cannot"),
    (re.compile(r"\bwon't\b", re.IGNORECASE), "will not"),
    (re.compile(r"\bn't\b", re.IGNORECASE), " not"),
    (re.compile(r"\bi'm\b", re.IGNORECASE), "i am"),
    (re.compile(r"\byou're\b", re.IGNORECASE), "you are"),
    (re.compile(r"\bwe're\b", re.IGNORECASE), "we are"),
    (re.compile(r"\bthey're\b", re.IGNORECASE), "they are"),
    (re.compile(r"\bit's\b", re.IGNORECASE), "it is"),
    (re.compile(r"\bthat's\b", re.IGNORECASE), "that is"),
    (re.compile(r"\bwhat's\b", re.IGNORECASE), "what is"),
    (re.compile(r"\bwho's\b", re.IGNORECASE), "who is"),
    (re.compile(r"\bwhere's\b", re.IGNORECASE), "where is"),
    (re.compile(r"\bhow's\b", re.IGNORECASE), "how is"),
    (re.compile(r"\bi've\b", re.IGNORECASE), "i have"),
    (re.compile(r"\bi'll\b", re.IGNORECASE), "i will"),
    (re.compile(r"\bi'd\b", re.IGNORECASE), "i would"),
)

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?।])\s+")
_TOKEN_RE = re.compile(
    r"[+-]?\d+(?:[.,:/-]\d+)*%?|°[cfk]?|[$€£¥₹]|[^\W_]+(?:'[^\W_]+)?",
    re.UNICODE,
)


@dataclass
class NormalisedInput:
    raw: str
    cleaned: str
    sentences: list[str]
    tokens: list[str]
    word_count: int
    is_empty: bool
    is_too_long: bool


def normalise(raw_text: str, *, long_word_threshold: int = 500) -> NormalisedInput:
    raw = raw_text if isinstance(raw_text, str) else ""
    stripped = unicodedata.normalize("NFKC", raw).strip()
    if not stripped:
        return NormalisedInput(
            raw=raw,
            cleaned="",
            sentences=[],
            tokens=[],
            word_count=0,
            is_empty=True,
            is_too_long=False,
        )

    expanded = stripped
    for pattern, repl in _CONTRACTIONS:
        expanded = pattern.sub(repl, expanded)

    lowered = expanded.casefold()
    cleaned = re.sub(r"\s+", " ", lowered).strip()
    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(stripped) if s.strip()]
    tokens = _TOKEN_RE.findall(cleaned)
    word_count = len(tokens)
    return NormalisedInput(
        raw=raw,
        cleaned=cleaned,
        sentences=sentences,
        tokens=tokens,
        word_count=word_count,
        is_empty=word_count == 0,
        is_too_long=word_count > long_word_threshold,
    )
