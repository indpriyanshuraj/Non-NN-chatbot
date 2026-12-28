"""Deictic / pointing reference resolver (ordinals, demonstratives, numbers & source pointers).

Helps the assistant know *when* the user is pointing at something in the
previous answer, uploaded files, or topic stack — and *what* exact item,
number, topic, or file they are pointing at — asking a focused clarification
when no clear referent exists.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from assistant.types import DiscourseState, SessionState

_ORDINALS: dict[str, int] = {
    "first": 1, "1st": 1, "one": 1,
    "second": 2, "2nd": 2, "two": 2,
    "third": 3, "3rd": 3, "three": 3,
    "fourth": 4, "4th": 4, "four": 4,
    "fifth": 5, "5th": 5, "five": 5,
    "last": -1, "final": -1,
}

_ORDINAL_PTR_RE = re.compile(
    r"\b(?:the\s+)?(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|last|final)\s+"
    r"(?:one|point|item|option|step|bullet|line|reason|example|sentence|part|pro|con)\b"
    r"|#\s*([1-9])\b"
    r"|\b(?:point|item|option|step|number)\s+([1-9])\b",
    re.IGNORECASE,
)
_NUMBER_PTR_RE = re.compile(r"\b(?:that|those|this|these|the)\s+(?:number|numbers|figure|figures|stat|stats|value|percentage|amount)\b", re.IGNORECASE)
_DEMON_PTR_RE = re.compile(
    r"^(?:explain|expand(?:\s+on)?|elaborate(?:\s+on)?|tell\s+me\s+more\s+about|why\s+is|how\s+does|what\s+about|more\s+on)\s+"
    r"(that|this|it|those|these|the\s+above|the\s+last\s+one|what\s+you\s+just\s+(?:said|wrote|mentioned))\b",
    re.IGNORECASE,
)
_ITEM_LINE_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.+)$")
_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


@dataclass
class DeixisResolution:
    has_pointer: bool = False
    pointer_kind: str = ""  # ordinal, number, demonstrative, file, none
    resolved_text: str = ""
    resolved_label: str = ""
    ambiguous: bool = False
    clarification: str = ""
    index: int | None = None
    candidates: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        return {
            "has_pointer": self.has_pointer,
            "pointer_kind": self.pointer_kind,
            "resolved_label": self.resolved_label,
            "resolved_preview": self.resolved_text[:140],
            "ambiguous": self.ambiguous,
            "index": self.index,
        }


def extract_artifact_items(text: str) -> list[str]:
    """Extract ordered bullets/numbered items (or sentences if prose) from the previous reply."""
    if not text:
        return []
    items: list[str] = []
    for ln in text.splitlines():
        if ln.strip().startswith("*("):
            continue
        m = _ITEM_LINE_RE.match(ln)
        if m:
            items.append(m.group(1).strip())
    if len(items) >= 2:
        return items
    clean = re.sub(r"\n\s*\*\(.*?\)\*\s*$", "", text, flags=re.IGNORECASE).strip()
    clean = re.sub(r"^#{1,6}\s+.*$", "", clean, flags=re.MULTILINE).strip()
    sents = [s.strip() for s in _SENT_SPLIT_RE.split(re.sub(r"\s+", " ", clean)) if len(s.strip()) >= 12]
    return sents


def resolve_deixis(
    raw_text: str,
    discourse: DiscourseState,
    session: SessionState,
    *,
    persisted_file_names: list[str] | None = None,
) -> DeixisResolution:
    """Detect what item, number, entity, or file the user is pointing at."""
    text = (raw_text or "").strip()
    if not text:
        return DeixisResolution()

    art_text = ""
    topic_name = ""
    if discourse.active_topic:
        topic_name = discourse.active_topic.topic or ""
        if isinstance(discourse.active_topic.last_artifact, dict):
            art_text = str(discourse.active_topic.last_artifact.get("text_preview") or "").strip()
    if not art_text:
        for t in reversed(session.turns):
            if t.role == "assistant" and t.text.strip():
                art_text = t.text.strip()
                break

    # 1. Ordinal / indexed pointing ("the second point", "#2", "option 1", "last item").
    m_ord = _ORDINAL_PTR_RE.search(text)
    if m_ord:
        ord_word = (m_ord.group(1) or "").casefold()
        num_str = m_ord.group(2) or m_ord.group(3) or ""
        idx = _ORDINALS.get(ord_word, 0) if ord_word else int(num_str)
        items = extract_artifact_items(art_text)
        if not items:
            return DeixisResolution(
                has_pointer=True,
                pointer_kind="ordinal",
                ambiguous=True,
                index=idx,
                clarification="I don't have a previous list or multi-point answer to point back to yet — tell me which topic or item you mean.",
            )
        target_pos = len(items) - 1 if idx == -1 else idx - 1
        if 0 <= target_pos < len(items):
            picked = items[target_pos]
            label = "last item" if idx == -1 else f"item #{idx}"
            return DeixisResolution(
                has_pointer=True,
                pointer_kind="ordinal",
                resolved_text=picked,
                resolved_label=label,
                index=idx,
                candidates=items[:6],
            )
        return DeixisResolution(
            has_pointer=True,
            pointer_kind="ordinal",
            ambiguous=True,
            index=idx,
            candidates=items[:6],
            clarification=f"My previous reply only had **{len(items)}** point(s), so I couldn't find item **#{idx}**. Which point (1–{len(items)}) did you mean?",
        )

    # 2. Numeric pointing ("that number", "those figures").
    if _NUMBER_PTR_RE.search(text):
        nums = re.findall(r"(?:[₹$€£¥]\s?\d[\d,]*(?:\.\d+)?|\d[\d,]*(?:\.\d+)?%?)", art_text)
        if nums:
            return DeixisResolution(
                has_pointer=True,
                pointer_kind="number",
                resolved_text=", ".join(list(dict.fromkeys(nums))[:6]),
                resolved_label="numbers_in_last_reply",
            )
        return DeixisResolution(
            has_pointer=True,
            pointer_kind="number",
            ambiguous=True,
            clarification="I didn't find any numbers in my previous reply to explain — could you paste or name the figure you mean?",
        )

    # 3. Demonstrative pointing ("explain that", "elaborate on this", "more on it").
    m_dem = _DEMON_PTR_RE.match(text)
    if m_dem:
        if topic_name:
            return DeixisResolution(
                has_pointer=True,
                pointer_kind="demonstrative",
                resolved_text=art_text or topic_name,
                resolved_label=topic_name,
            )
        if session.last_entities:
            ent = str(session.last_entities[0].get("name") or "")
            return DeixisResolution(
                has_pointer=True,
                pointer_kind="demonstrative",
                resolved_text=ent,
                resolved_label=ent,
            )
        if persisted_file_names:
            return DeixisResolution(
                has_pointer=True,
                pointer_kind="file",
                resolved_text=persisted_file_names[-1],
                resolved_label=persisted_file_names[-1],
            )
        return DeixisResolution(
            has_pointer=True,
            pointer_kind="demonstrative",
            ambiguous=True,
            clarification="What specifically are you pointing to? Name the topic, paste the text, or mention a file like `@notes.md`.",
        )

    return DeixisResolution()
