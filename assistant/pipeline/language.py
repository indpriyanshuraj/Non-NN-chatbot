"""Stage 2: Language and script identification (build-plan §8.2, §13).

Combines:
1. Exact Unicode Script property ranges (Latin, Devanagari, Gujarati, Bengali,
   Gurmukhi, Oriya, Tamil, Telugu, Kannada, Malayalam, Arabic, Hebrew,
   Cyrillic, Greek, CJK, Hiragana, Katakana, Hangul, Thai, Georgian, Armenian).
2. Pretrained `langid` (byte n-gram 1–4 Multinomial Naive Bayes, non-neural,
   cached once at import time, restricted to en/hi/gu) for Latin-script text,
   falling back cleanly to the in-memory `CharNgramNaiveBayes` if `import langid`
   fails or confidence is low.
3. Function-word / lexical cue evidence per token for romanized Hindi/Gujarati
   and code-switching spans (cues decide romanized hi/gu and are never
   overridden by `langid`).
4. Abstention on very short or ambiguous inputs.
"""

from __future__ import annotations

from typing import Any

import math
import re
import unicodedata
from collections import Counter

from assistant.types import LanguageInfo, LanguageSpan

_WORD_RE = re.compile(r"[^\W\d_]+", re.UNICODE)

_EN_CUES = frozenset(
    {
        "the", "and", "is", "are", "was", "were", "how", "what", "who", "when",
        "where", "why", "which", "hello", "hi", "hey", "you", "your", "i", "am",
        "my", "me", "in", "of", "to", "for", "with", "about", "mean", "does",
        "do", "did", "can", "could", "would", "should", "will", "weather", "today",
        "tomorrow", "time", "date", "please", "thank", "thanks", "bye", "goodbye",
        "tell", "explain", "not", "no", "without", "this", "that", "name", "live",
        "from", "into", "between", "over", "under", "right", "now", "morning",
        "evening", "week", "weekend", "find", "near", "calculate", "convert", "solve",
        "compare", "write", "poem", "story", "capital", "population", "invented",
        "discovered", "created", "symbol", "atomic", "number", "define", "forecast",
        "temperature", "rain", "umbrella", "distance", "directions", "route",
    }
)
_HI_ROMAN_CUES = frozenset(
    {
        "hai", "hain", "nahi", "nahin", "kya", "aap", "kaise", "kaisa", "kaisi",
        "ho", "hun", "hoon", "namaste", "mujhe", "mera", "meri", "mere", "tum",
        "tumhara", "tera", "teri", "mein", "aur", "kyun", "kahan", "kab",
        "kaun", "accha", "acha", "theek", "thik", "shukriya", "dhanyavad", "batao",
        "bataiye", "karo", "karna", "raha", "rahi", "rahe", "tha", "thi", "the",
        "bahut", "kitna", "kitni", "samajh", "bhai", "yeh", "woh", "kal", "aaj",
        "jaana", "jana", "sakte", "sakta", "sakti", "aaya", "gaya", "mausam",
        "khabar", "paani", "ghar", "kaam", "dost", "yaar", "kripya", "chahiye",
        "baje", "waqt", "padega", "hoga", "bohot", "sab", "kuch", "abhi",
    }
)
_GU_ROMAN_CUES = frozenset(
    {
        "chhe", "che", "nathi", "kem", "cho", "tame", "tamne", "tamaru", "tamaro",
        "maru", "maro", "mari", "mare", "shu", "su", "kyan", "kyare", "kon", "saru",
        "saras", "maja", "majama", "aabhar", "namaskar", "kaho", "barabar", "mane",
        "hata", "hati", "hatu", "ane", "pan", "hoy", "bahu", "ketlu", "ketla",
        "aaje", "kale", "varsad", "padse", "khabar", "madad", "kari", "karo",
        "kaam", "ghar", "ghare", "pachhi", "haji", "badhu", "havaman", "kevu", "kevi",
        "tara", "tari", "apne", "amne", "sacho", "saav", "jovo", "aavo", "chalo",
        "mitra", "dost", "aavyu", "khabar",
    }
)

# Small, general character-ngram training samples for Latin-script languages
# (distinct from eval/questions.jsonl to keep evaluation honest).
_LATIN_NB_SAMPLES: dict[str, tuple[str, ...]] = {
    "en": (
        "the quick brown fox jumps over the lazy dog",
        "please explain how atmospheric pressure changes during storms",
        "could you check the forecast for next week in the city",
        "who discovered the structure of the molecule in the laboratory",
        "this article describes the history and geography of the region",
        "thank you very much for helping with that calculation yesterday",
        "comparing two different programming languages for mobile devices",
        "there is no simple answer without checking the original source",
        "what time does the morning train arrive at the station",
        "she wrote a concise summary of the experimental results",
    ),
    "hi": (
        "namaste bhai aaj mausam bahut accha lag raha hai",
        "kya tum mujhe samjha sakte ho ki yeh kaam kaise hoga",
        "mera dost kal subah ghar wapas aa raha hai",
        "kripya thoda waqt do main abhi check karke batata hoon",
        "sab kuch theek chal raha hai koi dikkat nahi hai",
        "yeh kitaab bahut dilchasp aur asaan bhasha mein hai",
        "kal sham ko hum sab milkar chai piyenge",
        "woh kahan gaya tha aur kab wapas aayega",
        "bahut shukriya aapne meri badi madad ki hai",
        "mujhe is sawaal ka sahi jawab nahi pata",
    ),
    "gu": (
        "namaskar tame badha kem cho ane ghar ma badhu saru chhe ne",
        "aaje havaman thandu chhe ane varsad padvani shakyata chhe",
        "maro mitra kale savare station par aavse",
        "tamaru kaam khub saras thayu chhe aabhar",
        "mane aa vishay vishe vadhare mahiti nathi",
        "hu atyare ghare chu pachhi phone karish",
        "aa rasto kyan jai chhe te mane kaho ne",
        "badha loko majama chhe ane utsav ujavi rahya chhe",
        "kale tame ketla vage office javana cho",
        "tamne koi madad joiye to mane jarur kaho",
    ),
}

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
    ("Thai", 0x0E00, 0x0E7F),
    ("Georgian", 0x10A0, 0x10FF),
    ("Armenian", 0x0530, 0x058F),
    ("Ethiopic", 0x1200, 0x137F),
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
    "Thai": "th",
    "Arabic": "ar",
    "Hebrew": "he",
    "Cyrillic": "ru",
    "Greek": "el",
    "Hangul": "ko",
}

_SUPPORTED_LANGS = frozenset({"en", "hi", "gu"})


def _char_ngrams(text: str, min_n: int = 1, max_n: int = 4) -> Counter[str]:
    cleaned = f" {re.sub(r'[^a-z]+', ' ', text.casefold()).strip()} "
    counts: Counter[str] = Counter()
    length = len(cleaned)
    for n in range(min_n, max_n + 1):
        for i in range(0, max(0, length - n + 1)):
            ng = cleaned[i : i + n]
            if ng.strip():
                counts[ng] += 1
    return counts


class CharNgramNaiveBayes:
    """Compact Laplace-smoothed character n-gram (1–4) Multinomial Naive Bayes."""

    def __init__(self, samples: dict[str, tuple[str, ...]], alpha: float = 0.5) -> None:
        self.alpha = alpha
        self.langs = tuple(samples.keys())
        self.ngram_counts: dict[str, Counter[str]] = {}
        self.totals: dict[str, int] = {}
        vocab: set[str] = set()
        for lang, texts in samples.items():
            cnt: Counter[str] = Counter()
            for t in texts:
                cnt.update(_char_ngrams(t, 1, 4))
            self.ngram_counts[lang] = cnt
            self.totals[lang] = sum(cnt.values())
            vocab.update(cnt.keys())
        self.vocab_size = max(1, len(vocab))

    def score_probs(self, text: str) -> dict[str, float]:
        feats = _char_ngrams(text, 1, 4)
        if not feats:
            return {lang: 1.0 / len(self.langs) for lang in self.langs}
        log_scores: dict[str, float] = {}
        for lang in self.langs:
            cnt = self.ngram_counts[lang]
            denom = self.totals[lang] + self.alpha * self.vocab_size
            score = 0.0
            for ng, occ in feats.items():
                score += occ * math.log((cnt.get(ng, 0) + self.alpha) / denom)
            log_scores[lang] = score
        max_s = max(log_scores.values())
        exps = {lang: math.exp(s - max_s) for lang, s in log_scores.items()}
        z = sum(exps.values()) or 1.0
        return {lang: val / z for lang, val in exps.items()}


_LATIN_NB: CharNgramNaiveBayes | None = None
_LANGID_SUPPORTED: tuple[str, ...] = ("en", "hi", "gu")
_LANGID_MIN_CONFIDENCE = 0.60


def _load_langid_identifier() -> Any:
    """Load and cache the bundled langid model once (no runtime downloads)."""
    try:
        from langid.langid import LanguageIdentifier, model  # type: ignore[import-untyped]
    except ImportError:
        return None
    identifier = LanguageIdentifier.from_modelstring(model, norm_probs=True)
    identifier.set_languages(list(_LANGID_SUPPORTED))
    return identifier


_LANGID_IDENTIFIER = _load_langid_identifier()


def _classify_with_langid(text: str) -> tuple[str, float] | None:
    """Return (lang, prob) from cached langid, or None to trigger NB fallback."""
    if _LANGID_IDENTIFIER is None:
        return None
    lang, prob = _LANGID_IDENTIFIER.classify(text)
    if lang not in _LANGID_SUPPORTED or prob < _LANGID_MIN_CONFIDENCE:
        return None
    return str(lang), float(prob)


def _get_latin_nb() -> CharNgramNaiveBayes:
    global _LATIN_NB
    if _LATIN_NB is None:
        _LATIN_NB = CharNgramNaiveBayes(_LATIN_NB_SAMPLES)
    return _LATIN_NB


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
    in_gu = low in _GU_ROMAN_CUES
    in_hi = low in _HI_ROMAN_CUES
    in_en = low in _EN_CUES
    # "main" is both English ("main branch", "main idea") and romanized Hindi ("I").
    # Count it as Hindi only when the input isn't obviously English/code; handled via cue list.
    if low == "main":
        return "und", 0.30
    # Note: words shared between Hindi and Gujarati ("khabar", "kaam", "karo") stay ambiguous slightly lower.
    if in_gu and not in_en and not in_hi:
        return "gu", 0.86
    if in_hi and not in_en and not in_gu:
        return "hi", 0.86
    if in_en and not in_hi and not in_gu:
        return "en", 0.82
    if in_gu and in_hi and not in_en:
        return "und", 0.35
    if in_en and (in_hi or in_gu):
        # e.g. "the" (en article vs hi past plural) -> prefer en when ambiguous.
        return "en", 0.60
    return "und", 0.25


def _merge_spans(spans: list[LanguageSpan]) -> list[LanguageSpan]:
    """Merge adjacent spans sharing the same resolved language and script."""
    if not spans:
        return []
    merged: list[LanguageSpan] = [spans[0]]
    for sp in spans[1:]:
        prev = merged[-1]
        if prev.language == sp.language and prev.script == sp.script:
            merged[-1] = LanguageSpan(
                text=f"{prev.text} {sp.text}",
                language=prev.language,
                script=prev.script,
                confidence=max(prev.confidence, sp.confidence),
            )
        else:
            merged.append(sp)
    return merged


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

    raw_spans: list[LanguageSpan] = []
    script_counts: dict[str, int] = {}
    lang_scores: dict[str, float] = {}
    latin_tokens: list[str] = []

    for tok in tokens:
        sc = token_script(tok)
        script_counts[sc] = script_counts.get(sc, 0) + 1
        if sc == "Latin":
            latin_tokens.append(tok)
            lang, conf = _classify_latin_token(tok)
        elif sc in _SCRIPT_TO_DEFAULT_LANG:
            lang, conf = _SCRIPT_TO_DEFAULT_LANG[sc], 0.92
        elif sc != "Common":
            lang, conf = f"und-{sc.casefold()}", 0.72
        else:
            lang, conf = "und", 0.10
        raw_spans.append(LanguageSpan(text=tok, language=lang, script=sc, confidence=conf))
        if lang != "und":
            lang_scores[lang] = lang_scores.get(lang, 0.0) + conf

    non_common_scripts = {k: v for k, v in script_counts.items() if k != "Common"}
    primary_script = (
        max(non_common_scripts.items(), key=lambda kv: kv[1])[0]
        if non_common_scripts
        else "Unknown"
    )

    total_alpha_chars = sum(len(t) for t in tokens)
    # Very short inputs ("hi", "ok", "yo") abstain per build-plan §13.1 & §14.
    if total_alpha_chars <= 3 and len(tokens) == 1:
        return LanguageInfo(
            language="und",
            script=primary_script,
            romanized=False,
            mixed=False,
            spans=_merge_spans(raw_spans),
            confidence=0.25,
            abstained=True,
            supported=True,
        )

    # Combine lexical cues with pretrained langid (preferred) or in-memory NB fallback
    # for Latin segments. Cues stay deciding evidence for romanized hi/gu so langid
    # (which labels romanized Indic text as "en") never overrides them.
    nb_probs: dict[str, float] = {}
    langid_pred: tuple[str, float] | None = None
    has_roman_cue = any(sp.language in {"hi", "gu"} and sp.script == "Latin" for sp in raw_spans)

    if latin_tokens:
        latin_text = " ".join(latin_tokens)
        if len(non_common_scripts) == 1 and primary_script == "Latin":
            langid_pred = _classify_with_langid(latin_text)
        if langid_pred is not None:
            l_lang, l_prob = langid_pred
            nb_probs = {l_lang: l_prob}
            if not has_roman_cue:
                lang_scores[l_lang] = lang_scores.get(l_lang, 0.0) + 1.35 * l_prob
        else:
            nb_probs = _get_latin_nb().score_probs(latin_text)
            if len(non_common_scripts) == 1 and primary_script == "Latin":
                for lang, prob in nb_probs.items():
                    if prob >= 0.55:
                        lang_scores[lang] = lang_scores.get(lang, 0.0) + 1.35 * prob

    if not lang_scores:
        return LanguageInfo(
            language="und",
            script=primary_script,
            romanized=False,
            mixed=len(non_common_scripts) > 1,
            spans=_merge_spans(raw_spans),
            confidence=0.30,
            abstained=True,
            supported=True,
        )

    # Detect mixed-language from actual token spans (prevents NB prior from faking code-switching!).
    span_langs: dict[str, float] = {}
    for sp in raw_spans:
        if sp.language != "und" and sp.confidence >= 0.65:
            span_langs[sp.language] = span_langs.get(sp.language, 0.0) + sp.confidence
    distinct_span_langs = [k for k, v in span_langs.items() if v >= 0.75]
    mixed = len(distinct_span_langs) > 1 or len(non_common_scripts) > 1

    # Prefer actual span counts when choosing primary language; NB breaks ties / fills sparse text.
    if span_langs and not mixed:
        primary_lang = max(span_langs.items(), key=lambda kv: kv[1])[0]
    else:
        primary_lang = max(lang_scores.items(), key=lambda kv: kv[1])[0]

    total_score = sum(lang_scores.values())
    dominance = lang_scores[primary_lang] / total_score if total_score else 0.0
    coverage = sum(1 for s in raw_spans if s.language != "und") / len(raw_spans)
    nb_conf = nb_probs.get(primary_lang, 0.5) if nb_probs else 0.8
    confidence = min(0.96, 0.30 + 0.30 * dominance + 0.20 * coverage + 0.20 * nb_conf)

    # Abstain when Latin text has zero lexical cue hits unless it is long & decisive
    # (prevents Naive Bayes softmax overconfidence on short gibberish).
    if primary_script == "Latin" and not span_langs:
        if len(latin_tokens) < 6 or not nb_probs or max(nb_probs.values()) < 0.90:
            return LanguageInfo(
                language="und",
                script=primary_script,
                romanized=False,
                mixed=False,
                spans=_merge_spans(raw_spans),
                confidence=0.32,
                abstained=True,
                supported=True,
            )

    romanized = primary_script == "Latin" and primary_lang in {"hi", "gu"} and not mixed
    supported = primary_lang in _SUPPORTED_LANGS or (
        mixed and any(lang in _SUPPORTED_LANGS for lang in distinct_span_langs)
    )
    detected = "mixed" if mixed else primary_lang

    return LanguageInfo(
        language=detected,
        script="Mixed" if len(non_common_scripts) > 1 else primary_script,
        romanized=romanized,
        mixed=mixed,
        spans=_merge_spans(raw_spans),
        confidence=confidence,
        abstained=confidence < 0.45,
        supported=supported,
    )
