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

from assistant.tools.texttools import EMOJI_RE

_STOPWORDS = frozenset(
    {
        "what", "who", "when", "where", "which", "why", "how", "is", "are", "was",
        "were", "the", "a", "an", "of", "in", "on", "at", "to", "for", "and", "or",
        "tell", "me", "about", "give", "show", "can", "you", "please", "do", "does",
        "did", "my", "your", "this", "that", "it", "its", "with", "from", "by",
        "more", "read", "he", "she", "they", "them", "him", "her", "we", "us",
        "hello", "hi", "hey", "happens", "if", "summarise", "summarize", "summary",
    }
)
_BAD_SUBJECT_WORDS = frozenset(
    {
        "he", "she", "it", "they", "them", "him", "her", "you", "me", "us", "we",
        "this", "that", "these", "those", "here", "there", "more", "about", "read",
        "you read", "more about", "hello", "hi", "hey", "ok", "yes", "no", "file",
        "summarize", "summarise", "summary", "happens", "answer", "reply", "source",
    }
)
_NON_PERSON_TERMS = frozenset(
    {
        "mass", "clock", "object", "energy", "atom", "atomic", "protocol", "algorithm",
        "database", "software", "hardware", "system", "model", "file", "json", "csv",
        "rain", "solar", "wind", "water", "acid", "cell", "heat", "light", "sound",
        "code", "data", "access", "layer", "network", "server", "memory", "git", "acid",
    }
)

_LEAD_IN = re.compile(
    r"^\s*(?:(?:tell\s+me\s+)?more\s+about\s+|"
    r"(?:what|who|when|where|which|why|how)\s+(?:is|are|was|were|does|do|did|happens\s+if)?\s*|"
    r"(?:define|explain|describe|tell\s+me\s+about|meaning\s+of|definition\s+of|summarise|summarize|summary\s+of|hello|hi|hey)\s+(?:the\s+)?(?:word\s+)?)+",
    re.IGNORECASE,
)
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w.-]+")
_REF_TAG_RE = re.compile(r"\[referring to[^\]]*\]?", re.IGNORECASE)
_REPEATED_BIGRAM_RE = re.compile(r"\b(\w+\s+\w+)\s+\1\b", re.IGNORECASE)


def _clean_citation_title(title: str) -> str:
    t = str(title or "").strip()
    t = re.sub(r"\s+—\s+.*$", "", t)
    t = re.sub(r"\s+\((?:lines?|chunk)\s+[^)]+\)$", "", t, flags=re.IGNORECASE)
    return t.strip()


def _is_valid_subject(subj: str) -> bool:
    s = subj.strip()
    if len(s) < 2 or len(s) > 48:
        return False
    if any(ch in s for ch in ("@", "[", "]", "{", "}", "`", "\n")):
        return False
    if EMOJI_RE.search(s):
        return False
    low = s.casefold()
    if low in _BAD_SUBJECT_WORDS:
        return False
    words = [w for w in re.findall(r"[a-z]+", low)]
    if not words:
        return False
    if all(w in _STOPWORDS or w in _BAD_SUBJECT_WORDS for w in words):
        return False
    if words[0] in {"you", "he", "she", "it", "hello", "hi", "hey", "happens"}:
        return False
    return True


def _looks_like_person(subject: str, answer: str) -> bool:
    if not subject:
        return False
    low_words = set(re.findall(r"[a-z]+", subject.casefold()))
    if low_words & _NON_PERSON_TERMS:
        return False
    low_ans = answer.casefold()
    return any(hint in low_ans for hint in _PERSON_HINTS)


def _lm_fluency_score(candidate: str) -> float:
    """Score suggestion naturalness via loaded PPM-D + Modified Kneser-Ney (zero crashes if absent)."""
    if _REPEATED_BIGRAM_RE.search(candidate):
        return -10.0
    if any(ch in candidate for ch in ("@", "[", "]", "{", "}")):
        return -10.0
    if EMOJI_RE.search(candidate):
        return -10.0
    try:
        from assistant.lm.loader import load_language_layer

        layer = load_language_layer()
        score = 0.0
        if layer.kn_model is not None:
            toks = re.findall(r"[a-z]+", candidate.casefold())
            if toks:
                score += float(layer.kn_model.sentence_log_prob(toks)) / max(1, len(toks))
        if layer.ppm_model is not None:
            score += float(layer.ppm_model.score_text(candidate)) * 0.5
        return score
    except Exception:
        return 0.0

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
    """Clean noun-phrase subject, preferring verified citation titles and rejecting pronouns/junk."""
    q = _REF_TAG_RE.sub(" ", question or "")
    q = _EMAIL_RE.sub(" ", q)
    q = EMOJI_RE.sub(" ", q)
    q = re.sub(r"\s+", " ", q).strip().rstrip("?.! ")
    # Apply lead-in stripping repeatedly to prevent "more about more about ...".
    for _ in range(3):
        nq = _LEAD_IN.sub("", q).strip()
        if nq == q:
            break
        q = nq
    # "who invented the telephone" -> "the telephone"
    q = re.sub(
        r"^(?:invented|discovered|created|wrote|painted|founded|designed|developed|composed|directed|proposed|made|built)\s+",
        "",
        q,
        flags=re.IGNORECASE,
    )
    q = re.sub(r"^(?:the|a|an)\s+", "", q, flags=re.IGNORECASE).strip()

    # Check cleaned question text FIRST (preserves proper nouns in tests like "Einstein", "AES").
    proper = [
        w for w in re.findall(r"\b[A-Z][a-zA-Z]{2,}\b", q)
        if w.casefold() not in _BAD_SUBJECT_WORDS and w.casefold() not in _STOPWORDS
    ]
    if proper:
        cand = proper[-1][:48]
        if _is_valid_subject(cand):
            return cand

    words = [w for w in re.split(r"\s+", q) if w]
    keep: list[str] = []
    for w in words[:5]:
        if w.casefold() in {"of", "in", "on", "at", "for", "and", "or", "with", "from"} and keep:
            break
        if w.casefold() in _STOPWORDS and keep:
            break
        if w.casefold() in _STOPWORDS or w.casefold() in _BAD_SUBJECT_WORDS:
            continue
        keep.append(w)
    cand = " ".join(keep).strip(" ,")[:48]
    if _is_valid_subject(cand):
        return cand

    # Fallback: clean citation title (e.g. "Atomic mass", "JSON") when question is elliptical/noisy.
    for c in citations or []:
        title = _clean_citation_title(str(getattr(c, "title", "") or ""))
        if _is_valid_subject(title):
            return title[:48]
    return ""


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


_NOISE_HEADINGS = frozenset(
    {"overview", "references", "external links", "see also", "further reading", "notes", "bibliography"}
)


def _heading_to_question(heading: str, topic: str) -> str:
    h = heading.strip()
    low = h.casefold()
    if low in {"advantages", "benefits", "pros", "ecological benefits", "importance"}:
        return f"What are the advantages of {topic}?" if topic else f"What are the {low}?"
    if low in {"disadvantages", "drawbacks", "risks", "limitations", "hazards", "criticism"}:
        return f"What are the disadvantages of {topic}?" if topic else f"What are the {low}?"
    if "advantage" in low and "disadvantage" in low:
        return f"What are the pros and cons of {topic}?" if topic else "What are the pros and cons?"
    if low in {"history", "origin", "etymology", "background"}:
        return f"What is the history of {topic}?" if topic else "What is the history?"
    if low in {"mechanism", "operation", "formation", "how it works", "formation mechanism"}:
        return f"How does {topic} work?" if topic else "How does it work?"
    if low in {"examples", "types", "applications", "uses"}:
        return f"What are examples of {topic}?" if topic else f"What are the {low}?"
    return f"Tell me about {h} of {topic}" if topic else f"Tell me about {h}"


def _mmr_select(candidates: list[str], *, limit: int = 3, lam: float = 0.65) -> list[str]:
    """Pick up to `limit` lexically diverse suggestion chips via greedy MMR."""
    if len(candidates) <= limit:
        return candidates
    selected: list[str] = []
    pool = list(candidates)
    while pool and len(selected) < limit:
        best_i = 0
        best_score = -1e9
        for i, cand in enumerate(pool):
            c_toks = {w for w in re.findall(r"[a-z0-9]{3,}", cand.casefold()) if w not in _STOPWORDS}
            max_sim = 0.0
            for prev in selected:
                p_toks = {w for w in re.findall(r"[a-z0-9]{3,}", prev.casefold()) if w not in _STOPWORDS}
                if c_toks and p_toks:
                    sim = len(c_toks & p_toks) / len(c_toks | p_toks)
                    if sim > max_sim:
                        max_sim = sim
            # Prefer earlier (higher-priority) candidates slightly while penalizing overlap.
            score = lam * (1.0 - 0.05 * i) - (1.0 - lam) * max_sim
            if score > best_score:
                best_score = score
                best_i = i
        selected.append(pool.pop(best_i))
    return selected


def build_suggestions(
    *,
    question: str,
    answer: str,
    route_class: str,
    citations: list[Any] | None = None,
    available_headings: list[str] | None = None,
    covered_sections: list[str] | None = None,
    topic: str = "",
) -> list[str]:
    """Up to three diverse follow-ups grounded in the answer and unread article headings."""
    out: list[str] = []
    cites = citations or []
    subject = topic.strip() or _subject(question, cites)
    feats = _features(answer)
    covered = {c.strip().casefold() for c in (covered_sections or []) if c.strip()}

    def add(line: str) -> None:
        if not line or line in out:
            return
        if _REPEATED_BIGRAM_RE.search(line) or _lm_fluency_score(line) <= -9.0:
            return
        out.append(line)

    # Heading-driven unread follow-ups (P4 question planner).
    if available_headings and route_class in {"factoid", "definition", "procedural", "comparison", "reasoning"}:
        for h in available_headings:
            hl = h.strip().casefold()
            if not hl or hl in _NOISE_HEADINGS or hl in covered:
                continue
            add(_heading_to_question(h, subject))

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
        if _looks_like_person(subject, answer):
            add(f"What else did {subject} do?")
        if feats["tech"]:
            add(f"How does {subject} work?")
            add(f"What are the disadvantages of {subject}?")
        if feats["dates"]:
            if _looks_like_person(subject, answer) and "born" in answer.casefold():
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
        if len(out) >= 6:
            break
        add(generic)
    if not available_headings:
        return out[:3]
    return _mmr_select(out, limit=3)
