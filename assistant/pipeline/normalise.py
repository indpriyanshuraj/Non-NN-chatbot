"""Stage 1: Normalisation with language-aware tokenisation & SymSpell helper (§8.1).

Keeps original text intact and never translates or transliterates input.
Spelling correction runs selectively on English tokens via SymSpell after
language identification so non-English/romanized words are never corrupted.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from assistant.nlp.spelling import get_spell_corrector
from assistant.nlp.stemmer import tokenize_for_language
from assistant.nlp.symbols import extract_symbols
from assistant.types import SymbolSignals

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
    spell_changes: list[tuple[str, str]] = field(default_factory=list)
    symbols: SymbolSignals = field(default_factory=SymbolSignals)


def normalise(raw_text: str, *, long_word_threshold: int = 500) -> NormalisedInput:
    raw = raw_text if isinstance(raw_text, str) else ""
    symbols = extract_symbols(raw)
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
            symbols=symbols,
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
        symbols=symbols,
    )


def apply_spell_correction(norm: NormalisedInput, language: str) -> NormalisedInput:
    """Apply spelling + broken-English/shorthand repair strictly for English (norm.raw stays untouched!)."""
    if norm.is_empty or language != "en":
        return norm
    from assistant.nlp.grammar_repair import repair_broken_english

    corrector = get_spell_corrector()
    corrected_raw, spell_changes = corrector.correct_text(norm.raw.strip())
    repaired_raw, gram_changes = repair_broken_english(corrected_raw)
    changes = spell_changes + gram_changes
    if not changes:
        return norm
    expanded = repaired_raw
    for pattern, repl in _CONTRACTIONS:
        expanded = pattern.sub(repl, expanded)
    cleaned = re.sub(r"\s+", " ", expanded.casefold()).strip()
    return NormalisedInput(
        raw=norm.raw,  # Original text ALWAYS preserved (build-plan §8.1 & §13.3).
        cleaned=cleaned,
        sentences=norm.sentences,
        tokens=tokenize_for_language(cleaned, language),
        word_count=norm.word_count,
        is_empty=norm.is_empty,
        is_too_long=norm.is_too_long,
        spell_changes=changes,
        symbols=norm.symbols,
    )
