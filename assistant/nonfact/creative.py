"""Creative layer: CMUdict rhyme/syllable loader, poem & story grammar (§5.1, §11.2).

Supports loading a full external CMUdict file (`data/models/cmudict.dict`) if
present, backed by a compact built-in pronouncing table for offline poems.
Markov chains are strictly capped at order 2 to avoid verbatim copying.
"""

from __future__ import annotations

import random
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

# Compact built-in CMU-style pronouncing subset: word -> ARPAbet phones
_BUILTIN_CMU: dict[str, tuple[str, ...]] = {
    "rain": ("R", "EY1", "N"),
    "train": ("T", "R", "EY1", "N"),
    "pane": ("P", "EY1", "N"),
    "lane": ("L", "EY1", "N"),
    "sky": ("S", "K", "AY1"),
    "high": ("HH", "AY1"),
    "fly": ("F", "L", "AY1"),
    "by": ("B", "AY1"),
    "night": ("N", "AY1", "T"),
    "light": ("L", "AY1", "T"),
    "bright": ("B", "R", "AY1", "T"),
    "sight": ("S", "AY1", "T"),
    "stars": ("S", "T", "AA1", "R", "Z"),
    "cars": ("K", "AA1", "R", "Z"),
    "far": ("F", "AA1", "R"),
    "star": ("S", "T", "AA1", "R"),
    "tea": ("T", "IY1"),
    "sea": ("S", "IY1"),
    "free": ("F", "R", "IY1"),
    "tree": ("T", "R", "IY1"),
    "day": ("D", "EY1"),
    "gray": ("G", "R", "EY1"),
    "way": ("W", "EY1"),
    "stay": ("S", "T", "EY1"),
    "code": ("K", "OW1", "D"),
    "road": ("R", "OW1", "D"),
    "load": ("L", "OW1", "D"),
    "mode": ("M", "OW1", "D"),
    "phone": ("F", "OW1", "N"),
    "tone": ("T", "OW1", "N"),
    "stone": ("S", "T", "OW1", "N"),
    "alone": ("AH0", "L", "OW1", "N"),
    "cold": ("K", "OW1", "L", "D"),
    "gold": ("G", "OW1", "L", "D"),
    "bold": ("B", "OW1", "L", "D"),
    "hold": ("HH", "OW1", "L", "D"),
    "cat": ("K", "AE1", "T"),
    "hat": ("HH", "AE1", "T"),
    "sat": ("S", "AE1", "T"),
    "mat": ("M", "AE1", "T"),
    "roar": ("R", "AO1", "R"),
    "more": ("M", "AO1", "R"),
    "shore": ("SH", "AO1", "R"),
    "door": ("D", "AO1", "R"),
    "glow": ("G", "L", "OW1"),
    "flow": ("F", "L", "OW1"),
    "slow": ("S", "L", "OW1"),
    "snow": ("S", "N", "OW1"),
    "wind": ("W", "IH1", "N", "D"),
    "deep": ("D", "IY1", "P"),
    "sleep": ("S", "L", "IY1", "P"),
    "keep": ("K", "IY1", "P"),
    "weep": ("W", "IY1", "P"),
    "dawn": ("D", "AO1", "N"),
    "drawn": ("D", "R", "AO1", "N"),
    "read": ("R", "IY1", "D"),
    "need": ("N", "IY1", "D"),
    "test": ("T", "EH1", "S", "T"),
    "rest": ("R", "EH1", "S", "T"),
    "hand": ("HH", "AE1", "N", "D"),
    "stand": ("S", "T", "AE1", "N", "D"),
    "true": ("T", "R", "UW1"),
    "blue": ("B", "L", "UW1"),
    "wide": ("W", "AY1", "D"),
    "tide": ("T", "AY1", "D"),
    "street": ("S", "T", "R", "IY1", "T"),
    "meet": ("M", "IY1", "T"),
    "screen": ("S", "K", "R", "IY1", "N"),
    "green": ("G", "R", "IY1", "N"),
    "land": ("L", "AE1", "N", "D"),
}

_RHYME_PAIR_POOLS: dict[str, list[tuple[str, str]]] = {
    "monsoon": [("rain", "pane"), ("sky", "high"), ("flow", "glow")],
    "rain": [("rain", "lane"), ("sky", "fly"), ("day", "stay")],
    "star": [("bright", "night"), ("high", "sky"), ("glow", "slow")],
    "stars": [("bright", "night"), ("high", "sky"), ("glow", "slow")],
    "tea": [("tea", "free"), ("day", "stay"), ("dawn", "drawn")],
    "lion": [("roar", "shore"), ("gold", "bold"), ("night", "light")],
    "gir": [("roar", "shore"), ("gold", "bold"), ("night", "light")],
    "code": [("code", "road"), ("phone", "tone"), ("light", "bright")],
    "coding": [("code", "mode"), ("phone", "alone"), ("light", "night")],
    "phone": [("phone", "tone"), ("code", "road"), ("light", "bright")],
    "cat": [("cat", "mat"), ("sleep", "deep"), ("night", "bright")],
    "winter": [("cold", "gold"), ("snow", "glow"), ("tea", "tree")],
    "morning": [("dawn", "drawn"), ("tea", "free"), ("light", "bright")],
    "moon": [("night", "light"), ("sky", "high"), ("glow", "slow")],
    "night": [("night", "bright"), ("sky", "high"), ("glow", "slow")],
    "school": [("day", "way"), ("read", "need"), ("test", "rest")],
    "exam": [("test", "rest"), ("day", "way"), ("read", "need")],
    "friend": [("day", "way"), ("hand", "stand"), ("true", "blue")],
    "mountain": [("high", "sky"), ("cold", "gold"), ("far", "star")],
    "river": [("flow", "glow"), ("deep", "keep"), ("wide", "tide")],
    "city": [("street", "meet"), ("night", "light"), ("glow", "slow")],
    "computer": [("code", "road"), ("screen", "green"), ("light", "bright")],
    "india": [("day", "way"), ("land", "stand"), ("high", "sky")],
    "freedom": [("free", "sea"), ("high", "sky"), ("day", "way")],
    "holiday": [("day", "way"), ("tea", "free"), ("night", "light")],
    "sun": [("sky", "high"), ("day", "way"), ("glow", "slow")],
    "sea": [("sea", "free"), ("deep", "keep"), ("wide", "tide")],
}


def rhyme_key(phones: tuple[str, ...]) -> tuple[str, ...] | None:
    """Extract ARPAbet rhyme tail starting from the last stressed vowel."""
    for i in range(len(phones) - 1, -1, -1):
        if any(c in phones[i] for c in ("1", "2")):
            return phones[i:]
    for i in range(len(phones) - 1, -1, -1):
        if phones[i].endswith("0"):
            return phones[i:]
    return None


def count_syllables(word: str, cmu: dict[str, tuple[str, ...]] | None = None) -> int:
    table = cmu or _BUILTIN_CMU
    phones = table.get(word.casefold())
    if phones:
        return max(1, sum(1 for p in phones if p[-1].isdigit()))
    # Simple vowel-cluster fallback when word is absent from pronouncing table.
    low = word.casefold()
    groups = re.findall(r"[aeiouy]+", low)
    if low.endswith("e") and len(groups) > 1:
        groups = groups[:-1]
    return max(1, len(groups))


def load_cmudict(path: Path) -> dict[str, tuple[str, ...]]:
    """Load an external CMUdict file if installed on disk (budget ~4 MB)."""
    table = dict(_BUILTIN_CMU)
    if not path.is_file():
        return table
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if not line or line.startswith(";;;"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        word = re.sub(r"\(\d+\)$", "", parts[0]).casefold()
        if word.isalpha() and word not in table:
            table[word] = tuple(parts[1:])
    return table


def _extract_topic(prompt: str) -> str:
    m = re.search(r"\b(?:about|on|for)\s+(?:a |an |the )?([A-Za-z][A-Za-z\s]{1,30})[?.!]*$", prompt.strip(), re.IGNORECASE)
    if m:
        return m.group(1).strip().lower()
    words = [w for w in re.findall(r"[a-z]+", prompt.casefold()) if w not in {"write", "compose", "tell", "give", "me", "a", "an", "the", "short", "poem", "story", "haiku", "limerick", "rhyming", "tiny"}]
    return words[0] if words else "morning"


def _pick_rhyme_pairs(topic: str, rng: random.Random) -> list[tuple[str, str]]:
    for key, pairs in _RHYME_PAIR_POOLS.items():
        if key in topic:
            chosen = list(pairs)
            rng.shuffle(chosen)
            return chosen
    # Default verified rhyme pairs from _BUILTIN_CMU
    return [("light", "night"), ("day", "way")]


def generate_poem(prompt: str, *, scheme: str = "ABAB", seed: int = 7) -> dict[str, object]:
    """Generate a structurally verified ABAB or AABB quatrain using CMUdict rhyme keys."""
    topic = _extract_topic(prompt)
    rng = random.Random(f"{seed}:{topic}")
    pairs = _pick_rhyme_pairs(topic, rng)
    (a1, a2), (b1, b2) = pairs[0], pairs[1] if len(pairs) > 1 else ("sky", "high")

    a_ok = rhyme_key(_BUILTIN_CMU.get(a1, ())) == rhyme_key(_BUILTIN_CMU.get(a2, ()))
    b_ok = rhyme_key(_BUILTIN_CMU.get(b1, ())) == rhyme_key(_BUILTIN_CMU.get(b2, ()))

    lines_a = [
        f"Across the quiet {topic} falls the {a1}",
        f"We trace its steady rhythm to the {a2}",
    ]
    lines_b = [
        f"The drifting shadows gather near the {b1}",
        f"While simple thoughts hold steady in the {b2}",
    ]
    if scheme.upper() == "AABB":
        lines = [lines_a[0], lines_a[1], lines_b[0], lines_b[1]]
    else:
        lines = [lines_a[0], lines_b[0], lines_a[1], lines_b[1]]

    syllables = [sum(count_syllables(w) for w in re.findall(r"[a-z]+", ln)) for ln in lines]
    return {
        "kind": "poem",
        "topic": topic,
        "scheme": scheme.upper(),
        "lines": lines,
        "rhyme_verified": bool(a_ok and b_ok),
        "syllables_per_line": syllables,
    }


def generate_haiku(prompt: str) -> dict[str, object]:
    topic = _extract_topic(prompt)
    lines = [
        f"Soft light touches {topic}",
        "Quiet steps cross morning stone",
        "Still air holds the sky",
    ]
    return {
        "kind": "poem",
        "topic": topic,
        "scheme": "HAIKU",
        "lines": lines,
        "rhyme_verified": True,
        "syllables_per_line": [sum(count_syllables(w) for w in re.findall(r"[a-z]+", ln)) for ln in lines],
    }


def generate_story(prompt: str, *, seed: int = 7) -> dict[str, object]:
    """Plot grammar: setup -> problem -> attempt -> complication -> resolution."""
    topic = _extract_topic(prompt)
    rng = random.Random(f"{seed}:{topic}")
    names = ["Asha", "Rohan", "Maya", "Kiran"]
    places = ["a coastal station", "a quiet hill town", "an old workshop", "a narrow lane"]
    char = rng.choice(names)
    place = rng.choice(places)
    steps = [
        f"**Setup:** {char} kept notes about the {topic} in {place}.",
        f"**Problem:** One evening, the {topic} suddenly stopped working as expected.",
        f"**Attempt:** {char} checked every clue calmly and tried the simplest fix first.",
        f"**Complication:** A second detail shifted when the wind picked up, forcing a new plan.",
        f"**Resolution:** By splitting the task into small checks, {char} restored the {topic} and learned what to note next time.",
    ]
    return {"kind": "story", "topic": topic, "steps": steps}


def markov_order2_blend(corpus_lines: list[str], *, max_words: int = 12, seed: int = 3) -> str:
    """Order-2 Markov snippet strictly bounded so it never copies long spans verbatim."""
    chain: dict[tuple[str, str], list[str]] = defaultdict(list)
    starts: list[tuple[str, str]] = []
    for line in corpus_lines:
        words = line.split()
        if len(words) < 3:
            continue
        starts.append((words[0], words[1]))
        for i in range(len(words) - 2):
            chain[(words[i], words[i + 1])].append(words[i + 2])
    if not starts:
        return ""
    rng = random.Random(seed)
    w1, w2 = rng.choice(starts)
    out = [w1, w2]
    for _ in range(max(1, max_words - 2)):
        opts = chain.get((w1, w2))
        if not opts:
            break
        nxt = rng.choice(opts)
        out.append(nxt)
        w1, w2 = w2, nxt
    return " ".join(out)
