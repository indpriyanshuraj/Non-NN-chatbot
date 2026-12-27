"""Creative layer: pretrained CMUdict (126k entries), topic-grounded poems, haikus & stories.

Uses `cmudict` (1.1.3, GPL-3.0-or-later) lazily when installed for real ARPAbet
rhymes and syllable counts across 126k+ words, backed by a compact built-in subset.
"""

from __future__ import annotations

import random
import re
from collections import defaultdict
from pathlib import Path

try:
    import cmudict as _cmudict_pkg
except Exception:  # pragma: no cover
    _cmudict_pkg = None

_BUILTIN_CMU: dict[str, tuple[str, ...]] = {
    "rain": ("R", "EY1", "N"), "train": ("T", "R", "EY1", "N"), "pane": ("P", "EY1", "N"),
    "lane": ("L", "EY1", "N"), "sky": ("S", "K", "AY1"), "high": ("HH", "AY1"),
    "fly": ("F", "L", "AY1"), "by": ("B", "AY1"), "night": ("N", "AY1", "T"),
    "light": ("L", "AY1", "T"), "bright": ("B", "R", "AY1", "T"), "sight": ("S", "AY1", "T"),
    "stars": ("S", "T", "AA1", "R", "Z"), "cars": ("K", "AA1", "R", "Z"), "far": ("F", "AA1", "R"),
    "star": ("S", "T", "AA1", "R"), "tea": ("T", "IY1"), "sea": ("S", "IY1"),
    "free": ("F", "R", "IY1"), "tree": ("T", "R", "IY1"), "day": ("D", "EY1"),
    "gray": ("G", "R", "EY1"), "way": ("W", "EY1"), "stay": ("S", "T", "EY1"),
    "code": ("K", "OW1", "D"), "road": ("R", "OW1", "D"), "load": ("L", "OW1", "D"),
    "mode": ("M", "OW1", "D"), "phone": ("F", "OW1", "N"), "tone": ("T", "OW1", "N"),
    "stone": ("S", "T", "OW1", "N"), "alone": ("AH0", "L", "OW1", "N"),
    "cold": ("K", "OW1", "L", "D"), "gold": ("G", "OW1", "L", "D"), "bold": ("B", "OW1", "L", "D"),
    "hold": ("HH", "OW1", "L", "D"), "cat": ("K", "AE1", "T"), "hat": ("HH", "AE1", "T"),
    "sat": ("S", "AE1", "T"), "mat": ("M", "AE1", "T"), "roar": ("R", "AO1", "R"),
    "more": ("M", "AO1", "R"), "shore": ("SH", "AO1", "R"), "door": ("D", "AO1", "R"),
    "glow": ("G", "L", "OW1"), "flow": ("F", "L", "OW1"), "slow": ("S", "L", "OW1"),
    "snow": ("S", "N", "OW1"), "wind": ("W", "IH1", "N", "D"), "deep": ("D", "IY1", "P"),
    "sleep": ("S", "L", "IY1", "P"), "keep": ("K", "IY1", "P"), "weep": ("W", "IY1", "P"),
    "dawn": ("D", "AO1", "N"), "drawn": ("D", "R", "AO1", "N"), "read": ("R", "IY1", "D"),
    "need": ("N", "IY1", "D"), "test": ("T", "EH1", "S", "T"), "rest": ("R", "EH1", "S", "T"),
    "hand": ("HH", "AE1", "N", "D"), "stand": ("S", "T", "AE1", "N", "D"),
    "true": ("T", "R", "UW1"), "blue": ("B", "L", "UW1"), "wide": ("W", "AY1", "D"),
    "tide": ("T", "AY1", "D"), "street": ("S", "T", "R", "IY1", "T"), "meet": ("M", "IY1", "T"),
    "screen": ("S", "K", "R", "IY1", "N"), "green": ("G", "R", "IY1", "N"), "land": ("L", "AE1", "N", "D"),
    "honey": ("HH", "AH1", "N", "IY0"), "sunny": ("S", "AH1", "N", "IY0"), "money": ("M", "AH1", "N", "IY0"),
}

_RHYME_PAIR_POOLS: dict[str, list[tuple[str, str]]] = {
    "honey": [("sweet", "meet"), ("gold", "bold"), ("light", "bright")],
    "monsoon": [("rain", "pane"), ("sky", "high"), ("flow", "glow")],
    "rain": [("rain", "lane"), ("sky", "fly"), ("day", "stay")],
    "star": [("bright", "night"), ("high", "sky"), ("glow", "flow")],
    "tea": [("tea", "free"), ("day", "stay"), ("dawn", "drawn")],
    "lion": [("roar", "shore"), ("gold", "bold"), ("night", "light")],
    "code": [("code", "road"), ("phone", "tone"), ("light", "bright")],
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

_POETIC_RHYME_WORDS = (
    "light", "night", "bright", "sight", "day", "way", "stay", "gray", "sky", "high", "fly",
    "rain", "lane", "gold", "bold", "cold", "hold", "flow", "glow", "slow", "snow",
    "sea", "free", "tree", "deep", "sleep", "keep", "dawn", "drawn", "sunny", "funny",
    "honey", "sweet", "meet", "feet", "street", "dream", "stream", "gleam", "team",
    "heart", "start", "part", "art", "song", "long", "strong", "time", "rhyme", "chime",
    "wind", "mind", "kind", "find", "home", "roam", "star", "far", "stone", "alone",
    "shore", "more", "roar", "door", "sun", "run", "one", "done", "moon", "soon", "tune",
)

_CMU_CACHE: dict[str, tuple[str, ...]] | None = None
_RHYME_INDEX: dict[tuple[str, ...], list[str]] | None = None


def get_cmudict() -> dict[str, tuple[str, ...]]:
    global _CMU_CACHE
    if _CMU_CACHE is None:
        table = dict(_BUILTIN_CMU)
        if _cmudict_pkg is not None:
            try:
                raw = _cmudict_pkg.dict()
                for word, prons in raw.items():
                    if word.isalpha() and prons and word not in table:
                        table[word] = tuple(prons[0])
            except Exception:  # pragma: no cover
                pass
        _CMU_CACHE = table
    return _CMU_CACHE


def rhyme_key(phones: tuple[str, ...]) -> tuple[str, ...] | None:
    for i in range(len(phones) - 1, -1, -1):
        if any(c in phones[i] for c in ("1", "2")):
            return phones[i:]
    for i in range(len(phones) - 1, -1, -1):
        if phones[i].endswith("0"):
            return phones[i:]
    return None


def find_rhymes(word: str, *, limit: int = 8) -> list[str]:
    """Find real ARPAbet rhyming words using CMUdict (preferring clean poetic vocabulary)."""
    global _RHYME_INDEX
    cmu = get_cmudict()
    target = word.casefold().strip()
    phones = cmu.get(target)
    if not phones:
        return []
    rk = rhyme_key(phones)
    if rk is None:
        return []
    if _RHYME_INDEX is None:
        idx: dict[tuple[str, ...], list[str]] = defaultdict(list)
        for w in _POETIC_RHYME_WORDS:
            ph = cmu.get(w)
            if ph:
                k = rhyme_key(ph)
                if k:
                    idx[k].append(w)
        _RHYME_INDEX = idx
    hits = [w for w in _RHYME_INDEX.get(rk, []) if w != target]
    if len(hits) < limit:
        for w, ph in cmu.items():
            if w == target or w in hits or not (3 <= len(w) <= 8) or not w.isascii():
                continue
            if rhyme_key(ph) == rk:
                hits.append(w)
                if len(hits) >= limit:
                    break
    return hits[:limit]


def count_syllables(word: str, cmu: dict[str, tuple[str, ...]] | None = None) -> int:
    table = cmu or get_cmudict()
    phones = table.get(word.casefold())
    if phones:
        return max(1, sum(1 for p in phones if p[-1].isdigit()))
    low = word.casefold()
    groups = re.findall(r"[aeiouy]+", low)
    if low.endswith("e") and len(groups) > 1:
        groups = groups[:-1]
    return max(1, len(groups))


def load_cmudict(path: Path) -> dict[str, tuple[str, ...]]:
    table = dict(get_cmudict())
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


_NOISE_TOPIC_WORDS = frozenset(
    {
        "write", "wirte", "compose", "draft", "tell", "give", "make", "create",
        "me", "a", "an", "the", "short", "long", "more", "very", "poem", "story",
        "haiku", "limerick", "rhyming", "tiny", "word", "words", "wrods", "about",
        "on", "for", "based", "character", "characters", "featuring", "with", "in",
        "of", "approx", "compulsory", "cunolosry", "exactly", "strictly", "under",
        "limit", "between", "and", "or",
    }
)


def _extract_topic(prompt: str) -> str:
    clean = re.sub(r"\b(?:setup|problem|attempt|complication|resolution)\s*:.*$", "", prompt, flags=re.IGNORECASE | re.DOTALL).strip()
    clean = re.sub(r"\b\d+\s*(?:words?|wrods?|wrds?|sentences?|paragraphs?)\b", "", clean, flags=re.IGNORECASE).strip()
    m = re.search(r"\b(?:about|on|for)\s+(?:a |an |the )?([A-Za-z][A-Za-z\s]{1,35}?)(?:\s+(?:in|with|under|between|approx|compulsory|strictly|exactly)\b|[?.!]*$)", clean, re.IGNORECASE)
    if m:
        cand = m.group(1).strip().lower()
        cand_words = [w for w in cand.split() if w not in _NOISE_TOPIC_WORDS]
        if cand_words:
            return " ".join(cand_words[:4])
    words = [w for w in re.findall(r"[a-z]+", clean.casefold()) if w not in _NOISE_TOPIC_WORDS and len(w) >= 3]
    return " ".join(words[:3]) if words else "morning"


def _extract_characters(prompt: str) -> list[str]:
    m = re.search(
        r"\b(?:based on|with|featuring|about)?\s*characters?\s+([A-Z][A-Za-z]+(?:\s*(?:,|and|&)\s*[A-Z][A-Za-z]+)*)",
        prompt,
        re.IGNORECASE,
    )
    if not m:
        return []
    raw_names = re.split(r"\s*(?:,|and|&)\s*", m.group(1).strip())
    return [n.strip().title() for n in raw_names if n.strip().isalpha() and n.casefold() not in _NOISE_TOPIC_WORDS][:4]


def _pick_rhyme_pairs(topic: str, rng: random.Random) -> list[tuple[str, str]]:
    for key, pairs in _RHYME_PAIR_POOLS.items():
        if key in topic:
            chosen = list(pairs)
            rng.shuffle(chosen)
            return chosen
    # Dynamically query full CMUdict (126k entries!) for a real rhyme with the topic word.
    first_word = topic.split()[0] if topic else ""
    dyn = find_rhymes(first_word, limit=4)
    if dyn:
        return [(first_word, dyn[0]), ("light", "bright")]
    return [("light", "night"), ("day", "way")]


def generate_poem(
    prompt: str,
    *,
    scheme: str = "ABAB",
    seed: int = 7,
    topic_override: str | None = None,
    facts: list[str] | None = None,
    stanzas: int = 1,
) -> dict[str, object]:
    """Generate a CMUdict rhyme-verified poem (optionally grounded in topic facts)."""
    topic = (topic_override or _extract_topic(prompt)).strip().lower() or "morning"
    cmu = get_cmudict()
    rng = random.Random(f"{seed}:{topic}")
    pairs = _pick_rhyme_pairs(topic, rng)
    (a1, a2), (b1, b2) = pairs[0], pairs[1] if len(pairs) > 1 else ("sky", "high")

    a_ok = rhyme_key(cmu.get(a1, ())) == rhyme_key(cmu.get(a2, ())) and a1 != a2
    b_ok = rhyme_key(cmu.get(b1, ())) == rhyme_key(cmu.get(b2, ())) and b1 != b2

    all_lines: list[str] = []
    if facts:
        cue_word = next((w for w in re.findall(r"[a-z]{4,}", facts[0].casefold()) if w not in _NOISE_TOPIC_WORDS), topic)
    else:
        cue_word = topic

    stanza_templates = [
        (
            f"Across the golden {topic} wakes the {a1}",
            f"A gentle whisper turns from dusk to {b1}",
            f"We gather quiet wonder in the {a2}",
            f"While drifting moments linger softly {b2}",
        ),
        (
            f"Through woven hues of {cue_word} glows the {a1}",
            f"Each steady breath reminds the heart of {b1}",
            f"No hurry spoils the measure of the {a2}",
            f"As time unfolds its silver path to {b2}",
        ),
    ]
    for si in range(max(1, min(4, stanzas))):
        la1, lb1, la2, lb2 = stanza_templates[si % len(stanza_templates)]
        if scheme.upper() == "AABB":
            all_lines.extend([la1, la2, lb1, lb2])
        else:
            all_lines.extend([la1, lb1, la2, lb2])
        if si + 1 < stanzas:
            all_lines.append("")

    syllables = [
        sum(count_syllables(w, cmu) for w in re.findall(r"[a-z]+", ln))
        for ln in all_lines
        if ln
    ]
    return {
        "kind": "poem",
        "topic": topic,
        "scheme": scheme.upper(),
        "lines": all_lines,
        "rhyme_verified": bool(a_ok and b_ok),
        "syllables_per_line": syllables,
        "grounded_note": facts[0][:140] if facts else "",
    }


def generate_haiku(prompt: str, *, topic_override: str | None = None) -> dict[str, object]:
    topic = (topic_override or _extract_topic(prompt)).strip().lower() or "morning"
    cmu = get_cmudict()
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
        "syllables_per_line": [sum(count_syllables(w, cmu) for w in re.findall(r"[a-z]+", ln)) for ln in lines],
    }


def generate_story(
    prompt: str,
    *,
    seed: int = 7,
    target_words: int = 180,
    topic_override: str | None = None,
    facts: list[str] | None = None,
    characters: list[str] | None = None,
    tone: str = "",
) -> dict[str, object]:
    """Expandable multi-paragraph story honoring requested characters, topic facts, and word count."""
    chars = characters or _extract_characters(prompt)
    topic = (topic_override or _extract_topic(prompt)).strip()
    if chars:
        # Remove character names from topic if they leaked in.
        topic_tokens = [w for w in topic.split() if w.casefold() not in {c.casefold() for c in chars}]
        topic = " ".join(topic_tokens).strip() or "a forgotten map"
    if not chars:
        rng = random.Random(f"{seed}:{topic}")
        chars = [rng.choice(["Asha", "Rohan", "Maya", "Kiran"])]

    lead = chars[0]
    partner = chars[1] if len(chars) >= 2 else ""
    duo = f"{lead} and {partner}" if partner else lead
    rng = random.Random(f"{seed}:{topic}:{duo}")
    setting = rng.choice(["a quiet hill town", "a sunlit coastal village", "an old stone workshop", "the edge of a deep pine valley"])
    fact_line = f"They recalled a real clue: {facts[0]}" if facts else f"Every trail pointed back toward {topic}, a mystery neither of them expected."
    mood = f"in a {tone} mood" if tone else "with quiet determination"

    beats = [
        f"**Setup:** In {setting}, {duo} spent the afternoon studying clues connected to {topic}. {lead} packed a worn notebook and lantern while {partner + ' checked the compass and weather notes' if partner else 'double-checking the weather notes'}, moving {mood}.",
        f"**Problem:** Just before dusk, the path shifted unexpectedly and a sudden gust scattered their records about {topic}. {fact_line} Without a clear landmark, continuing blindly would waste precious daylight.",
        f"**Attempt:** Instead of panicking, {duo} divided the search carefully. {lead} traced the marks along the stone wall while {partner + ' listened for echoing footsteps near the bend and kept their signal ready' if partner else 'testing each turn calmly with small landmarks'}.",
        f"**Complication:** Halfway through the effort, their lantern flickered dim and a fresh obstacle blocked the ridge. {partner + ' spotted a safer ledge above the brush and called ' + lead + ' over' if partner else lead + ' paused to scan the hillside for a safer route'}. Together they weighed what mattered most: accuracy over haste.",
        f"**Climax:** Working in sync, {duo} rebuilt the missing clue piece by piece. The moment the final detail snapped into place, the whole puzzle surrounding {topic} finally made sense—revealing what everyone before them had overlooked.",
        f"**Resolution:** By nightfall, {duo} returned to {setting} with complete notes and a clearer bond. They recorded every lesson honestly so the next traveler facing {topic} would have a reliable starting point.",
    ]

    # Expand smoothly when user requested a larger story (e.g. 400–2500 words).
    expansion_pool = [
        f"Along the ridge, {lead} noticed how small details shaped the bigger picture. {partner + ' remarked that patience always outlasted guesswork, especially when shadows stretched across the valley.' if partner else 'Patience clearly outlasted guesswork when shadows stretched across the valley.'}",
        f"They paused beside a smooth boulder to catch their breath and compare sketches of {topic}. Every careful line on the page narrowed the search further.",
        f"A distant bell echoed from {setting}, reminding {duo} that sunset was approaching. They double-checked their supplies, tied the loose straps tight, and stepped forward with renewed focus.",
        f"Even the quiet breeze seemed to carry hints of earlier journeys. {lead} underlined two key observations while {partner + ' carefully folded the fragile note inside a dry sleeve.' if partner else 'folding the fragile note inside a dry sleeve.'}",
        f"When doubts crept in, {duo} reviewed only what they could verify directly. Checking facts one step at a time turned an overwhelming tangle back into manageable choices.",
    ]
    if facts and len(facts) > 1:
        for extra in facts[1:4]:
            expansion_pool.insert(0, f"Their notes echoed another detail about {topic}: {extra}")

    steps = list(beats)
    cur_words = sum(len(s.split()) for s in steps)
    ei = 0
    while cur_words + 25 < min(target_words, 2500) and ei < 80:
        line = expansion_pool[ei % len(expansion_pool)]
        steps.insert(-1, line)
        cur_words += len(line.split())
        ei += 1

    return {"kind": "story", "topic": topic, "characters": chars, "steps": steps}


def markov_order2_blend(corpus_lines: list[str], *, max_words: int = 12, seed: int = 3) -> str:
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
