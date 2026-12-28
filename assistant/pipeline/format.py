"""Stage 9: Adaptive mixed Markdown microplanner (bold/italic key terms, smart lists & pacing)."""

from __future__ import annotations

import re

from assistant.nlp.length_control import cap_text_words

_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'“‘*`])")
_INLINE_SKIP_RE = re.compile(
    r"(`[^`]+`|\$\$[\s\S]+?\$\$|\\\[[\s\S]+?\\\]|\\\([\s\S]+?\\\)|\$(?!\s)[^\n$]{1,80}(?<!\s)\$|\[[^\]]+\]\([^)]+\)|https?://\S+|\*\*[^*]+\*\*|\*[^*]+\*|__[^_]+__)"
)
_KEY_NUM_RE = re.compile(
    r"(?<![A-Za-z0-9_])([₹$€£¥]\s?\d[\d,]*(?:\.\d+)?|\d[\d,]*(?:\.\d+)?(?:%|°[CFK])|\d[\d,]*(?:\.\d+)?\s?(?:km/h|m/s|km|meters?|metres?|kg|mg|miles?|million|billion|trillion)\b|\b(?:1[5-9]\d{2}|20\d{2})\b)(?![A-Za-z0-9_])"
)
_QUALIFIER_RE = re.compile(
    r"\b(however|alternatively|importantly|meanwhile|note|tip|remember)\b",
    re.IGNORECASE,
)
_ACRONYM_RE = re.compile(r"(?<![A-Za-z0-9_])([A-Z]{2,6})(?![A-Za-z0-9_])")
_STRUCTURED_LINE_RE = re.compile(r"^\s*(?:#{1,6}\s|[-*+]\s|\d+[.)]\s|\||>|@@|\+\+\+|---|\*\(|\$\$|\\\[)")
_ENUM_LIST_RE = re.compile(
    r"^(?P<lead>[^.;\n]{12,140}?(?:including|such\s+as|consists?\s+of|includes?|:))\s+(?P<items>.+?)[.!]?$",
    re.IGNORECASE,
)
_SKIP_PROPER = frozenset(
    {
        "The", "This", "That", "These", "Those", "Here", "There", "However",
        "Although", "Because", "Please", "Thank", "Dear", "Best", "Warm",
        "Respected", "Yours", "Monday", "Tuesday", "Wednesday", "Thursday",
        "Friday", "Saturday", "Sunday", "January", "February", "March", "April",
        "May", "June", "July", "August", "September", "October", "November", "December",
        "I", "OK",
    }
)


def _emphasize_terms_safe(
    paragraph: str,
    *,
    keywords: tuple[str, ...] = (),
    max_bold: int = 4,
    allow_italics: bool = True,
) -> str:
    """Bold salient dates/numbers/units + key terms/proper nouns; italicize 1 qualifier per para."""
    count = 0
    italic_used = False
    parts = _INLINE_SKIP_RE.split(paragraph)
    out: list[str] = []
    kw_pats = [
        re.compile(rf"(?<![A-Za-z0-9_]){re.escape(k.strip())}(?![A-Za-z0-9_])", re.IGNORECASE)
        for k in keywords[:5]
        if len(k.strip()) >= 3
    ]

    for idx, seg in enumerate(parts):
        if idx % 2 == 1 or not seg:
            out.append(seg)
            continue

        cur = seg
        # 1. Explicit caller keywords (if any)
        for kp in kw_pats:
            if count >= max_bold:
                break
            if kp.search(cur):
                cur = kp.sub(lambda m: f"**{m.group(0)}**", cur, count=1)
                count += 1

        # 2. Re-split so freshly bolded spans are skipped for subsequent passes.
        sub_parts = _INLINE_SKIP_RE.split(cur)
        rebuilt: list[str] = []
        for sidx, sseg in enumerate(sub_parts):
            if sidx % 2 == 1 or not sseg:
                rebuilt.append(sseg)
                continue
            tmp = sseg

            # Key numbers / dates / currencies / units
            if count < max_bold:
                def _repl_num(m: re.Match[str]) -> str:
                    nonlocal count
                    if count >= max_bold:
                        return m.group(0)
                    count += 1
                    return f"**{m.group(0)}**"

                tmp = _KEY_NUM_RE.sub(_repl_num, tmp)

            # Salient all-caps acronyms (API, TCP, SQL, DNS, MW — never breaks names like Guido van Rossum!)
            if count < max_bold:
                def _repl_acr(m: re.Match[str]) -> str:
                    nonlocal count
                    word = m.group(1)
                    if count >= max_bold or word in _SKIP_PROPER:
                        return word
                    count += 1
                    return f"**{word}**"

                tmp = _ACRONYM_RE.sub(_repl_acr, tmp)

            # Subtle discourse qualifier italics (at most 1 per paragraph)
            if allow_italics and not italic_used and len(paragraph.split()) >= 8:
                def _repl_qual(m: re.Match[str]) -> str:
                    nonlocal italic_used
                    if italic_used:
                        return m.group(0)
                    italic_used = True
                    return f"*{m.group(0)}*"

                tmp = _QUALIFIER_RE.sub(_repl_qual, tmp, count=1)
            rebuilt.append(tmp)
        out.append("".join(rebuilt))
    return "".join(out)


def _maybe_listify_enum(block: str) -> str:
    """Convert dense prose containing 3+ enumerated parallel items into a short lead-in + list."""
    if "\n" in block or _STRUCTURED_LINE_RE.match(block):
        return block
    words = len(block.split())
    if words < 18 or words > 95:
        return block
    sents = [s.strip() for s in _SENT_SPLIT_RE.split(block.strip()) if s.strip()]
    # Only convert a single sentence with an explicit enumeration cue (`such as`, `including`, `:`).
    if len(sents) != 1:
        return block
    m = _ENUM_LIST_RE.match(block.strip())
    if not m:
        return block
    lead = m.group("lead").strip()
    raw_items = m.group("items").strip()
    if ";" in raw_items:
        items = [x.strip(" .") for x in raw_items.split(";") if x.strip(" .")]
    else:
        # Comma-separated list with optional Oxford/final `and`/`or`.
        norm = re.sub(r",?\s+\b(?:and|or)\b\s+", ", ", raw_items)
        items = [x.strip(" .") for x in norm.split(",") if x.strip(" .")]
    if len(items) < 3 or len(items) > 7:
        return block
    if any(len(it.split()) > 10 or len(it) < 2 for it in items):
        return block
    bullets = "\n".join(f"- {it}" for it in items)
    return f"{lead}\n\n{bullets}"


def _split_long_paragraph(block: str, *, target_sents: int = 2) -> str:
    """Split dense single-block prose (>=4 sentences or >=65 words) into crisp paragraphs."""
    if "\n" in block or _STRUCTURED_LINE_RE.match(block):
        return block
    words = len(block.split())
    sents = [s.strip() for s in _SENT_SPLIT_RE.split(block.strip()) if s.strip()]
    if len(sents) < 4 and words < 65:
        return block
    if len(sents) < 3:
        return block
    chunks: list[str] = []
    for i in range(0, len(sents), target_sents):
        chunks.append(" ".join(sents[i : i + target_sents]))
    return "\n\n".join(chunks)


def polish_markdown(
    text: str,
    *,
    emphasize_numbers: bool = True,
    keywords: tuple[str, ...] = (),
) -> str:
    """Adaptive Markdown mix: paced paragraphs, bold key terms/numbers, italic qualifiers & smart lists."""
    if not text or not text.strip():
        return text
    lines = text.splitlines()
    blocks: list[tuple[bool, str]] = []
    buf: list[str] = []
    in_fence = False

    def flush(is_code: bool) -> None:
        if buf:
            blocks.append((is_code, "\n".join(buf)))
            buf.clear()

    for ln in lines:
        if ln.strip().startswith("```"):
            if not in_fence:
                flush(False)
                in_fence = True
                buf.append(ln)
            else:
                buf.append(ln)
                flush(True)
                in_fence = False
            continue
        if in_fence:
            buf.append(ln)
            continue
        if not ln.strip():
            flush(False)
            continue
        buf.append(ln)
    flush(in_fence)

    rendered: list[str] = []
    for is_code, blk in blocks:
        if is_code:
            rendered.append(blk)
            continue
        # Leave tables, headings, lists, and blockquotes structurally intact (and skip mixed blocks with list lines).
        blk_lines = [ln for ln in blk.splitlines() if ln.strip()]
        if all(_STRUCTURED_LINE_RE.match(ln) for ln in blk_lines):
            rendered.append(blk)
            continue
        if any(re.match(r"^\s*(?:[-*+]\s|\d+[.)]\s)", ln) for ln in blk_lines):
            rendered.append(blk.strip())
            continue
        # Don't turn email/letter header blocks into lists.
        is_header_blk = bool(re.match(r"^\*\*(?:To|Cc|Bcc|Reply-To|Subject|Date|From):\*\*", blk.strip()))
        if is_header_blk:
            rendered.append(blk.strip())
            continue
        maybe_list = _maybe_listify_enum(blk.strip())
        paced = maybe_list if "\n\n- " in maybe_list else _split_long_paragraph(maybe_list)
        if emphasize_numbers:
            paras = paced.split("\n\n")
            paced = "\n\n".join(
                p
                if _STRUCTURED_LINE_RE.match(p)
                else _emphasize_terms_safe(p, keywords=keywords)
                for p in paras
            )
        rendered.append(paced)

    return re.sub(r"\n{3,}", "\n\n", "\n\n".join(rendered)).strip()


def format_reply(
    text: str,
    *,
    max_words: int = 350,
    hard: bool = False,
    keywords: tuple[str, ...] = (),
) -> str:
    cleaned = text.strip()
    if not cleaned:
        return "I could not produce a reply."
    polished = polish_markdown(cleaned, keywords=keywords)
    return cap_text_words(polished, max_words, hard=hard)
