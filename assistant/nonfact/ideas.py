"""Curated idea banks for open-ended "suggest me something" questions.

The assistant has no language model, so an open request like "give me ideas for a
school project" is answered from a small, hand-written bank per domain, and then
widened with live topics (Wikipedia search / the keyless catalogue) when the
question names a subject.
"""

from __future__ import annotations

import re

IDEAS: dict[str, list[str]] = {
    "school project": [
        "A working model of the water cycle in a shoebox with a heat lamp and ice",
        "A solar cooker made from a cardboard box and aluminium foil, with a thermometer log",
        "A pH test strip chart for household liquids (lemon, soap, milk, tea)",
        "A simple seismograph: a cup, a pen and a swinging weight over paper",
        "A circuit that switches on an LED when it gets dark (LDR + transistor)",
        "A plant growth log comparing sunlight, shade and coloured light",
    ],
    "gift": [
        "A handwritten letter inside a photo album of shared memories",
        "A small potted plant with a care card written by hand",
        "A custom calendar with one photo per month",
        "A set of their favourite snacks in a reusable box",
        "A book from their favourite genre with a note on the first page",
        "A framed print of a place you both remember",
    ],
    "hobby": [
        "Sketching a daily object for ten minutes",
        "Solving one logic puzzle or chess problem a day",
        "Growing herbs on a windowsill and logging them",
        "Learning three chords on a ukulele",
        "Building a small Arduino or paper-circuit project",
        "Writing 200 words a day about anything",
    ],
    "trip": [
        "Pick one fort or museum in your city and read its history before going",
        "A day trip to the nearest hills or beach, leaving before sunrise",
        "Walk one old neighbourhood with a local food stop",
        "A train ride to the next district and back the same evening",
        "Visit a wildlife sanctuary in the early morning",
        "A weekend at a heritage stepwell or temple town nearby",
    ],
    "study": [
        "Rewrite each chapter as five questions and answer them from memory",
        "Teach the topic out loud to an empty chair, then check the gaps",
        "Make one page of diagrams per chapter instead of paragraphs",
        "Solve the last five years' papers under exam timing",
        "Use a 25-minute focus block with a two-minute recap after each",
        "Group the syllabus into must-know, good-to-know and optional",
    ],
    "food": [
        "A one-pot khichdi with seasonal vegetables",
        "Lemon rice with peanuts and curry leaves",
        "A paneer bhurji with roti",
        "Roasted chickpeas with chilli and lime",
        "A fruit chaat with chaat masala and lemon",
        "A simple tomato-pepper pasta",
    ],
    "writing": [
        "A 100-word story that starts with a door closing",
        "A letter to your ten-years-younger self",
        "A review of the last film or book you finished",
        "A scene told only in dialogue",
        "A description of your street at sunrise",
        "A list of ten things you would change about your school",
    ],
    "app": [
        "A daily habit tracker with streaks",
        "A flashcard quiz app with spaced repetition",
        "A small budgeting tracker with monthly charts",
        "A markdown note app with search",
        "A workout timer with sets and rests",
        "A local weather dashboard for your city",
    ],
    "reading": [
        "A short story collection by an Indian author",
        "A popular science book on a topic you asked about earlier",
        "A biography of a scientist or inventor",
        "A classic novel you have not read yet",
        "A book about a place you want to visit",
        "A non-fiction book on how things are made",
    ],
    "general": [
        "Learn one new thing for 20 minutes and write three lines about it",
        "Walk for 30 minutes without your phone",
        "Message someone you have not spoken to in a while",
        "Tidy one drawer or one folder on your computer",
        "Read one article you have saved for later",
        "Plan one small thing for the weekend",
    ],
}

_DOMAIN_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("school project", ("school project", "project", "science exhibition", "science fair", "model")),
    ("gift", ("gift", "present", "birthday")),
    ("hobby", ("hobby", "free time", "bored")),
    ("trip", ("trip", "travel", "visit", "weekend", "holiday", "vacation")),
    ("study", ("study", "exam", "revise", "revision", "learn for")),
    ("food", ("food", "dinner", "lunch", "breakfast", "recipe", "snack", "cook")),
    ("writing", ("write", "story", "essay", "poem", "article", "blog")),
    ("app", ("app", "project idea", "side project", "website")),
    ("reading", ("book", "read", "novel", "author")),
)


def detect_domain(text: str) -> str:
    """Which idea bank fits the request; 'general' when nothing matches."""
    low = text.casefold()
    for domain, hints in _DOMAIN_HINTS:
        for hint in hints:
            if hint in low:
                return domain
    return "general"


_TOPIC_RE = re.compile(
    r"\b(?:about|on|for|regarding|around)\s+(.+?)(?:\s+(?:in detail|please|pls))?[?.!]*$",
    re.IGNORECASE,
)


def extract_topic(text: str) -> str:
    """The subject after 'about/on/for', if the question names one."""
    m = _TOPIC_RE.search(text.strip())
    if not m:
        return ""
    topic = m.group(1).strip(" ?!.")
    if len(topic.split()) > 6 or len(topic) < 3:
        return ""
    return topic


def ideas_for(text: str, *, limit: int = 5) -> tuple[str, list[str]]:
    """Return (domain, ideas) for an open-ended suggestion request."""
    domain = detect_domain(text)
    return domain, list(IDEAS.get(domain, IDEAS["general"]))[:limit]
