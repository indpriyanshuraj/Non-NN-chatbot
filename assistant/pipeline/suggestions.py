"""Follow-up suggestions derived from the conversation, not a fixed list.

The chips under an answer are built from what the turn actually contained: the
subject of the question, whether the answer has numbers, whether there are
citations, and the route class.
"""

from __future__ import annotations

import re
from typing import Any

_STOPWORDS = frozenset(
    {
        "what", "who", "when", "where", "which", "why", "how", "is", "are", "was",
        "were", "the", "a", "an", "of", "in", "on", "at", "to", "for", "and", "or",
        "tell", "me", "about", "give", "show", "can", "you", "please", "do", "does",
        "did", "my", "your", "this", "that", "it", "its", "with", "from", "by",
    }
)

_LEAD_IN = re.compile(
    r"^\s*(?:(?:what|who|when|where|which|why|how)\s+(?:is|are|was|were|does|do|did)?\s*"
    r"|(?:define|explain|describe|tell me about|meaning of|definition of)\s+(?:the\s+)?(?:word\s+)?)",
    re.IGNORECASE,
)


def _subject(question: str) -> str:
    """The noun phrase the question is about, trimmed to something chip-sized."""
    q = question.strip().rstrip("?.! ")
    q = _LEAD_IN.sub("", q)
    q = re.sub(r"^(?:the|a|an)\s+", "", q, flags=re.IGNORECASE)
    # A proper noun inside the question (India, Newton, Junagadh) is the best subject.
    proper = [w for w in re.findall(r"\b[A-Z][a-zA-Z]{2,}\b", q)]
    if proper:
        return proper[-1][:48]
    words = [w for w in re.split(r"\s+", q) if w]
    if not words:
        return ""
    keep: list[str] = []
    for w in words[:6]:
        if w.casefold() in {"of", "in", "on", "at", "for", "and", "or", "with", "from"} and keep:
            break
        if w.casefold() in _STOPWORDS and keep:
            break
        keep.append(w)
    return " ".join(keep).strip(" ,")[:48]


def build_suggestions(
    *,
    question: str,
    answer: str,
    route_class: str,
    citations: list[Any] | None = None,
) -> list[str]:
    """Up to three follow-ups that fit this specific turn."""
    out: list[str] = []
    subject = _subject(question)
    cites = citations or []

    if subject and route_class in {"factoid", "definition", "place", "comparison"}:
        out.append(f"Tell me more about {subject}")
    if route_class == "definition" and subject:
        out.append(f"Use {subject} in a sentence")
    if route_class == "computation":
        out.append("Show the steps")
        out.append("Try another number")
    if route_class == "tools":
        out.append("Try another input")
    if route_class in {"joke", "fun", "creative"}:
        out.append("Another one")
    if route_class in {"news", "live_data"}:
        out.append("What about tomorrow?")
    if route_class == "multi":
        out.append("Go deeper on the first one")
    if cites:
        out.append("Where did you read that?")
    if re.search(r"\d", answer) and "Show the steps" not in out:
        out.append("Explain the numbers")
    if subject and route_class in {"factoid", "definition"}:
        out.append(f"Why does {subject} matter?")
    if not out and subject:
        out.append(f"What else do you know about {subject}?")

    for generic in ("Explain that more simply", "Give me an example", "What should I ask next?"):
        if len(out) >= 3:
            break
        if generic not in out:
            out.append(generic)
    return out[:3]
