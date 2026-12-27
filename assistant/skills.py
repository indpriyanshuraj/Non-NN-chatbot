"""Capability catalogue surfaced at /api/skills and in the UI (build-plan §8.4).

One entry per route class the pipeline can handle, plus the session-level
capabilities (files, memory). The UI renders this as the Skills panel and the
`/` command popup so the catalogue can never drift from the router.
"""

from __future__ import annotations

SKILLS: list[dict[str, object]] = [
    {
        "name": "factoid",
        "title": "Fact lookup",
        "route_class": "factoid",
        "description": "Answers who/what/when/where questions from Wikipedia and Wikidata.",
        "example": "Who invented the telephone?",
        "sources": ["wikipedia", "wikidata"],
    },
    {
        "name": "definition",
        "title": "Word meaning",
        "route_class": "definition",
        "description": "Looks up a word in Wiktionary, then the local WordNet subset.",
        "example": "Define pernicious",
        "sources": ["wiktionary", "wordnet"],
    },
    {
        "name": "live_data",
        "title": "Weather and local clock",
        "route_class": "live_data",
        "description": "Current weather and forecast from Open-Meteo, plus device time and date.",
        "example": "Weather in Junagadh tomorrow",
        "sources": ["open_meteo", "local_clock"],
    },
    {
        "name": "place",
        "title": "Places and routes",
        "route_class": "place",
        "description": "Geocodes a place and returns driving distance and time.",
        "example": "How far is Gir from Junagadh?",
        "sources": ["nominatim", "osrm"],
    },
    {
        "name": "computation",
        "title": "Maths and units",
        "route_class": "computation",
        "description": "Arithmetic, percentages and unit conversion with SymPy, recomputed for verification.",
        "example": "18% of 2,400",
        "sources": ["sympy"],
    },
    {
        "name": "comparison",
        "title": "Side-by-side comparison",
        "route_class": "comparison",
        "description": "Retrieves both items and answers them side by side.",
        "example": "Compare Samsung and Pixel",
        "sources": ["wikipedia", "template"],
    },
    {
        "name": "memory",
        "title": "Session memory",
        "route_class": "memory",
        "description": "Stores facts you state explicitly and recalls them, plus a TextRank summary of the chat.",
        "example": "What did we talk about?",
        "sources": ["session_store"],
    },
    {
        "name": "pragmatic",
        "title": "Tone and effort reading",
        "route_class": "pragmatic",
        "description": "Reads sentiment, sarcasm cues and effort-vs-result disproportion from a lexicon.",
        "example": "Three hours fixing, five minutes to break.",
        "sources": ["pragmatic_layer"],
    },
    {
        "name": "creative",
        "title": "Poems and stories",
        "route_class": "creative",
        "description": "Writes a rhyme-verified poem or a plot-grammar story on a topic.",
        "example": "Write a poem about the moon",
        "sources": ["grammar", "cmudict"],
    },
    {
        "name": "files",
        "title": "Attached files",
        "route_class": "files",
        "description": "Upload text, code or .docx files per session and reference them with @filename.",
        "example": "@notes.md summarize",
        "sources": ["session_files", "fts5"],
    },
    {
        "name": "social",
        "title": "Small talk",
        "route_class": "social",
        "description": "Greetings, thanks, identity, help and repair turns.",
        "example": "How are you?",
        "sources": ["template"],
    },
]


def skill_names() -> list[str]:
    return [str(s["name"]) for s in SKILLS]
