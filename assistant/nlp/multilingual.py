"""Lightweight Hindi & Gujarati native-script tokenization & morphology (Sarvam P7).

No neural networks and no translation subsystem — enables better native-script
and romanized token preservation, inflection stripping, and intent features for
`hi` (Devanagari + Romanized) and `gu` (Gujarati + Romanized).
"""

from __future__ import annotations

import re

# Preserve Devanagari (\u0900-\u097F) and Gujarati (\u0A80-\u0AFF) combining matras/virama inside tokens.
_INDIC_TOKEN_RE = re.compile(
    r"[\u0900-\u097F]+|[\u0A80-\u0AFF]+|[A-Za-z0-9]+(?:'[A-Za-z]+)?",
    re.UNICODE,
)

# Ordered longest-first suffix rules (gentle inflection stripping; keeps root >= 2 chars).
_HI_SUFFIXES: tuple[str, ...] = (
    "ियों", "िया", "ियों", "ाओं", "ताओं", "वाला", "वाली", "वाले",
    "करना", "करके", "किया", "गया", "गयी", "गये", "रहा", "रही", "रहे",
    "ों", "ें", "ां", "ा", "ी", "े", "ो",
)

_GU_SUFFIXES: tuple[str, ...] = (
    "ઓમાંથી", "માંથી", "ઓનું", "ઓની", "ઓના", "ઓને", "ઓમાં",
    "વાળું", "વાળી", "વાળા", "વાનું", "રહ્યા", "રહ્યો", "રહી",
    "માં", "થી", "ને", "ના", "ની", "નું", "ઓ",
)

_ROMAN_NORM: dict[str, str] = {
    # Hindi romanized variants
    "kyaa": "kya", "ky": "kya", "kaisaa": "kaisa", "kaese": "kaise", "kaisey": "kaise",
    "nahin": "nahi", "nhi": "nahi", "nahii": "nahi", "hain": "hai", "he": "hai",
    "mera": "mera", "meri": "meri", "tumhara": "tumhara", "aaj": "aaj", "kal": "kal",
    "mausam": "mausam", "mosam": "mausam", "btao": "batao", "btaao": "batao",
    "samjhao": "samjhao", "kitna": "kitna", "kitni": "kitni", "kitne": "kitne",
    "namaskar": "namaste", "shukriya": "dhanyawad", "thx": "thanks",
    # Gujarati romanized variants
    "chhe": "che", "cho": "che", "chhu": "chu", "shu": "su", "shun": "su",
    "kema": "kem", "tamaru": "tamaru", "maru": "maru", "mharu": "maru",
    "varsad": "varsad", "varshad": "varsad", "hava": "hava", "havaman": "havaman",
    "batavo": "batavo", "samjavo": "samjavo", "ketla": "ketla", "ketli": "ketli",
    "aabhar": "aabhar",
}

_INDIC_INTENT_CUES: dict[str, frozenset[str]] = {
    "factoid": frozenset(
        {
            "कौन", "क्या", "कब", "कहाँ", "कहां", "राजधानी", "इतिहास", "खोज", "आविष्कार",
            "કોણ", "શું", "ક્યારે", "ક્યાં", "રાજધાની", "ઇતિહાસ", "શોધ",
            "kaun", "kya", "kab", "kahan", "rajdhani", "su", "kyaa", "kyare", "kyan",
        }
    ),
    "live_data": frozenset(
        {
            "मौसम", "बारिश", "तापमान", "हवा", "आज", "अभी", "समय", "तारीख",
            "હવામાન", "વરસાદ", "તાપમાન", "આજે", "અત્યારે", "સમય", "તારીખ",
            "mausam", "barish", "taapman", "havaman", "varsad", "samay", "time", "aaj", "aaje",
        }
    ),
    "computation": frozenset(
        {
            "जोड़", "घटा", "गुणा", "भाग", "कितने", "कितना", "प्रतिशत", "अनुपात", "हिसाब",
            "સરવાળો", "બાદબાકી", "ગુણાકાર", "ભાગાકાર", "કેટલા", "કેટલું", "ટકા", "ગુણોત્તર",
            "jodo", "ghatao", "guna", "bhag", "kitna", "kitne", "ketla", "ketlu", "hisab",
        }
    ),
    "definition": frozenset(
        {
            "मतलब", "अर्थ", "परिभाषा", "मतलब क्या", "અર્થ", "વ્યાખ્યા", "matlab", "arth", "vyakhya",
        }
    ),
    "memory": frozenset(
        {
            "याद", "मेरा", "मेरी", "नाम", "शहर", "भूल", "યાદ", "મારું", "મારી", "નામ", "શહેર",
            "yaad", "mera", "meri", "naam", "maru", "mari", "bhul",
        }
    ),
    "social": frozenset(
        {
            "नमस्ते", "प्रणाम", "धन्यवाद", "शुक्रिया", "अलविदा", "નમસ્તે", "નમસ્કાર", "આભાર", "આવજો",
            "namaste", "pranam", "dhanyawad", "aabhar", "alvida", "aavjo", "kem",
        }
    ),
    "comparison": frozenset(
        {
            "अंतर", "तुलना", "बेहतर", "तफावत", "સરખામણી", "ફેર", "antar", "tulna", "behtar", "sarkhamani",
        }
    ),
}


def tokenize_multilingual(text: str) -> list[str]:
    """Tokenize preserving Devanagari and Gujarati grapheme sequences."""
    raw_tokens = _INDIC_TOKEN_RE.findall(text or "")
    out: list[str] = []
    for tok in raw_tokens:
        if any("\u0900" <= ch <= "\u097F" or "\u0A80" <= ch <= "\u0AFF" for ch in tok):
            out.append(tok)
        else:
            low = tok.casefold()
            out.append(_ROMAN_NORM.get(low, low))
    return out


def stem_indic(token: str) -> str:
    """Gentle suffix stripper for Hindi (Devanagari) and Gujarati tokens."""
    if not token or len(token) <= 2:
        return token
    if any("\u0900" <= ch <= "\u097F" for ch in token):
        for suf in _HI_SUFFIXES:
            if token.endswith(suf) and len(token) - len(suf) >= 2:
                return token[: -len(suf)]
        return token
    if any("\u0A80" <= ch <= "\u0AFF" for ch in token):
        for suf in _GU_SUFFIXES:
            if token.endswith(suf) and len(token) - len(suf) >= 2:
                return token[: -len(suf)]
        return token
    return token


def extract_indic_intent_features(text: str) -> dict[str, float]:
    """Return sparse multilingual intent cue features for MaxEntIntentClassifier."""
    feats: dict[str, float] = {}
    toks = tokenize_multilingual(text)
    if not toks:
        return feats
    stems = {stem_indic(t) for t in toks} | set(toks)
    for t in toks:
        if any("\u0900" <= ch <= "\u097F" or "\u0A80" <= ch <= "\u0AFF" for ch in t):
            feats[f"ind={t}"] = 1.0
            st = stem_indic(t)
            if st != t:
                feats[f"ind_s={st}"] = 0.8
    for intent, cues in _INDIC_INTENT_CUES.items():
        if stems & cues:
            feats[f"ind_cue:{intent}"] = 1.2
    return feats
