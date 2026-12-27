"""Stage 9: Markdown output formatting with customizable/auto length capping (§8.10)."""

from __future__ import annotations

from assistant.nlp.length_control import cap_text_words


def format_reply(text: str, *, max_words: int = 350, hard: bool = False) -> str:
    cleaned = text.strip()
    if not cleaned:
        return "I could not produce a reply."
    return cap_text_words(cleaned, max_words, hard=hard)
