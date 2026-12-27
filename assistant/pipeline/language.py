"""Stage 2: Language and script identification baseline (build-plan §8.2, §13).

Base infrastructure implements Unicode Script detection, abstention on short
inputs, and small function-word cues for English, romanized Hindi, and
romanized Gujarati (including basic mixed-language spans). Milestone 2 adds
the full character n-gram Naive Bayes / MaxEnt classifier.
"""

from __future__ import annotations

import re
import unicodedata

from assistant.types import LanguageInfo, LanguageSpan

_WORD_RE = re.compile(r"[^\W\d_]+", re.UNICODE)

# Small high-signal starter lexicons from build-plan §13.1 & §13.2.
_EN_CUES = frozenset(
    {
        "the", "and", "is", "are", "was", "were", "how", "what", "who", "when",
        "where", "why", "which", "hello", "hi", "hey", "you", "your", "i", "am",
        "my", "me", "in", "of", "to", "for", "with", "about", "mean", "does",
        "do", "did", "can", "could", "would", "weather", "today", "tomorrow",
        "time", "date", "please", "thank", "thanks", "bye", "goodbye", "tell",
        "explain", "not", "no", "without", "this", "that", "name", "live",
    }
)
_HI_ROMAN_CUES = frozenset(
    {
        "hai", "hain", "nahi", "nahin", "kya", "aap", "kaise", "kaisa", "kaisi",
        "ho", "hun", "hoon", "namaste", "mujhe", "mera", "meri", "tum", "tera",
        "main", "mein", "aur", "kyun", "kahan", "kab", "kaun", "accha", "acha",
        "theek", "shukriya", "dhanyavad", "batao", "bataiye", "karo", "raha",
        "rahi", "tha", "thi", "bahut", "kitna", "samajh", "bhai",
    }
)
_GU_ROMAN_CUES = frozenset(
    {
        "chhe", "che", "nathi", "kem", "cho", "tame", "tamne", "tamaru", "maru",
        "mare", "shu", "su", "kyan", "kyare", "kon", "saru", "maja", "majama",
        "aabhar", "namaskar", "kaho", "barabar", "mane", "hata", "hati", "ane",
        "pan", "hoy", "nathi", "bahu", "ketlu",
    }
)

_SCRIPT_RANGES: tuple[tuple[str, int, int], ...] = (
    ("Latin", 0x0041, 0x024F),
    ("Latin", 0x1E00, 0x1EFF),
    ("Cyrillic", 0x0400, 0x052F),
    ("Greek", 0x0370, 0x03FF),
    ("Arabic", 0x0600, 0x06FF),
    ("Hebrew", 0x0590, 0x05FF),
    ("Devanagari", 0x0900, 0x097F),
    ("Bengali", 0x0980, 0x09FF),
    ("Gurmukhi", 0x0A00, 0x0A7F),
    ("Gujarati", 0x0A80, 0x0AFF),
    ("Oriya", 0x0B00, 0x0B7F),
    ("Tamil", 0x0B80, 0x0BFF),
    ("Telugu", 0x0C00, 0x0C7F),
    ("Kannada", 0x0C80, 0x0CFF),
    ("Malayalam", 0x0D00, 0x0D7F),
    ("CJK", 0x4E00, 0x9FFF),
    ("Hiragana", 0x3040, 0x309F),
    ("Katakana", 0x30A0, 0x30FF),
    ("Hangul", 0xAC00, 0xD7AF),
)

_SCRIPT_TO_DEFAULT_LANG = {
    "Devanagari": "hi",
    "Gujarati": "gu",
    "Bengali": "bn",
    "Gurmukhi": "pa",
    "Tamil": "ta",
    "Telugu": "te",
    "Kannada": "kn",
    "Malayalam": "ml",
    "Oriya": "or",
}

_SUPPORTED_LANGS = frozenset({"en", "hi", "gu"})


def char_script(ch: str) -> str:
    cp = ord(ch)
    for name, start, end in _SCRIPT_RANGES:
        if start <= cp <= end:
            return name
    cat = unicodedata.category(ch)
    if cat.startswith("L"):
        return "Other"
    return "Common"


def token_script(token: str) -> str:
    counts: dict[str, int] = {}
    for ch in token:
        sc = char_script(ch)
        if sc != "Common":
            counts[sc] = counts.get(sc, 0) + 1
    if not counts:
        return "Common"
    return max(counts.items(), key=lambda kv: kv[1])[0]


def _classify_latin_token(tok: str) -> tuple[str, float]:
    low = tok.casefold()
    if low in _GU_ROMAN_CUES and low not in _EN_CUES:
        return "gu", 0.82
    if low in _HI_ROMAN_CUES and low not in _EN_CUES:
        return "hi", 0.82
    if low in _EN_CUES:
        return "en", 0.80
    return "und", 0.30


def identify_language_and_script(raw_text: str) -> LanguageInfo:
    tokens = _WORD_RE.findall(raw_text)
    if not tokens:
        return LanguageInfo(
            language="und",
            script="Unknown",
            romanized=False,
            mixed=False,
            spans=[],
            confidence=0.0,
            abstained=True,
            supported=True,
        )

    spans: list[LanguageSpan] = []
    script_counts: dict[str, int] = {}
    lang_counts: dict[str, float] = {}

    for tok in tokens:
        sc = token_script(tok)
        script_counts[sc] = script_counts.get(sc, 0) + 1
        if sc == "Latin":
            lang, conf = _classify_latin_token(tok)
        elif sc in _SCRIPT_TO_DEFAULT_LANG:
            lang, conf = _SCRIPT_TO_DEFAULT_LANG[sc], 0.90
        elif sc != "Common":
            lang, conf = f"und-{sc.casefold()}", 0.70
        else:
            lang, conf = "und", 0.10
        spans.append(LanguageSpan(text=tok, language=lang, script=sc, confidence=conf))
        if lang != "und":
            lang_counts[lang] = lang_counts.get(lang, 0.0) + conf

    non_common_scripts = {k: v for k, v in script_counts.items() if k != "Common"}
    primary_script = (
        max(non_common_scripts.items(), key=lambda kv: kv[1])[0]
        if non_common_scripts
        else "Unknown"
    )

    total_alpha_chars = sum(len(t) for t in tokens)
    # Very short inputs ("hi", "ok") trigger abstention per build-plan §13.1 & §14.
    if total_alpha_chars <= 3 and len(tokens) == 1:
        return LanguageInfo(
            language="und",
            script=primary_script,
            romanized=False,
            mixed=False,
            spans=spans,
            confidence=0.25,
            abstained=True,
            supported=True,
        )

    if not lang_counts:
        # Latin text with zero cue hits: abstain instead of guessing English.
        return LanguageInfo(
            language="und",
            script=primary_script,
            romanized=False,
            mixed=len(non_common_scripts) > 1,
            spans=spans,
            confidence=0.30,
            abstained=True,
            supported=True,
        )

    distinct_langs = [k for k, v in lang_counts.items() if v >= 0.7]
    mixed = len(distinct_langs) > 1 or len(non_common_scripts) > 1
    primary_lang = max(lang_counts.items(), key=lambda kv: kv[1])[0]
    total_score = sum(lang_counts.values())
    dominance = lang_counts[primary_lang] / total_score if total_score else 0.0
    coverage = sum(1 for s in spans if s.language != "und") / len(spans)
    confidence = min(0.95, 0.35 + 0.35 * dominance + 0.25 * coverage)

    romanized = primary_script == "Latin" and primary_lang in {"hi", "gu"}
    supported = primary_lang in _SUPPORTED_LANGS or (
        mixed and any(lang in _SUPPORTED_LANGS for lang in distinct_langs)
    )
    if mixed:
        # Report mixed label cleanly while preserving primary language if English is present.
        detected = "mixed"
    else:
        detected = primary_lang

    return LanguageInfo(
        language=detected,
        script="Mixed" if len(non_common_scripts) > 1 else primary_script,
        romanized=romanized,
        mixed=mixed,
        spans=spans,
        confidence=confidence,
        abstained=confidence < 0.45,
        supported=supported,
    )
