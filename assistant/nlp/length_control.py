"""Customizable reply, summary & composition length control.

Supports:
- Digits AND English number-words ("two hundred words", "fifty wrods", "a hundred words", "150w")
- Min-max ranges ("between 100 and 150 words", "100-150 words", "from 80 to 120 words")
- Lower bounds ("at least 200 words", "minimum 150 words", "more than 250 words")
- Compulsory / hard caps ("compulsory", "cunolosry", "strictly", "exactly", "at most", "max", "under", "within", "up to")
- Approximate targets ("about", "around", "near", "approx", "roughly", "in", "to", "~")
- Paragraphs / sentences / lines / pages ("3 paragraphs", "five sentences", "half a page", "one page")
- Per-section hints ("50 words per section", "2 sentences each", "40 words per file")
- Qualitative cues ("more long", "very long", "detailed", "brief", "short", "tiny")
- Auto size cap derived from source/message size when user does not specify one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from assistant.nlp.numbers import normalize_word_numbers

MAX_SUPPORTED_GEN_WORDS = 2500

_WORD_UNIT = r"(?:words?|wrods?|wrds?|wodrs?)"
_SENT_UNIT = r"(?:sentences?|sentenses?|sentances?|sents?)"
_PARA_UNIT = r"(?:paragraphs?|paragrafs?|paragraphes?|paras?)"

_RANGE_WORDS_RE = re.compile(
    rf"\b(?:between|from)\s+(\d+)\s+(?:and|to)\s+(\d+)\s*{_WORD_UNIT}\b|\b(\d+)\s*[-–]\s*(\d+)\s*{_WORD_UNIT}\b",
    re.IGNORECASE,
)
_COMPULSORY_WORDS_RE = re.compile(
    rf"\b(?:compulsory|cunolosry|compulsary|compulsry|strictly|exactly|exact|must be|at most|max(?:imum|imun)?|under|within|no more than|not more than|limit to|up\s*to|less than)\s+(?:of\s+)?(\d+)\s*(?:{_WORD_UNIT}|w\b)",
    re.IGNORECASE,
)
_MIN_WORDS_RE = re.compile(
    rf"\b(?:at least|min(?:imum|imun)?|no less than|not less than|over|more than)\s+(\d+)\s*(?:{_WORD_UNIT}|w\b)",
    re.IGNORECASE,
)
_APPROX_WORDS_RE = re.compile(
    rf"(?:\b(?:about|around|near|approx(?:imately)?|aprox|roughly|in|to|of)\s+|~)\s*(\d+)\s*(?:{_WORD_UNIT}|w\b)",
    re.IGNORECASE,
)
_BARE_NUM_WORDS_RE = re.compile(rf"\b(\d+)\s*{_WORD_UNIT}\b|\b(\d+)w\b", re.IGNORECASE)
_COMPULSORY_SENTS_RE = re.compile(
    rf"\b(?:compulsory|cunolosry|compulsary|strictly|exactly|must be|at most|max(?:imum|imun)?|under|within)\s+(\d+)\s*{_SENT_UNIT}\b",
    re.IGNORECASE,
)
_APPROX_SENTS_RE = re.compile(
    rf"(?:\b(?:about|around|near|approx(?:imately)?|roughly|in|to)\s+|~)?\s*(\d+)\s*{_SENT_UNIT}\b",
    re.IGNORECASE,
)
_PARAS_RE = re.compile(rf"\b(\d+)\s*{_PARA_UNIT}\b", re.IGNORECASE)
_PAGES_RE = re.compile(r"\b(?:(half)\s+(?:a\s+)?page|(\d+)\s+pages?|one\s+page)\b", re.IGNORECASE)
_PER_SECTION_WORDS_RE = re.compile(
    rf"\b(\d+)\s*{_WORD_UNIT}\s+(?:per section|each|per file|per paragraph|per para)\b",
    re.IGNORECASE,
)
_DETAIL_MORE_RE = re.compile(
    r"\b(?:in detail|detailed|more detail|more info(?:rmation)?|elaborate|explain fully|more long|very long|extra long|longer|larger|full explanation|comprehensive|long)\b",
    re.IGNORECASE,
)
_BRIEF_RE = re.compile(
    r"\b(?:brief|briefly|short|concise|quick|tiny|tldr|tl;dr|one line|one sentence)\b",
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
    target_paragraphs: int | None = None
    requested_raw_words: int | None = None
    capped_notice: str = ""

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
        if self.target_paragraphs is not None:
            out["target_paragraphs"] = self.target_paragraphs
        if self.requested_raw_words is not None:
            out["requested_raw_words"] = self.requested_raw_words
        if self.capped_notice:
            out["capped_notice"] = self.capped_notice
        return out


def compute_length_spec(
    query: str,
    *,
    source_words: int = 0,
    num_sections: int = 1,
    default_max_words: int = 520,
    options: dict | None = None,
) -> LengthSpec:
    """Resolve user-requested (digits or word-numbers) or auto-scaled whole & per-section length caps."""
    opts = options or {}
    norm_q = normalize_word_numbers(query)
    detail = bool(_DETAIL_MORE_RE.search(norm_q))
    brief = bool(_BRIEF_RE.search(norm_q))
    sections = max(1, num_sections)

    m_para = _PARAS_RE.search(norm_q)
    target_paras = max(1, min(15, int(m_para.group(1)))) if m_para else None

    # Explicit API options override text cues.
    if isinstance(opts.get("max_words"), int) and opts["max_words"] > 0:
        raw_w = int(opts["max_words"])
        w = max(15, min(MAX_SUPPORTED_GEN_WORDS, raw_w))
        mode = "compulsory" if opts.get("length_mode") == "compulsory" else "approx"
        sec_w = (
            max(15, min(w, int(opts["section_words"])))
            if isinstance(opts.get("section_words"), int) and opts["section_words"] > 0
            else max(25, w // sections)
        )
        return LengthSpec(
            mode=mode,
            whole_max_words=w,
            section_max_words=sec_w,
            target_sentences=max(1, min(80, round(w / 20))),
            detail_requested=detail or w >= 300,
            approx_band_words=(int(w * 0.8), int(w * 1.2)) if mode == "approx" else None,
            target_paragraphs=target_paras,
            requested_raw_words=raw_w,
            capped_notice=(f"Requested {raw_w} words exceeds local classical generation cap ({MAX_SUPPORTED_GEN_WORDS} words)." if raw_w > MAX_SUPPORTED_GEN_WORDS else ""),
        )

    sec_override = _PER_SECTION_WORDS_RE.search(norm_q)
    explicit_sec = int(sec_override.group(1)) if sec_override else None

    # 1. Explicit min-max range ("between 100 and 150 words", "100-150 words")
    m_range = _RANGE_WORDS_RE.search(norm_q)
    if m_range:
        lo_s = m_range.group(1) or m_range.group(3)
        hi_s = m_range.group(2) or m_range.group(4)
        lo, hi = sorted((max(10, int(lo_s)), max(10, int(hi_s))))
        hi_cap = min(MAX_SUPPORTED_GEN_WORDS, hi)
        notice = (
            f"Requested up to {hi} words exceeds local classical cap ({MAX_SUPPORTED_GEN_WORDS} words)."
            if hi > MAX_SUPPORTED_GEN_WORDS
            else ""
        )
        return LengthSpec(
            mode="compulsory",
            whole_max_words=hi_cap,
            section_max_words=max(10, min(hi_cap, explicit_sec or (hi_cap // sections))),
            target_sentences=max(1, min(80, round(((lo + hi_cap) / 2) / 18))),
            detail_requested=hi_cap >= 300,
            approx_band_words=(min(lo, hi_cap), hi_cap),
            target_paragraphs=target_paras,
            requested_raw_words=hi,
            capped_notice=notice,
        )

    # 2. Compulsory / hard cap
    m_comp_w = _COMPULSORY_WORDS_RE.search(norm_q)
    if m_comp_w:
        raw_w = int(m_comp_w.group(1))
        w = max(10, min(MAX_SUPPORTED_GEN_WORDS, raw_w))
        notice = (
            f"Requested {raw_w} words exceeds local classical cap ({MAX_SUPPORTED_GEN_WORDS} words)."
            if raw_w > MAX_SUPPORTED_GEN_WORDS
            else ""
        )
        sec_w = max(10, min(w, explicit_sec or (w // sections)))
        return LengthSpec(
            mode="compulsory",
            whole_max_words=w,
            section_max_words=sec_w,
            target_sentences=max(1, min(90, round(w / 18))),
            detail_requested=w >= 300,
            target_paragraphs=target_paras,
            requested_raw_words=raw_w,
            capped_notice=notice,
        )

    # 3. Minimum / lower bound ("at least 200 words")
    m_min_w = _MIN_WORDS_RE.search(norm_q)
    if m_min_w:
        raw_min = int(m_min_w.group(1))
        target = max(20, min(MAX_SUPPORTED_GEN_WORDS, raw_min))
        upper = min(MAX_SUPPORTED_GEN_WORDS, int(round(target * 1.30)))
        notice = (
            f"Requested at least {raw_min} words exceeds local classical cap ({MAX_SUPPORTED_GEN_WORDS} words)."
            if raw_min > MAX_SUPPORTED_GEN_WORDS
            else ""
        )
        return LengthSpec(
            mode="approx",
            whole_max_words=upper,
            section_max_words=max(20, min(upper, explicit_sec or (upper // sections))),
            target_sentences=max(2, min(90, round(target / 18))),
            detail_requested=target >= 250,
            approx_band_words=(target, upper),
            target_paragraphs=target_paras,
            requested_raw_words=raw_min,
            capped_notice=notice,
        )

    # 4. Approximate word target ("about 100 words", "in two hundred words", "~80 words")
    m_app_w = _APPROX_WORDS_RE.search(norm_q)
    if m_app_w:
        raw_t = int(m_app_w.group(1))
        target = max(15, min(MAX_SUPPORTED_GEN_WORDS, raw_t))
        upper = min(MAX_SUPPORTED_GEN_WORDS, int(round(target * 1.20)))
        lower = max(10, int(round(target * 0.80)))
        notice = (
            f"Requested ~{raw_t} words exceeds local classical cap ({MAX_SUPPORTED_GEN_WORDS} words)."
            if raw_t > MAX_SUPPORTED_GEN_WORDS
            else ""
        )
        sec_w = max(15, min(upper, explicit_sec or (upper // sections)))
        return LengthSpec(
            mode="approx",
            whole_max_words=upper,
            section_max_words=sec_w,
            target_sentences=max(1, min(90, round(target / 18))),
            detail_requested=target >= 280,
            approx_band_words=(lower, upper),
            target_paragraphs=target_paras,
            requested_raw_words=raw_t,
            capped_notice=notice,
        )

    # 5. Bare "<N> words" / "10000 words story" / "two hundred words essay"
    m_bare_w = _BARE_NUM_WORDS_RE.search(norm_q)
    if m_bare_w:
        raw_t = int(m_bare_w.group(1) or m_bare_w.group(2))
        target = max(15, min(MAX_SUPPORTED_GEN_WORDS, raw_t))
        upper = min(MAX_SUPPORTED_GEN_WORDS, int(round(target * 1.15)))
        lower = max(10, int(round(target * 0.85)))
        notice = (
            f"Requested {raw_t} words exceeds local classical cap ({MAX_SUPPORTED_GEN_WORDS} words)."
            if raw_t > MAX_SUPPORTED_GEN_WORDS
            else ""
        )
        return LengthSpec(
            mode="approx",
            whole_max_words=upper,
            section_max_words=max(15, min(upper, explicit_sec or (upper // sections))),
            target_sentences=max(1, min(90, round(target / 18))),
            detail_requested=target >= 260,
            approx_band_words=(lower, upper),
            target_paragraphs=target_paras,
            requested_raw_words=raw_t,
            capped_notice=notice,
        )

    # 6. Sentences ("compulsory 3 sentences", "five sentences")
    m_comp_s = _COMPULSORY_SENTS_RE.search(norm_q)
    if m_comp_s:
        sents = max(1, min(40, int(m_comp_s.group(1))))
        w = max(25, sents * 28)
        return LengthSpec(
            mode="compulsory",
            whole_max_words=w,
            section_max_words=max(20, explicit_sec or (w // sections)),
            target_sentences=sents,
            detail_requested=sents >= 6,
            target_paragraphs=target_paras,
        )

    m_app_s = _APPROX_SENTS_RE.search(norm_q)
    if m_app_s:
        sents = max(1, min(40, int(m_app_s.group(1))))
        w = max(35, sents * 30)
        return LengthSpec(
            mode="approx",
            whole_max_words=w,
            section_max_words=max(25, explicit_sec or (w // sections)),
            target_sentences=sents,
            detail_requested=sents >= 6,
            approx_band_words=(max(15, int(w * 0.75)), w),
            target_paragraphs=target_paras,
        )

    # 7. Pages / paragraph counts ("half a page", "one page", "3 paragraphs")
    m_page = _PAGES_RE.search(norm_q)
    if m_page:
        if m_page.group(1):
            target = 150
        elif m_page.group(2):
            target = min(MAX_SUPPORTED_GEN_WORDS, int(m_page.group(2)) * 300)
        else:
            target = 300
        upper = min(MAX_SUPPORTED_GEN_WORDS, int(round(target * 1.15)))
        return LengthSpec(
            mode="approx",
            whole_max_words=upper,
            section_max_words=max(40, explicit_sec or (upper // sections)),
            target_sentences=max(4, min(80, round(target / 18))),
            detail_requested=target >= 250,
            approx_band_words=(int(target * 0.85), upper),
            target_paragraphs=target_paras,
            requested_raw_words=target,
        )

    if target_paras is not None:
        target = min(MAX_SUPPORTED_GEN_WORDS, target_paras * 85)
        upper = min(MAX_SUPPORTED_GEN_WORDS, int(round(target * 1.20)))
        return LengthSpec(
            mode="approx",
            whole_max_words=upper,
            section_max_words=max(40, explicit_sec or (upper // sections)),
            target_sentences=max(target_paras * 2, round(target / 18)),
            detail_requested=target >= 250,
            approx_band_words=(int(target * 0.8), upper),
            target_paragraphs=target_paras,
            requested_raw_words=target,
        )

    # 8. Auto-scaled cap based on source/message size.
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
    last_end = max(clipped.rfind("."), clipped.rfind("!"), clipped.rfind("?"))
    if last_end >= int(len(clipped) * 0.7):
        return clipped[: last_end + 1]
    return clipped.rstrip(".,;:") + "…"


_SENT_SPLIT_TARGET_RE = re.compile(r"(?<=[.!?])\s+")


def select_to_word_target(
    source_text: str,
    target_words: int,
    *,
    hard_cap: int | None = None,
    mode: str = "approx",
) -> tuple[str, dict[str, object]]:
    """Select ranked source sentences until reaching ~90–100% of `target_words` without padding.

    Fixes the UX bug where asking for a "100-word summary" returned only ~15 words
    even when the source had plenty of readable content.
    """
    from assistant.nlp.textrank import summarize_text

    cleaned = re.sub(r"\s+", " ", (source_text or "")).strip()
    if not cleaned:
        return "", {"source_words": 0, "selected_words": 0, "target_words": target_words, "shortfall_note": ""}

    all_sents = [s.strip() for s in _SENT_SPLIT_TARGET_RE.split(cleaned) if len(s.strip().split()) >= 3]
    if not all_sents:
        all_sents = [cleaned]
    src_words = len(cleaned.split())
    cap = hard_cap if (hard_cap is not None and hard_cap > 0) else target_words
    goal = max(12, min(cap, target_words))

    # Rank ALL sentences with TextRank (passing top_k=len(all_sents)) so we never stop early at 2–3 sentences.
    ranked = summarize_text(cleaned, top_k=max(len(all_sents), 1))
    # Preserve original ordering indexes so the final summary flows naturally.
    order_map = {s.casefold(): i for i, s in enumerate(all_sents)}
    chosen: list[tuple[int, str]] = []
    seen: set[str] = set()
    used = 0

    for sent in ranked:
        s = sent.strip()
        key = s.casefold()
        if not s or key in seen:
            continue
        wc = len(s.split())
        if chosen and used + wc > cap:
            # Skip oversized sentence and keep trying shorter ranked sentences to get closer to target!
            continue
        seen.add(key)
        chosen.append((order_map.get(key, len(all_sents) + len(chosen)), s))
        used += wc
        if used >= int(goal * 0.92):
            break

    # If still well below target (e.g. >20% short) and source has remaining sentences, fill with unpicked sentences.
    if used < int(goal * 0.85):
        for idx, s in enumerate(all_sents):
            key = s.casefold()
            if key in seen:
                continue
            wc = len(s.split())
            if chosen and used + wc > cap:
                continue
            seen.add(key)
            chosen.append((idx, s))
            used += wc
            if used >= int(goal * 0.92):
                break

    chosen.sort(key=lambda pair: pair[0])
    body = " ".join(s for _, s in chosen).strip()
    if mode == "compulsory" and len(body.split()) > cap:
        body = cap_text_words(body, cap, hard=True)
    elif len(body.split()) > cap:
        body = cap_text_words(body, cap, hard=False)
    sel_words = len(body.split())
    shortfall = ""
    if src_words < int(goal * 0.80):
        shortfall = f"source contains {src_words} readable words, below the requested {goal} words"
    return body, {
        "source_words": src_words,
        "selected_words": sel_words,
        "target_words": goal,
        "shortfall_note": shortfall,
    }
