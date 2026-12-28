"""Slot extraction, multi-question splitting, and contradiction detection (§8.3, §14)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_QUANTITY_UNIT_RE = re.compile(
    r"(?P<qty>[+-]?\d+(?:,\d{3})*(?:\.\d+)?)\s*"
    r"(?P<unit>%|°[cfk]?|km|mi|miles?|m|cm|mm|kg|g|lb|lbs|pounds?|hours?|hrs?|minutes?|mins?|seconds?|secs?|days?|weeks?|years?|usd|inr|eur|gbp)?\b",
    re.IGNORECASE,
)

_COMPARE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^\s*(.+?)\s+(?:vs\.?|versus)\s+(.+?)[?.!]*$", re.IGNORECASE),
    re.compile(r"^\s*compare\s+(?:the\s+)?(.+?)\s+(?:and|with|to)\s+(.+?)[?.!]*$", re.IGNORECASE),
    re.compile(
        r"^\s*(?:what\s+(?:is|are)\s+(?:the\s+)?difference\s+between|difference\s+between|tell\s+(?:me\s+)?(?:the\s+)?difference\s+between)\s+(.+?)\s+and\s+(.+?)[?.!]*$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^\s*(?:what(?:'s|\s+is|\s+are)\s+(?:a\s+|an\s+|the\s+)?)(.+?)\s*[,;]\s*(?:and\s+)?(?:what(?:'s|\s+is|\s+are)\s+(?:a\s+|an\s+|the\s+)?)(.+?)(?:\s*[,;]\s*(?:tell|explain|show|give|what\s+is)?\s*(?:me\s+)?(?:the\s+)?difference.*)?[?.!]*$",
        re.IGNORECASE,
    ),
)

_DATE_WORD_RE = re.compile(
    r"\b(\d{4}-\d{2}-\d{2}|today|tomorrow|yesterday|tonight|this (?:morning|afternoon|evening|week)|over the weekend)\b",
    re.IGNORECASE,
)

_PLACE_PREPOSITION_RE = re.compile(
    r"\b(?:in|for|at|from|to|between)\s+([A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+){0,2})"
)

_MAX_WORDS_RE = re.compile(r"\b(?:under|less than|at most|max(?:imum)?)\s+(\d+)\s+words?\b", re.IGNORECASE)
_MIN_WORDS_RE = re.compile(r"\b(?:over|more than|at least|min(?:imum)?)\s+(\d+)\s+words?\b", re.IGNORECASE)


@dataclass
class ExtractedSlots:
    places: list[str] = field(default_factory=list)
    dates: list[str] = field(default_factory=list)
    quantities: list[dict[str, str]] = field(default_factory=list)
    comparison_pair: tuple[str, str] | None = None
    contradictions: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        out: dict[str, object] = {}
        if self.places:
            out["places"] = self.places
        if self.dates:
            out["dates"] = self.dates
        if self.quantities:
            out["quantities"] = self.quantities
        if self.comparison_pair:
            out["comparison_pair"] = list(self.comparison_pair)
        if self.contradictions:
            out["contradictions"] = self.contradictions
        return out


def extract_comparison_pair(text: str) -> tuple[str, str] | None:
    clean = text.strip()
    for pat in _COMPARE_PATTERNS:
        m = pat.match(clean)
        if m:
            left = m.group(1).strip(" ?.!,'\"")
            right = m.group(2).strip(" ?.!,'\"")
            # Trim trailing context clauses ("compare TCP and UDP for live gaming packets" -> "UDP").
            right = re.sub(
                r"\s+(?:for|in|with|when|on|about|regarding|as\s+used\s+in)\s+.+$",
                "",
                right,
                flags=re.IGNORECASE,
            ).strip(" ?.!,'\"")
            if left and right:
                return (left, right)
    return None


def detect_contradictions(text: str) -> list[str]:
    low = text.casefold()
    issues: list[str] = []

    max_m = _MAX_WORDS_RE.search(text)
    min_m = _MIN_WORDS_RE.search(text)
    if max_m and min_m and int(max_m.group(1)) < int(min_m.group(1)):
        issues.append(
            f"word count cannot be both <= {max_m.group(1)} and >= {min_m.group(1)}"
        )

    if any(k in low for k in ("short summary", "one sentence", "briefly", "tldr")) and any(
        k in low for k in ("very detailed", "exhaustive", "long essay", "1000 words")
    ):
        issues.append("length cannot be both brief/one-sentence and detailed/long essay")

    if "only english" in low and ("in hindi" in low or "in gujarati" in low):
        issues.append("language cannot be both 'only English' and another target language")

    if "today only" in low and "tomorrow" in low:
        issues.append("date constraint conflicts between 'today only' and 'tomorrow'")

    return issues


def extract_slots(text: str) -> ExtractedSlots:
    places = []
    for m in _PLACE_PREPOSITION_RE.finditer(text):
        p = m.group(1).strip()
        if p not in places:
            places.append(p)

    dates = []
    for m in _DATE_WORD_RE.finditer(text):
        d = m.group(1).casefold()
        if d not in dates:
            dates.append(d)

    quantities = []
    for m in _QUANTITY_UNIT_RE.finditer(text):
        qty = m.group("qty")
        unit = (m.group("unit") or "").strip()
        if qty:
            quantities.append({"value": qty, "unit": unit})

    return ExtractedSlots(
        places=places,
        dates=dates,
        quantities=quantities,
        comparison_pair=extract_comparison_pair(text),
        contradictions=detect_contradictions(text),
    )


_ENUM_LINE_RE = re.compile(r"^\s*(?:\d+[.)]|[-*\u2022])\s+(.+)$")


def split_multi_questions(raw_text: str, *, max_parts: int = 5) -> list[str]:
    """Split a compound message into its questions.

    Handles "?"-separated and ";"-separated questions, numbered/bulleted lists
    (one question per line) and "and also" joins. Pasted multiline prose is
    never split on semicolons.
    """
    clean = raw_text.strip()
    if not clean:
        return []
    # A numbered or bulleted list: every line is one question.
    lines = [ln for ln in clean.splitlines() if ln.strip()]
    if len(lines) >= 2:
        enumerated = [m.group(1).strip() for ln in lines if (m := _ENUM_LINE_RE.match(ln))]
        if len(enumerated) == len(lines) and len(enumerated) >= 2:
            return [p for p in enumerated if p][:max_parts]
        return [clean]
    # Do NOT split @file queries, C-style ternaries (`cond ? a : b`), equation systems, or long prompts!
    if "@" in clean or ("?" in clean and ":" in clean) or len(clean.split()) > 32:
        return [clean]
    # Keep comparison/difference prompts intact so understand() extracts both sides as one comparison.
    low_clean = clean.casefold()
    if any(k in low_clean for k in ("difference", "compare", " vs ", " vs.", " versus ")):
        return [clean]
    # Split comma-chained WH questions like "What is Java, what is Python" (never split "Namaste, how are you?").
    comma_wh = [p.strip() for p in re.split(r",\s+(?=(?:what|who|when|where|which|how)\b)", clean, flags=re.IGNORECASE) if p.strip()]
    if (
        len(comma_wh) > 1
        and all(len(p.split()) <= 16 for p in comma_wh)
        and all(re.match(r"^(?:what|who|when|where|which|how)\b", p, re.IGNORECASE) for p in comma_wh)
    ):
        return comma_wh[:max_parts]
    parts = [p.strip() for p in re.split(r"(?<=\?)\s+|;\s*", clean) if p.strip()]

    # "what is X and also who made Y" — only when both halves look like questions.
    if len(parts) == 1 and re.search(r"\band also\b", clean, re.IGNORECASE):
        halves = [h.strip(" ?.!") for h in re.split(r"\band also\b", clean, flags=re.IGNORECASE)]
        if len(halves) == 2 and all(len(h.split()) >= 2 for h in halves):
            parts = halves

    if len(parts) <= 1:
        return [clean]

    # Do not split off trailing length/detail modifiers like "What is Java? in detail".
    if len(parts) == 2 and parts[0].endswith("?") and not parts[1].endswith("?"):
        tail_low = parts[1].casefold()
        if re.match(
            r"^(?:in detail|detailed|more detail|more info|elaborate|explain fully|longer|larger|brief(?:ly)?|short|concise|"
            r"(?:about|around|near|approx|roughly|in|to|compulsory|cunolosry|strictly|exactly|exact|must be|at most|max(?:imum)?|under|within|no more than|limit to|~)\s*\d+\s*(?:words?|sentences?))\b",
            tail_low,
        ):
            return [clean]
    meaningful = [p for p in parts if len(re.findall(r"[^\W_]+", p, re.UNICODE)) >= 2]
    if len(meaningful) <= 1 or any(len(p.split()) > 20 for p in meaningful):
        return [clean]
    return meaningful[:max_parts]
