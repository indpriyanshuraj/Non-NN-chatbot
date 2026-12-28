"""Follow-up suggestions grounded in what the turn actually contained.

A suggestion is only offered when the answer supports it: "advantages and
disadvantages" appears for a technology or process, not for a word definition;
"what else did X do" only when the answer is about a person; "when did X begin"
only when the answer has dates. Everything is derived from the question, the
answer text, the citations and the route class.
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

# A technology, system or process: the only case where "how it works" and
# "advantages / disadvantages" are sensible follow-ups.
_TECH_TERMS = (
    "algorithm", "protocol", "encryption", "cipher", "system", "technology",
    "technique", "method", "software", "hardware", "machine", "process",
    "network", "framework", "architecture", "compiler", "database", "quantum",
    "blockchain", "circuit", "operating system", "cryptography", "compression",
)

_PERSON_HINTS = (
    "was born", "born on", "is an american", "is an indian", "is a british",
    "physicist", "scientist", "inventor", "mathematician", "philosopher",
    "politician", "economist", "astronomer", "chemist", "biologist",
)

_DATE_RE = re.compile(r"\b(?:1[0-9]{3}|20[0-9]{2})\b")
_NUMBER_RE = re.compile(r"\d")


def _subject(question: str, citations: list[Any] | None = None) -> str:
    """The noun phrase the question is about, trimmed to something chip-sized."""
    q = question.strip().rstrip("?.! ")
    q = _LEAD_IN.sub("", q)
    # "who invented the telephone" -> "the telephone"
    q = re.sub(
        r"^(?:invented|discovered|created|wrote|painted|founded|designed|developed|composed|directed|proposed|made|built)\s+",
        "",
        q,
        flags=re.IGNORECASE,
    )
    q = re.sub(r"^(?:the|a|an)\s+", "", q, flags=re.IGNORECASE)
    proper = [w for w in re.findall(r"\b[A-Z][a-zA-Z]{2,}\b", q)]
    if proper:
        return proper[-1][:48]
    words = [w for w in re.split(r"\s+", q) if w]
    if not words:
        # Fall back to the citation title when the question has no noun phrase.
        for c in citations or []:
            title = str(getattr(c, "title", "") or "")
            if title:
                return title[:48]
        return ""
    keep: list[str] = []
    for w in words[:6]:
        if w.casefold() in {"of", "in", "on", "at", "for", "and", "or", "with", "from"} and keep:
            break
        if w.casefold() in _STOPWORDS and keep:
            break
        keep.append(w)
    return " ".join(keep).strip(" ,")[:48]


def _features(answer: str) -> dict[str, bool]:
    """What the answer text is actually about."""
    low = answer.casefold()
    return {
        "tech": any(term in low for term in _TECH_TERMS),
        "person": any(hint in low for hint in _PERSON_HINTS),
        "dates": bool(_DATE_RE.search(answer)),
        "numbers": bool(_NUMBER_RE.search(answer)),
        "steps": bool(re.search(r"\b(?:first|then|next|finally|step\s*\d)\b", low)),
    }


def build_suggestions(
    *,
    question: str,
    answer: str,
    route_class: str,
    citations: list[Any] | None = None,
) -> list[str]:
    """Up to three follow-ups that this specific answer supports."""
    out: list[str] = []
    cites = citations or []
    subject = _subject(question, cites)
    feats = _features(answer)

    def add(line: str) -> None:
        if line and line not in out and len(out) < 3:
            out.append(line)

    if route_class == "computation":
        add("Show the steps")
        add("Try another number")
    elif route_class == "tools":
        add("Try another input")
    elif route_class in {"joke", "fun", "creative"}:
        add("Another one")
    elif route_class in {"news", "live_data"}:
        add("What about tomorrow?")
    elif route_class == "multi":
        add("Go deeper on the first one")
    elif route_class == "suggest":
        add("Give me more like these")
        add("Pick one and explain it")
    elif route_class == "definition":
        if subject:
            add(f"Use {subject} in a sentence")
            add(f"What is the opposite of {subject}?")
    elif subject:
        # A person, a technology, a dated subject or a plain factoid each get the
        # follow-ups that fit what the answer actually said.
        if feats["person"]:
            add(f"What else did {subject} do?")
        if feats["tech"]:
            add(f"How does {subject} work?")
            add(f"What are the disadvantages of {subject}?")
        if feats["dates"]:
            if feats["person"] and "born" in answer.casefold():
                add(f"When was {subject} born?")
            elif feats["tech"]:
                add(f"When was {subject} created?")
            else:
                add(f"What is the history of {subject}?")
        add(f"Tell me more about {subject}")

    if cites:
        add("Where did you read that?")
    if feats["numbers"] and route_class not in {"computation"}:
        add("Explain the numbers")
    if feats["steps"]:
        add("Walk me through the steps")

    for generic in ("Explain that more simply", "Give me an example", "What should I ask next?"):
        if len(out) >= 3:
            break
        add(generic)
    return out[:3]
