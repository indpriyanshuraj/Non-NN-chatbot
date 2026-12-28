"""Semantic emoji, emoticon, operator, currency, unit & structural-marker extraction (P1).

Reuses `EMOJI_RE` from `assistant.tools.texttools` so emoji parsing stays unified
while surfacing structured `SymbolSignals` for `normalise`, `understand`,
`pragmatics`, `maths`, `source_detect`, and feedback logging.
"""

from __future__ import annotations

import re
from collections import Counter

from assistant.tools.texttools import EMOJI_RE
from assistant.types import EmojiSignal, SymbolSignals

# (category, polarity) lookup keyed by normalized emoji (with FE0F stripped for robust matching).
_EMOJI_MAP: dict[str, tuple[str, float]] = {
    # confirm / accept
    "👍": ("confirm", 0.8),
    "✅": ("confirm", 0.85),
    "👌": ("confirm", 0.75),
    "💯": ("confirm", 0.9),
    "✔": ("confirm", 0.8),
    "☑": ("confirm", 0.75),
    # reject / disagree
    "👎": ("reject", -0.8),
    "❌": ("reject", -0.85),
    "✖": ("reject", -0.7),
    # thanks / warmth
    "❤": ("thanks", 0.9),
    "♥": ("thanks", 0.85),
    "🥰": ("thanks", 0.9),
    "🙏": ("thanks", 0.85),
    "😊": ("thanks", 0.75),
    "☺": ("thanks", 0.75),
    "🤗": ("thanks", 0.8),
    # humor
    "😂": ("humor", 0.85),
    "🤣": ("humor", 0.85),
    "😄": ("humor", 0.75),
    "😆": ("humor", 0.75),
    # anger / frustration
    "😡": ("anger", -0.9),
    "😤": ("anger", -0.75),
    "🤬": ("anger", -0.95),
    "😠": ("anger", -0.85),
    # sadness
    "😢": ("sadness", -0.75),
    "😭": ("sadness", -0.8),
    "😔": ("sadness", -0.65),
    "💔": ("sadness", -0.8),
    "😞": ("sadness", -0.65),
    "☹": ("sadness", -0.65),
    # thinking / clarification
    "🤔": ("thinking", 0.0),
    "🧐": ("thinking", 0.0),
    # question
    "❓": ("question", 0.0),
    "❔": ("question", 0.0),
    # emphasis / praise
    "🔥": ("emphasis", 0.7),
    "⭐": ("emphasis", 0.7),
    "🌟": ("emphasis", 0.75),
    "👏": ("emphasis", 0.8),
    "✨": ("emphasis", 0.65),
    "🎉": ("emphasis", 0.85),
    # cancel / warning
    "⚠": ("cancel", -0.5),
    "🛑": ("cancel", -0.6),
    "⛔": ("cancel", -0.6),
    "🚫": ("cancel", -0.6),
    # wait / hold on
    "⏳": ("wait", 0.0),
    "⌛": ("wait", 0.0),
    "⏱": ("wait", 0.0),
    # sarcasm / irony
    "🙄": ("sarcasm", -0.65),
    "😏": ("sarcasm", -0.45),
    "🙃": ("sarcasm", -0.45),
}

_REACTION_PRIORITY: tuple[str, ...] = (
    "cancel",
    "wait",
    "sarcasm",
    "anger",
    "reject",
    "sadness",
    "question",
    "thinking",
    "confirm",
    "thanks",
    "humor",
    "emphasis",
)

_EMOTICON_PATTERNS: tuple[tuple[re.Pattern[str], str, float], ...] = (
    (re.compile(r"(?<!\w)(?:¯\\_\(ツ\)_/¯)"), "sarcasm", -0.2),
    (re.compile(r"(?<!\w)(?::'\(|:'-\()(?!\w)"), "sadness", -0.75),
    (re.compile(r"(?<!\w)(?::-\)|:\)|=D|:D|:-D)(?!\w)"), "thanks", 0.6),
    (re.compile(r"(?<!\w)(?:;-\)|;\))(?!\w)"), "humor", 0.35),
    (re.compile(r"(?<!\w)(?::-\(|:\()(?!\w)"), "sadness", -0.65),
    (re.compile(r"(?<!\w)(?::-\/|:/)(?!\w)"), "thinking", -0.2),
)

_OPERATOR_RE = re.compile(r"(?:×|÷|−|≈|≤|≥|≠|±|√|π|²|³|∞|∀|∃|∑|∫|→|⇒|↔|=>|->)")
_CURRENCY_RE = re.compile(r"[₹$€£¥]")
_UNIT_SYMBOL_RE = re.compile(r"(?:°[CFK]|%)")
_MARKER_RE = re.compile(r"(?:@[A-Za-z0-9._\-/]+|#[A-Za-z0-9_\-]+|^/[a-z]+|\?\?+|!+)")

_MATH_SYMBOL_SUBS: tuple[tuple[str, str], ...] = (
    ("×", "*"),
    ("÷", "/"),
    ("−", "-"),
    ("≤", "<="),
    ("≥", ">="),
    ("≠", "!="),
    ("²", "**2"),
    ("³", "**3"),
    ("π", "pi"),
    ("⇒", "=>"),
    ("→", "->"),
)


def _norm_emoji_key(ch: str) -> str:
    return ch.replace("\ufe0f", "")


def extract_symbols(text: str) -> SymbolSignals:
    """Extract structured emoji, emoticon, operator, currency, unit & marker cues."""
    if not text:
        return SymbolSignals()

    raw_emojis = EMOJI_RE.findall(text)
    counts = Counter(raw_emojis)
    emoji_signals: list[EmojiSignal] = []
    pol_sum = 0.0
    pol_n = 0
    seen_cats: set[str] = set()

    for ch, cnt in counts.items():
        cat, pol = _EMOJI_MAP.get(_norm_emoji_key(ch), ("neutral", 0.0))
        emoji_signals.append(EmojiSignal(char=ch, category=cat, polarity=pol, count=cnt))
        if cat != "neutral":
            seen_cats.add(cat)
        if pol != 0.0:
            pol_sum += pol * cnt
            pol_n += cnt

    emoticons: list[str] = []
    for pat, cat, pol in _EMOTICON_PATTERNS:
        hits = pat.findall(text)
        if hits:
            emoticons.extend(hits)
            seen_cats.add(cat)
            pol_sum += pol * len(hits)
            pol_n += len(hits)

    operators = list(dict.fromkeys(_OPERATOR_RE.findall(text)))
    currencies = list(dict.fromkeys(_CURRENCY_RE.findall(text)))
    units = list(dict.fromkeys(_UNIT_SYMBOL_RE.findall(text)))
    markers = list(dict.fromkeys(m.strip() for m in _MARKER_RE.findall(text) if m.strip()))

    reaction: str | None = None
    for cat in _REACTION_PRIORITY:
        if cat in seen_cats:
            reaction = cat
            break
    if reaction is None and any(m.startswith("??") for m in markers):
        reaction = "question"

    sentiment = max(-1.0, min(1.0, pol_sum / pol_n)) if pol_n > 0 else 0.0
    # Symbol-only when no alphanumeric letters/digits remain after removing emoticons & markers.
    stripped_no_emo = EMOJI_RE.sub("", text)
    for pat, _, _ in _EMOTICON_PATTERNS:
        stripped_no_emo = pat.sub("", stripped_no_emo)
    is_symbol_only = bool(stripped_no_emo.strip() or raw_emojis or emoticons) and not re.search(
        r"[^\W_]", stripped_no_emo, re.UNICODE
    )
    # Single or repeated "?" is also symbol-only.
    if not is_symbol_only and re.fullmatch(r"[\s?!.,;:…]+", text):
        is_symbol_only = True

    return SymbolSignals(
        emojis=emoji_signals,
        emoticons=emoticons,
        reaction=reaction,
        operators=operators,
        currencies=currencies,
        units=units,
        markers=markers,
        sentiment_hint=sentiment,
        is_symbol_only=is_symbol_only,
    )


def normalize_math_symbols(expr: str) -> str:
    """Convert Unicode mathematical operators cleanly without modifying non-math raw text."""
    s = expr
    for src, dst in _MATH_SYMBOL_SUBS:
        if src in s:
            s = s.replace(src, dst)
    # √16 -> sqrt(16), √x -> sqrt(x), √(a+b) -> sqrt(a+b)
    if "√" in s:
        s = re.sub(r"√\s*\(([^()]+)\)", r"sqrt(\1)", s)
        s = re.sub(r"√\s*([0-9]+(?:\.[0-9]+)?|[A-Za-z][A-Za-z0-9_]*)", r"sqrt(\1)", s)
    return s
