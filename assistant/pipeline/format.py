"""Stage 9: Markdown output formatting (build-plan §8.10)."""

from __future__ import annotations


def format_reply(text: str, *, max_words: int = 250) -> str:
    cleaned = text.strip()
    if not cleaned:
        return "I could not produce a reply."
    words = cleaned.split()
    if len(words) > max_words:
        cleaned = " ".join(words[:max_words]).rstrip(".,;:") + "…"
    return cleaned
