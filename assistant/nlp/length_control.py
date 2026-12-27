"""Customizable reply & summary length control (approx, compulsory, or auto-scaled).

Supports:
- Approximate ("about 120 words", "near 100 words", "around 4 sentences", "~80 words")
- Compulsory / hard ("compulsory 60 words", "exactly 80 words", "strictly under 100 words", "max 50 words")
- Per-section hints ("50 words per section", "2 sentences each")
- Auto size cap derived from source/message size when user does not specify one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_COMPULSORY_WORDS_RE = re.compile(
    r"\b(?:compulsory|cunolosry|strictly|exactly|exact|must be|at most|max(?:imum)?|under|within|no more than|limit to)\s+(\d+)\s+words?\b",
    re.IGNORECASE,
)
_APPROX_WORDS_RE = re.compile(
    r"(?:\b(?:about|around|near|approx(?:imately)?|roughly|in|to)\s+|~)\s*(\d+)\s+words?\b",
    re.IGNORECASE,
)
_COMPULSORY_SENTS_RE = re.compile(
    r"\b(?:compulsory|cunolosry|strictly|exactly|must be|at most|max(?:imum)?|under)\s+(\d+)\s+sentences?\b",
    re.IGNORECASE,
)
_APPROX_SENTS_RE = re.compile(
    r"(?:\b(?:about|around|near|approx(?:imately)?|roughly)\s+|~)\s*(\d+)\s+sentences?\b",
    re.IGNORECASE,
)
_PER_SECTION_WORDS_RE = re.compile(
    r"\b(\d+)\s+words?\s+(?:per section|each|per file)\b", re.IGNORECASE
)
_DETAIL_MORE_RE = re.compile(
    r"\b(?:in detail|detailed|more detail|more info(?:rmation)?|elaborate|explain fully|longer|larger|full explanation|comprehensive)\b",
    re.IGNORECASE,
)
_BRIEF_RE = re.compile(
    r"\b(?:brief|briefly|short|concise|quick|tldr|tl;dr|one line|one sentence)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class LengthSpec:
    mode: str  # "auto", "approx", "compulsory"
    whole_max_words: int
    section_max_words: int
    target_sentences: int
    detail_requested: bool = False
    approx_band_words: tuple[int, int] | None = None

    def to_dict(self) -> dict[str, object]:
        out: dict[str, object] = {
            "mode": self.mode,
            "whole_max_words": self.whole_max_words,
            "section_max_words": self.section_max_words,
            "target_sentences": self.target_sentences,
            "detail_requested": self.detail_requested,
        }
        if self.approx_band_words is not None:
            out["approx_band_words"] = list(self.approx_band_words)
        return out


def compute_length_spec(
    query: str,
    *,
    source_words: int = 0,
    num_sections: int = 1,
    default_max_words: int = 500,
    options: dict | None = None,
) -> LengthSpec:
    """Resolve user-requested or auto-scaled whole & per-section length caps."""
    opts = options or {}
    detail = bool(_DETAIL_MORE_RE.search(query))
    brief = bool(_BRIEF_RE.search(query))
    sections = max(1, num_sections)

    # Explicit options override text cues if passed by API client.
    if isinstance(opts.get("max_words"), int) and opts["max_words"] > 0:
        w = max(15, min(2000, int(opts["max_words"])))
        mode = "compulsory" if opts.get("length_mode") == "compulsory" else "approx"
        sec_w = (
            max(15, min(w, int(opts["section_words"])))
            if isinstance(opts.get("section_words"), int) and opts["section_words"] > 0
            else max(25, w // sections)
        )
        sents = max(1, min(20, round(w / 22)))
        return LengthSpec(
            mode=mode,
            whole_max_words=w,
            section_max_words=sec_w,
            target_sentences=sents,
            detail_requested=detail or w >= 300,
            approx_band_words=(int(w * 0.8), int(w * 1.2)) if mode == "approx" else None,
        )

    sec_override = _PER_SECTION_WORDS_RE.search(query)
    explicit_sec = int(sec_override.group(1)) if sec_override else None

    m_comp_w = _COMPULSORY_WORDS_RE.search(query)
    if m_comp_w:
        w = max(10, min(2000, int(m_comp_w.group(1))))
        sec_w = max(10, min(w, explicit_sec or (w // sections)))
        return LengthSpec(
            mode="compulsory",
            whole_max_words=w,
            section_max_words=sec_w,
            target_sentences=max(1, min(25, round(w / 18))),
            detail_requested=w >= 300,
        )

    m_app_w = _APPROX_WORDS_RE.search(query)
    if m_app_w:
        target = max(15, min(2000, int(m_app_w.group(1))))
        upper = int(round(target * 1.20))
        lower = max(10, int(round(target * 0.80)))
        sec_w = max(15, min(upper, explicit_sec or (upper // sections)))
        return LengthSpec(
            mode="approx",
            whole_max_words=upper,
            section_max_words=sec_w,
            target_sentences=max(1, min(25, round(target / 20))),
            detail_requested=target >= 280,
            approx_band_words=(lower, upper),
        )

    m_comp_s = _COMPULSORY_SENTS_RE.search(query)
    if m_comp_s:
        sents = max(1, min(20, int(m_comp_s.group(1))))
        w = max(25, sents * 28)
        return LengthSpec(
            mode="compulsory",
            whole_max_words=w,
            section_max_words=max(20, explicit_sec or (w // sections)),
            target_sentences=sents,
            detail_requested=sents >= 6,
        )

    m_app_s = _APPROX_SENTS_RE.search(query)
    if m_app_s:
        sents = max(1, min(20, int(m_app_s.group(1))))
        w = max(35, sents * 30)
        return LengthSpec(
            mode="approx",
            whole_max_words=w,
            section_max_words=max(25, explicit_sec or (w // sections)),
            target_sentences=sents,
            detail_requested=sents >= 6,
            approx_band_words=(max(15, int(w * 0.75)), w),
        )

    # Auto-scaled cap based on source/message size when user did not specify one.
    if source_words > 0:
        if brief:
            whole = max(45, min(140, int(source_words * 0.15) + 40))
            sents = 2
        elif detail:
            whole = max(240, min(1100, int(source_words * 0.60) + 150))
            sents = max(6, min(16, round(whole / 26)))
        else:
            whole = max(140, min(900, int(source_words * 0.35) + 80))
            sents = max(4, min(12, round(whole / 30)))
    elif brief:
        whole = 100
        sents = 2
    elif detail:
        whole = max(default_max_words, 850)
        sents = 8
    else:
        # Richer, more natural multi-sentence default!
        whole = max(default_max_words, 520)
        sents = 5

    sec_w = max(40, explicit_sec or (whole // sections))
    return LengthSpec(
        mode="auto",
        whole_max_words=whole,
        section_max_words=sec_w,
        target_sentences=sents,
        detail_requested=detail,
    )


def cap_text_words(text: str, max_words: int, *, hard: bool = False) -> str:
    """Trim text cleanly to max_words (sentence boundary when possible unless hard)."""
    cleaned = text.strip()
    words = cleaned.split()
    if len(words) <= max_words:
        return cleaned
    clipped = " ".join(words[:max_words])
    if hard:
        return clipped.rstrip(",;:") + ("." if not clipped.endswith((".", "!", "?")) else "")
    # Prefer snapping back to a sentence ending within the final 25% of the cap.
    last_end = max(clipped.rfind("."), clipped.rfind("!"), clipped.rfind("?"))
    if last_end >= int(len(clipped) * 0.7):
        return clipped[: last_end + 1]
    return clipped.rstrip(".,;:") + "…"
