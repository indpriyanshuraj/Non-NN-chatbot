"""Stage 4: Routing table mapping semantic frames to question classes and sources (§8.4)."""

from __future__ import annotations

from dataclasses import dataclass

from assistant.types import SemanticFrame


@dataclass(frozen=True)
class RouteDecision:
    question_class: str
    default_sources: tuple[str, ...]
    confidence: float


_ROUTE_MAP: dict[str, tuple[str, tuple[str, ...]]] = {
    "empty": ("ambiguous", ("local",)),
    "too_long": ("ambiguous", ("local_textrank",)),
    "greeting": ("social", ("template",)),
    "who_are_you": ("social", ("persona",)),
    "thanks": ("social", ("template",)),
    "goodbye": ("social", ("template",)),
    "smalltalk": ("social", ("template",)),
    "repair": ("social", ("dialogue_state",)),
    "how_are_you": ("social", ("template",)),
    "identity": ("social", ("template",)),
    "help": ("social", ("template",)),
    "ack": ("social", ("template",)),
    "sorry": ("social", ("template",)),
    "profile_set": ("memory", ("session_store",)),
    "memory_who_am_i": ("memory", ("session_store",)),
    "memory_attr_get": ("memory", ("session_store",)),
    "memory_profile_dump": ("memory", ("session_store",)),
    "memory_history": ("memory", ("session_store",)),
    "memory_city": ("memory", ("session_store",)),
    "memory_remember": ("memory", ("session_store",)),
    "var_list": ("memory", ("session_store",)),
    "var_clear": ("memory", ("session_store",)),
    "var_forget": ("memory", ("session_store",)),
    "local_time": ("live_data", ("local_clock",)),
    "local_date": ("live_data", ("local_clock",)),
    "local_datetime": ("live_data", ("local_clock",)),
    "summarize_inline": ("memory", ("local_textrank",)),
    "summarize_last": ("memory", ("local_textrank",)),
    "unsupported_language": ("unknown", ("language_guard",)),
    "abstain_honest": ("unknown", ("safety_guard",)),
    "contradictory_constraints": ("ambiguous", ("ask_user",)),
    "ambiguous": ("ambiguous", ("ask_user",)),
    "factoid": ("factoid", ("wikipedia", "wikidata")),
    "definition": ("definition", ("wiktionary", "wordnet")),
    "live_data": ("live_data", ("open_meteo",)),
    "news": ("live_data", ("rss",)),
    "keyless": ("live_data", ("keyless",)),
    "joke": ("fun", ("joke_api",)),
    "text_tool": ("tools", ("local_text_tools",)),
    "place": ("place", ("nominatim", "osrm")),
    "computation": ("computation", ("sympy",)),
    "comparison": ("comparison", ("wikipedia", "template")),
    "suggest": ("suggest", ("ideas", "wikipedia")),
    "pragmatic": ("pragmatic", ("pragmatic_layer",)),
    "creative": ("creative", ("grammar", "cmudict")),
    "composition": ("creative", ("wikipedia", "composition_studio")),
    "procedural": ("procedural", ("wikipedia",)),
    "unknown": ("unknown", ("none",)),
}


def route(frame: SemanticFrame) -> RouteDecision:
    qclass, sources = _ROUTE_MAP.get(frame.intent, ("unknown", ("none",)))
    return RouteDecision(
        question_class=qclass,
        default_sources=sources,
        confidence=frame.confidence,
    )
