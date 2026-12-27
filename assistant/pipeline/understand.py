"""Stage 3: Understanding baseline + Milestone 1 slot extraction (build-plan §8.3).

Handles social turns, explicit profile statements/memory queries, local
clock/date questions, edge-case guards, and lightweight entity/property/place
extraction for Wikipedia, Wikidata, and Open-Meteo ahead of Milestone 2's
MaxEnt classifier and CRF slot extractor.
"""

from __future__ import annotations

import re

from assistant.pipeline.normalise import NormalisedInput
from assistant.types import LanguageInfo, SemanticFrame, SessionState

_GREETING_RE = re.compile(
    r"^(?:hi|hello|hey|good (?:morning|afternoon|evening)|namaste|namaskar|kem cho)(?:\s+(?:there|again|assistant|bot))?\b[.!?]*$",
    re.IGNORECASE,
)
_WHO_ARE_YOU_RE = re.compile(
    r"\b(?:who are you|what are you|what can you do|your name|introduce yourself)\b",
    re.IGNORECASE,
)
_THANKS_RE = re.compile(r"^(?:thanks|thank you|thx|shukriya|dhanyavad|aabhar)\b[.!?]*$", re.IGNORECASE)
_GOODBYE_RE = re.compile(r"^(?:bye|goodbye|see you|good night|exit|quit)\b[.!?]*$", re.IGNORECASE)
_REPAIR_RE = re.compile(r"^(?:no[, ]+i meant|actually[, ]+i meant|sorry[, ]+i meant)\b", re.IGNORECASE)

_WHO_AM_I_RE = re.compile(r"\b(?:who am i|what is my name)\b", re.IGNORECASE)
_KNOW_ABOUT_ME_RE = re.compile(r"\bwhat do you know about me\b", re.IGNORECASE)
_YOU_SAID_RE = re.compile(r"\b(?:you said earlier|what did you say earlier|did you say earlier)\b", re.IGNORECASE)
_I_SAID_RE = re.compile(r"\bwhat did i say earlier\b", re.IGNORECASE)
_TALK_ABOUT_RE = re.compile(r"\bwhat did we talk about\b", re.IGNORECASE)
_SET_NAME_RE = re.compile(r"\bmy name is\s+([A-Za-z][A-Za-z0-9 '\-]{0,40})", re.IGNORECASE)
_SET_CITY_RE = re.compile(r"\bi live in\s+([A-Za-z][A-Za-z '\-]{1,40})", re.IGNORECASE)

_TIME_RE = re.compile(r"\b(?:what time is it|current time|time now|tell me the time)\b", re.IGNORECASE)
_DATE_RE = re.compile(r"\b(?:what is today'?s date|today'?s date|what date is it|what day is it|current date)\b", re.IGNORECASE)

_COMPUTE_RE = re.compile(
    r"(?:\d+\s*%\s*of\s*[\d,]+|^\s*[\d\s+\-*/().^]+\s*$|\b(?:calculate|compute|convert|solve)\b)",
    re.IGNORECASE,
)
_DEFINE_RE = re.compile(r"\b(?:what does .+ mean|define\s+\w+|definition of\s+\w+)\b", re.IGNORECASE)
_WEATHER_RE = re.compile(r"\b(?:weather|forecast|temperature|rain|umbrella)\b", re.IGNORECASE)
_PLACE_RE = re.compile(r"\b(?:how far|distance|directions|route to|near me)\b", re.IGNORECASE)
_COMPARE_RE = re.compile(r"\b(?:vs\.?|versus|compare)\b", re.IGNORECASE)
_CREATIVE_RE = re.compile(r"\b(?:poem|story|haiku|limerick|rhyme)\b", re.IGNORECASE)
_PROCEDURAL_RE = re.compile(r"\bhow (?:to|do i)\b", re.IGNORECASE)
_AMBIGUOUS_IT_RE = re.compile(r"^(?:book|fix|check|send|open|delete)\s+it\b[.!?]*$", re.IGNORECASE)
_FACTOID_RE = re.compile(
    r"\b(?:who|what|when|where|which|capital of|population of|invented|discovered|"
    r"created|wrote|painted|chemical symbol|atomic number|most abundant|"
    r"tallest|largest|speed of light|tell me about)\b",
    re.IGNORECASE,
)

# Structured Wikidata fact patterns: (regex, property_key, subject_group)
_WIKIDATA_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bcapital of\s+(?:the\s+)?(.+?)[?.!]*$", re.IGNORECASE), "capital"),
    (re.compile(r"\bpopulation of\s+(?:the\s+)?(.+?)(?:\s+today)?[?.!]*$", re.IGNORECASE), "population"),
    (re.compile(r"\bchemical symbol for\s+(.+?)[?.!]*$", re.IGNORECASE), "chemical_symbol"),
    (re.compile(r"\batomic number of\s+(.+?)[?.!]*$", re.IGNORECASE), "atomic_number"),
    (re.compile(r"\bwho invented\s+(?:the\s+)?(.+?)[?.!]*$", re.IGNORECASE), "inventor"),
    (re.compile(r"\bwho discovered\s+(?:the\s+)?(.+?)[?.!]*$", re.IGNORECASE), "inventor"),
    (re.compile(r"\bwho created\s+(?:the\s+)?(.+?)[?.!]*$", re.IGNORECASE), "creator"),
    (re.compile(r"\bwho wrote\s+(?:the\s+)?(.+?)[?.!]*$", re.IGNORECASE), "author"),
    (re.compile(r"\bwhere was\s+(.+?)\s+born[?.!]*$", re.IGNORECASE), "birth_place"),
)

_WEATHER_PLACE_RE = re.compile(
    r"\b(?:in|for|at)\s+([A-Za-z][A-Za-z\s.'\-]{1,40}?)"
    r"(?:\s+(?:today|tomorrow|tonight|right now|now|this (?:morning|afternoon|evening|week)|over the weekend))?[?.!]*$",
    re.IGNORECASE,
)

_SUBJECT_STRIP_RE = re.compile(
    r"^(?:who (?:is|was|invented|discovered|created|wrote|painted|developed|formulated|proposed|improved|introduced|authored|captured)|"
    r"what (?:is|was|are|were|process do|molecule carries|protocol suite)|"
    r"when (?:did|was|is)|where (?:is|was)|which (?:state is|wild cat is|planet is|river|continent|mathematician|indian city is|city is)|"
    r"in which (?:indian )?city is|tell me (?:about|the))\s+(?:the\s+)?",
    re.IGNORECASE,
)
_SUBJECT_TAIL_RE = re.compile(
    r"\s+(?:located(?: in)?|famous for|on earth|in the solar system|in vacuum.*|today|end|right now)$",
    re.IGNORECASE,
)


def _extract_factoid_slots(raw: str) -> dict[str, str]:
    clean = raw.strip()
    for pat, prop_key in _WIKIDATA_PATTERNS:
        m = pat.search(clean)
        if m:
            subj = m.group(1).strip(" ?!.")
            # Trim trailing context words like "in 1922" for search clarity while keeping raw query.
            subj = re.sub(r"\s+in\s+\d{4}$", "", subj, flags=re.IGNORECASE).strip()
            if subj:
                return {"subject": subj, "wikidata_property": prop_key}

    subject = _SUBJECT_STRIP_RE.sub("", clean).strip(" ?!.")
    subject = _SUBJECT_TAIL_RE.sub("", subject).strip(" ?!.")
    # Trim trailing "mean"/"born" style leftovers cleanly.
    if subject.casefold().startswith("the "):
        subject = subject[4:]
    return {"subject": subject or clean.strip(" ?!.")}


def _extract_weather_slots(raw: str) -> dict[str, object]:
    low = raw.casefold()
    if "tomorrow" in low:
        day_offset = 1
    elif "weekend" in low:
        day_offset = 2
    else:
        day_offset = 0

    place = ""
    m = _WEATHER_PLACE_RE.search(raw.strip())
    if m:
        candidate = m.group(1).strip(" ?!.")
        # Avoid capturing year numbers like "in the year 2099"
        if not re.match(r"^(?:the\s+)?year\b", candidate, re.IGNORECASE):
            place = candidate
    return {"place": place, "day_offset": day_offset}


def understand(
    norm: NormalisedInput,
    lang: LanguageInfo,
    session: SessionState,
) -> SemanticFrame:
    if norm.is_empty:
        return SemanticFrame(intent="empty", confidence=1.0)
    if norm.is_too_long:
        return SemanticFrame(
            intent="too_long",
            constraint={"word_count": norm.word_count},
            confidence=1.0,
        )

    text = norm.cleaned

    if _REPAIR_RE.search(text):
        return SemanticFrame(intent="repair", target=norm.raw.strip(), confidence=0.90)
    if _GREETING_RE.match(text):
        return SemanticFrame(intent="greeting", confidence=0.95)
    if _WHO_ARE_YOU_RE.search(text):
        return SemanticFrame(intent="who_are_you", confidence=0.95)
    if _THANKS_RE.match(text):
        return SemanticFrame(intent="thanks", confidence=0.95)
    if _GOODBYE_RE.match(text):
        return SemanticFrame(intent="goodbye", confidence=0.95)

    # Explicit-only profile writes (build-plan §10: never infer and store).
    name_match = _SET_NAME_RE.search(norm.raw.strip())
    if name_match:
        return SemanticFrame(
            intent="profile_set",
            target="name",
            constraint={"value": name_match.group(1).strip(" .,!?")},
            confidence=0.92,
        )
    city_match = _SET_CITY_RE.search(norm.raw.strip())
    if city_match:
        return SemanticFrame(
            intent="profile_set",
            target="city",
            constraint={"value": city_match.group(1).strip(" .,!?")},
            confidence=0.92,
        )

    if _WHO_AM_I_RE.search(text):
        return SemanticFrame(intent="memory_who_am_i", confidence=0.92)
    if _KNOW_ABOUT_ME_RE.search(text):
        return SemanticFrame(intent="memory_profile_dump", confidence=0.92)
    if _YOU_SAID_RE.search(text):
        return SemanticFrame(intent="memory_history", constraint={"mode": "you_said"}, confidence=0.90)
    if _I_SAID_RE.search(text):
        return SemanticFrame(intent="memory_history", constraint={"mode": "i_said"}, confidence=0.90)
    if _TALK_ABOUT_RE.search(text):
        return SemanticFrame(intent="memory_history", constraint={"mode": "summary"}, confidence=0.88)

    if _TIME_RE.search(text):
        return SemanticFrame(intent="local_time", confidence=0.95)
    if _DATE_RE.search(text):
        return SemanticFrame(intent="local_date", confidence=0.95)

    if not lang.supported and not lang.mixed:
        return SemanticFrame(
            intent="unsupported_language",
            target=norm.raw.strip(),
            constraint={"language": lang.language, "script": lang.script},
            confidence=lang.confidence,
        )

    if _AMBIGUOUS_IT_RE.match(text) and not session.last_entities:
        return SemanticFrame(
            intent="ambiguous",
            target=text,
            constraint={"missing_referent": "it"},
            confidence=0.80,
        )

    if _WEATHER_RE.search(text):
        slots = _extract_weather_slots(norm.raw)
        return SemanticFrame(
            intent="live_data",
            target=norm.raw.strip(),
            constraint=slots,
            entities=[str(slots["place"])] if slots.get("place") else [],
            confidence=0.82,
        )
    if _PLACE_RE.search(text):
        return SemanticFrame(intent="place", target=norm.raw.strip(), confidence=0.78)
    if _COMPUTE_RE.search(text):
        return SemanticFrame(intent="computation", target=norm.raw.strip(), confidence=0.80)
    if _DEFINE_RE.search(text):
        return SemanticFrame(intent="definition", target=norm.raw.strip(), confidence=0.82)
    if _COMPARE_RE.search(text):
        return SemanticFrame(intent="comparison", target=norm.raw.strip(), confidence=0.78)
    if _CREATIVE_RE.search(text):
        return SemanticFrame(intent="creative", target=norm.raw.strip(), confidence=0.78)
    if _PROCEDURAL_RE.search(text):
        return SemanticFrame(intent="procedural", target=norm.raw.strip(), confidence=0.75)
    if _FACTOID_RE.search(text):
        slots = _extract_factoid_slots(norm.raw)
        return SemanticFrame(
            intent="factoid",
            target=norm.raw.strip(),
            constraint=slots,
            entities=[slots["subject"]] if slots.get("subject") else [],
            confidence=0.72,
        )

    return SemanticFrame(intent="unknown", target=norm.raw.strip(), confidence=0.25)
