"""Centering-theory focus tracking and pronoun coreference resolution (§8.3, §9.1, §10)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from assistant.types import SessionState

_PRONOUN_FOLLOWUP_RE = re.compile(
    r"\b(?:and\s+)?(his|her|its|their|he|she|it|they)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class CorefResolution:
    resolved_text: str
    antecedent: str | None
    pronoun: str | None
    ambiguous_candidates: list[str]


def _pick_entity(session: SessionState, pronoun: str) -> tuple[str | None, list[str]]:
    entities = session.last_entities or []
    if not entities:
        return None, []
    names = [str(e.get("name") or "").strip() for e in entities if e.get("name")]
    if not names:
        return None, []

    p = pronoun.casefold()
    # Centering theory: prefer the backward-looking center (Cb) at index 0.
    if p in {"he", "his", "she", "her"}:
        person_hits = [
            str(e["name"]) for e in entities if e.get("type") in {"person", "entity", "article"} and e.get("name")
        ]
        if len(person_hits) == 1:
            return person_hits[0], person_hits
        if person_hits:
            return person_hits[0], person_hits[:2]
    if p in {"it", "its"}:
        obj_hits = [
            str(e["name"]) for e in entities if e.get("type") in {"article", "place", "entity"} and e.get("name")
        ]
        if obj_hits:
            return obj_hits[0], obj_hits[:2]
    return names[0], names[:2]


def resolve_coreference(raw_text: str, session: SessionState) -> CorefResolution:
    """Resolve follow-up pronouns against session.last_entities (Centering focus)."""
    clean = raw_text.strip()
    if not clean:
        return CorefResolution(clean, None, None, [])

    # Only resolve short/referential follow-ups so we don't mangle self-contained questions.
    if len(clean.split()) > 10:
        return CorefResolution(clean, None, None, [])

    # Bare imperative pronoun commands ("book it", "fix it") keep ambiguous guard if no referent.
    m = _PRONOUN_FOLLOWUP_RE.search(clean)
    if not m:
        return CorefResolution(clean, None, None, [])

    pronoun = m.group(1)
    # Don't rewrite generic "it" in idiomatic time/weather/dummy-subject phrases.
    if pronoun.casefold() == "it" and re.search(
        r"\b(?:what time is it|is it (?:going to|raining)|will it rain|what day is it|what date is it)\b",
        clean,
        re.IGNORECASE,
    ):
        return CorefResolution(clean, None, None, [])

    antecedent, candidates = _pick_entity(session, pronoun)
    if not antecedent:
        return CorefResolution(clean, None, pronoun, [])

    low_pron = pronoun.casefold()
    if low_pron in {"his", "her", "its", "their"}:
        replacement = f"{antecedent}'s"
    else:
        replacement = antecedent

    resolved = clean[: m.start(1)] + replacement + clean[m.end(1) :]
    # Trim leading "and " for clean factoid follow-ups like "And his wife?" -> "Albert Einstein's wife?"
    resolved = re.sub(r"^(?:and\s+)", "", resolved, flags=re.IGNORECASE).strip()
    return CorefResolution(
        resolved_text=resolved,
        antecedent=antecedent,
        pronoun=pronoun,
        ambiguous_candidates=candidates,
    )
