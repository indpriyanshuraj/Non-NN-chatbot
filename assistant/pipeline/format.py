"""Stage 9: Rich Markdown output formatting with paragraph pacing, tasteful emphasis & length capping."""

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
_STRUCTURED_LINE_RE = re.compile(r"^\s*(?:#{1,6}\s|[-*+]\s|\d+[.)]\s|\||>|@@|\+\+\+|---|\*\(|\$\$|\\\[)")


def _emphasize_numbers_safe(paragraph: str, *, max_bold: int = 3) -> str:
    """Highlight key dates/numbers/units outside code, links, URLs, and existing emphasis."""
    count = 0
    parts = _INLINE_SKIP_RE.split(paragraph)
    out: list[str] = []
    for idx, seg in enumerate(parts):
        # Odd indices matched _INLINE_SKIP_RE — leave completely untouched.
        if idx % 2 == 1 or not seg or count >= max_bold:
            out.append(seg)
            continue

        def _repl(m: re.Match[str]) -> str:
            nonlocal count
            if count >= max_bold:
                return m.group(0)
            count += 1
            return f"**{m.group(0)}**"

        out.append(_KEY_NUM_RE.sub(_repl, seg))
    return "".join(out)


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


def polish_markdown(text: str, *, emphasize_numbers: bool = True) -> str:
    """Pace dense paragraphs cleanly, add tasteful bold highlights, and normalize spacing."""
    if not text or not text.strip():
        return text
    lines = text.splitlines()
    blocks: list[tuple[bool, str]] = []  # (is_code_fence, content)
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
        # Leave tables, headings, lists, and blockquotes structurally intact.
        if all(_STRUCTURED_LINE_RE.match(l) for l in blk.splitlines() if l.strip()):
            rendered.append(blk)
            continue
        paced = _split_long_paragraph(blk.strip())
        if emphasize_numbers:
            paras = paced.split("\n\n")
            paced = "\n\n".join(
                p if _STRUCTURED_LINE_RE.match(p) else _emphasize_numbers_safe(p)
                for p in paras
            )
        rendered.append(paced)

    return re.sub(r"\n{3,}", "\n\n", "\n\n".join(rendered)).strip()


def format_reply(text: str, *, max_words: int = 350, hard: bool = False) -> str:
    cleaned = text.strip()
    if not cleaned:
        return "I could not produce a reply."
    polished = polish_markdown(cleaned)
    return cap_text_words(polished, max_words, hard=hard)
