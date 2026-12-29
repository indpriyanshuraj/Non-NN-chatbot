"""Creative layer: CMUdict (126k entries) + LM-ranked multi-archetype stories, poems & haikus.

Uses `cmudict` (1.1.3, GPL-3.0-or-later) lazily for real ARPAbet rhymes & syllable counts,
filtered by `pyspellchecker` word frequency so obscure surnames never leak into poems,
and pairs `story_library.py` (6 archetypes, 50+ unique fragments, PPM-D + Kneser-Ney
fluency ranker, anti-repetition memory, and tasteful Markdown highlighting).
"""

from __future__ import annotations

import random
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from assistant.nlp.spelling import get_spell_corrector
from assistant.nonfact.story_library import (
    ARCHETYPES,
    SCENE_FRAGMENTS,
    FluencyRanker,
    _bigrams,
    _content_tokens,
    char_pronouns,
    format_topic_phrase,
    highlight_prose_md,
    measure_creative_quality,
    pick_fresh_name,
)

_cmudict_pkg: Any = None
try:
    import cmudict as _cmudict_mod

    _cmudict_pkg = _cmudict_mod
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
    "book": ("B", "UH1", "K"), "look": ("L", "UH1", "K"), "still": ("S", "T", "IH1", "L"),
    "hill": ("HH", "IH1", "L"), "page": ("P", "EY1", "JH"), "sage": ("S", "EY1", "JH"),
}

_RHYME_PAIR_POOLS: dict[str, list[tuple[str, str]]] = {
    "honey": [("sweet", "meet"), ("gold", "bold"), ("light", "bright"), ("glow", "flow")],
    "monsoon": [("rain", "lane"), ("sky", "high"), ("flow", "glow"), ("shore", "more")],
    "rain": [("rain", "pane"), ("lane", "train"), ("sky", "fly"), ("gray", "stay")],
    "library": [("page", "sage"), ("book", "look"), ("still", "hill"), ("light", "night")],
    "book": [("page", "sage"), ("book", "look"), ("read", "need"), ("light", "bright")],
    "star": [("bright", "night"), ("high", "sky"), ("glow", "flow"), ("star", "far")],
    "snow": [("snow", "glow"), ("cold", "hold"), ("slow", "flow"), ("light", "night")],
    "tea": [("tea", "free"), ("day", "stay"), ("dawn", "drawn"), ("sweet", "meet")],
    "lion": [("roar", "shore"), ("gold", "bold"), ("night", "light"), ("land", "stand")],
    "code": [("code", "road"), ("phone", "tone"), ("light", "bright"), ("screen", "green")],
    "cat": [("cat", "mat"), ("sleep", "deep"), ("night", "bright"), ("soft", "aloft")],
    "winter": [("cold", "gold"), ("snow", "glow"), ("deep", "sleep"), ("keep", "sleep")],
    "morning": [("dawn", "drawn"), ("light", "bright"), ("day", "way"), ("sky", "high")],
    "ocean": [("sea", "free"), ("tide", "wide"), ("shore", "more"), ("blue", "true")],
    "sea": [("sea", "free"), ("tide", "wide"), ("shore", "roar"), ("blue", "true")],
}

_POETIC_RHYME_WORDS = (
    "light", "night", "bright", "sight", "day", "way", "stay", "gray", "sky", "high", "fly",
    "rain", "lane", "pane", "train", "gold", "bold", "cold", "hold", "flow", "glow", "slow", "snow",
    "sea", "free", "tree", "deep", "sleep", "keep", "dawn", "drawn", "sunny", "funny",
    "honey", "sweet", "meet", "feet", "street", "dream", "stream", "gleam", "team",
    "heart", "start", "part", "art", "song", "long", "strong", "time", "rhyme", "chime",
    "wind", "mind", "kind", "find", "home", "roam", "star", "far", "stone", "alone",
    "shore", "more", "roar", "door", "sun", "run", "one", "done", "moon", "soon", "tune",
    "book", "look", "page", "sage", "still", "hill", "read", "need", "wide", "tide",
    "blue", "true", "green", "screen", "hand", "stand", "land", "rest", "test", "warm", "calm",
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
    """Find real ARPAbet rhyming words, filtering obscure surnames via pyspellchecker frequency."""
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
        corrector = get_spell_corrector()
        for w, ph in cmu.items():
            if w == target or w in hits or not (3 <= len(w) <= 8) or not w.isascii():
                continue
            if rhyme_key(ph) == rk and corrector.is_common_word(w, min_count=4):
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
        "me", "a", "an", "the", "another", "fresh", "new", "different",
        "short", "long", "more", "very", "poem", "story", "haiku", "limerick",
        "rhyming", "tiny", "word", "words", "wrods", "stanza", "stanzas", "about",
        "on", "for", "based", "character", "characters", "featuring", "with", "in",
        "of", "approx", "compulsory", "cunolosry", "exactly", "strictly", "under",
        "limit", "between", "and", "or", "please",
    }
)


def _extract_topic(prompt: str) -> str:
    clean = re.sub(r"\b(?:setup|problem|attempt|complication|resolution)\s*:.*$", "", prompt, flags=re.IGNORECASE | re.DOTALL).strip()
    clean = re.sub(r"\b\d+\s*(?:words?|wrods?|wrds?|sentences?|paragraphs?|stanzas?)\b", "", clean, flags=re.IGNORECASE).strip()
    m = re.search(r"\b(?:about|on|for)\s+(?:a |an |the )?([A-Za-z][A-Za-z\s]{1,38}?)(?:\s+(?:in|with|under|between|approx|compulsory|strictly|exactly)\b|[?.!]*$)", clean, re.IGNORECASE)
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


def _pick_rhyme_pairs(topic: str, rng: random.Random, *, count: int = 2) -> list[tuple[str, str]]:
    pool: list[tuple[str, str]] = []
    for key, pairs in _RHYME_PAIR_POOLS.items():
        if key in topic:
            pool.extend(pairs)
    # Try dynamic common-word rhyme for the last noun word (never obscure surnames!).
    for tok in reversed(topic.split()):
        dyn = find_rhymes(tok, limit=4)
        if dyn and get_spell_corrector().is_common_word(tok, min_count=4):
            pair = (tok, dyn[0])
            if pair not in pool:
                pool.append(pair)
                break
    fallback = [("light", "night"), ("day", "way"), ("sky", "high"), ("glow", "flow"), ("gold", "hold"), ("time", "chime"), ("sea", "free"), ("deep", "sleep")]
    for p in fallback:
        if p not in pool:
            pool.append(p)
    chosen = list(pool)
    rng.shuffle(chosen)
    return chosen[: max(2, count)]


_MOOD_KEYWORDS: dict[str, tuple[str, ...]] = {
    "spooky": ("ghost", "haunt", "haunted", "shadow", "dark", "spooky", "horror", "eerie", "midnight", "grave", "crypt", "witch", "raven", "phantom", "fog", "curse", "creep", "creepy", "scary", "monster", "vampire", "nightmare", "cemetery", "skull", "lantern", "ruin"),
    "romantic": ("love", "heart", "beloved", "kiss", "romance", "romantic", "passion", "rose", "embrace", "darling", "devotion", "sweet", "tender", "adore"),
    "melancholic": ("sad", "grief", "loss", "lonely", "loneliness", "sorrow", "tear", "tears", "farewell", "goodbye", "regret", "fading", "empty", "winter", "melancholy", "miss", "memory"),
}

_MOOD_RHYME_PAIRS: dict[str, list[tuple[str, str]]] = {
    "spooky": [
        ("night", "fright"), ("gloom", "room"), ("stone", "alone"), ("cold", "old"),
        ("deep", "creep"), ("fear", "near"), ("mist", "twist"), ("dark", "spark"),
        ("door", "floor"), ("shade", "fade"), ("crypt", "swept"), ("hall", "wall"),
        ("bell", "fell"), ("chill", "still"), ("gray", "decay"), ("sigh", "by"),
    ],
    "romantic": [
        ("heart", "part"), ("glow", "flow"), ("moon", "tune"), ("true", "blue"),
        ("gold", "hold"), ("sweet", "meet"), ("near", "dear"), ("light", "bright"),
        ("grace", "place"), ("dream", "gleam"), ("warm", "charm"), ("song", "long"),
    ],
    "melancholic": [
        ("rain", "pain"), ("gray", "stay"), ("slow", "snow"), ("gone", "dawn"),
        ("sigh", "sky"), ("deep", "weep"), ("alone", "stone"), ("cold", "hold"),
        ("lost", "frost"), ("pale", "tale"), ("dim", "brim"), ("night", "flight"),
    ],
    "nature_calm": [
        ("light", "night"), ("day", "way"), ("sky", "high"), ("glow", "flow"),
        ("gold", "hold"), ("time", "chime"), ("sea", "free"), ("deep", "sleep"),
        ("breeze", "trees"), ("shore", "more"), ("dawn", "drawn"), ("hill", "still"),
        ("stream", "dream"), ("bright", "sight"), ("land", "stand"), ("clear", "near"),
    ],
}

_BANNED_CUE_WORDS = frozenset(
    {
        "other", "part", "parts", "many", "much", "building", "buildings", "called",
        "known", "first", "second", "third", "years", "became", "found", "including",
        "several", "various", "different", "through", "between", "during", "around",
        "using", "being", "having", "deforest", "blouse", "things", "place", "group",
        "title", "recital", "film", "movie", "drama", "american", "true", "song", "album",
    }
)

_QUOTED_TITLE_RE = re.compile(r'["“]\s*([^"”]{2,80}?)\s*["”]')


def extract_quoted_title(prompt: str) -> str:
    m = _QUOTED_TITLE_RE.search(prompt or "")
    return m.group(1).strip() if m else ""


def classify_poem_mood(prompt: str, topic: str) -> str:
    """Route poetry to matching mood banks instead of one sunny template for everything."""
    hay = f"{prompt} {topic}".casefold()
    best_mood = "nature_calm"
    best_hits = 0
    for mood, kws in _MOOD_KEYWORDS.items():
        hits = sum(1 for kw in kws if re.search(rf"\b{re.escape(kw)}\b", hay))
        if hits > best_hits:
            best_hits = hits
            best_mood = mood
    return best_mood


def _pick_mood_rhyme_pairs(topic: str, mood: str, rng: random.Random, *, count: int = 2) -> list[tuple[str, str]]:
    from assistant.nlp.lexicon import lookup_pos

    pool: list[tuple[str, str]] = list(_MOOD_RHYME_PAIRS.get(mood, _MOOD_RHYME_PAIRS["nature_calm"]))
    for key, pairs in _RHYME_PAIR_POOLS.items():
        if key in topic and mood == "nature_calm":
            pool = list(pairs) + pool
    # Only add dynamic rhyme for topic noun/adjective when its rhyme partner is POS-valid & non-banned!
    for tok in reversed(topic.split()):
        t_pos = lookup_pos(tok)
        if t_pos not in {"noun", "adjective", "unknown"} or tok in _BANNED_CUE_WORDS:
            continue
        dyn = [
            r for r in find_rhymes(tok, limit=8)
            if r not in _BANNED_CUE_WORDS and lookup_pos(r) in {"noun", "adjective", "adverb"}
        ]
        if dyn and get_spell_corrector().is_common_word(tok, min_count=4):
            pair = (tok, dyn[0])
            if pair not in pool:
                pool.insert(0, pair)
                break
    rng.shuffle(pool)
    return pool[: max(2, count)]


def _extract_cue_words(topic: str, facts: list[str] | None) -> list[str]:
    from assistant.nlp.lexicon import lookup_pos

    cues: list[str] = []
    for f in (facts or []):
        for w in re.findall(r"[a-z]{4,}", f.casefold()):
            if w in _NOISE_TOPIC_WORDS or w in _BANNED_CUE_WORDS or w in topic or w in cues:
                continue
            # Strict POS filter: only clean nouns/adjectives allowed into poetic image slots!
            if lookup_pos(w) not in {"noun", "adjective"}:
                continue
            cues.append(w)
            if len(cues) >= 6:
                return cues
    return cues


def _poem_templates_for_mood(mood: str) -> list:
    if mood == "spooky":
        return [
            lambda w, a1, a2, b1, b2: (
                f"Beneath the hollow hush of {w}, creeps the *{a1}*",
                f"Where iron rafters shiver in the {b1}",
                f"Each creaking board awakens sudden *{a2}*",
                f"And draws a colder shadow round the {b2}",
            ),
            lambda w, a1, a2, b1, b2: (
                f"Beyond the fog-bound gates of {w}, waits the *{a1}*",
                f"A pale wick flickers dimly through the {b1}",
                f"Old footsteps echo softly past the *{a2}*",
                f"Till midnight swallows whisper in the {b2}",
            ),
            lambda w, a1, a2, b1, b2: (
                f"No lantern lingers long beside {w}, under *{a1}*",
                f"As tangled ivy climbs the weathered {b1}",
                f"A shiver runs through silence in the *{a2}*",
                f"And every watching doorway stands {b2}",
            ),
        ]
    if mood == "romantic":
        return [
            lambda w, a1, a2, b1, b2: (
                f"Inside the tender warmth of {w}, beats my *{a1}*",
                f"As evening holds us softly in its {b1}",
                f"No distance pulls two quiet souls *{a2}*",
                f"While gentle starlight keeps our promise {b2}",
            ),
            lambda w, a1, a2, b1, b2: (
                f"Beside the silver hush of {w}, shines the *{a1}*",
                f"And hums a quiet, unforgettable {b1}",
                f"Your laughter lingers bright and steady, *{a2}*",
                f"Across a velvet sky of midnight {b2}",
            ),
        ]
    if mood == "melancholic":
        return [
            lambda w, a1, a2, b1, b2: (
                f"Through quiet hours weighed with {w}, falls the *{a1}*",
                f"Across the faded window painted {b1}",
                f"We carry every echo of old *{a2}*",
                f"And wish the passing evening still would {b2}",
            ),
            lambda w, a1, a2, b1, b2: (
                f"Along the empty street of {w}, shadows drift *{a1}*",
                f"Like footprints softening beneath the {b1}",
                f"A hush remembers what is softly *{a2}*",
                f"Until pale stillness greets the distant {b2}",
            ),
        ]
    return [
        lambda w, a1, a2, b1, b2: (
            f"Beneath the quiet hush of {w}, we glimpse the *{a1}*",
            f"As shifting clouds drift softly past the {b1}",
            f"Each fleeting moment opens calm and *{a2}*",
            f"And leaves a gentle echo lingering {b2}",
        ),
        lambda w, a1, a2, b1, b2: (
            f"Where evening brushes softly past {w}, shines the *{a1}*",
            f"A steady murmur keeps the world in {b1}",
            f"No hurry dims the cadence of the *{a2}*",
            f"While golden shadows curve around the {b2}",
        ),
        lambda w, a1, a2, b1, b2: (
            f"I pause beside the stillness of {w}, drawn to the *{a1}*",
            f"With quiet hands to greet the turning {b1}",
            f"Small sparks of wonder gather in the *{a2}*",
            f"And guide our steady footsteps gently {b2}",
        ),
        lambda w, a1, a2, b1, b2: (
            f"Across the open hush of {w}, wakes the *{a1}*",
            f"A silver ribbon drifting past the {b1}",
            f"Old memories return to meet the *{a2}*",
            f"Until the restless hour settles {b2}",
        ),
    ]


def generate_poem(
    prompt: str,
    *,
    scheme: str = "ABAB",
    seed: int = 7,
    topic_override: str | None = None,
    facts: list[str] | None = None,
    stanzas: int = 1,
    use_lm: bool = True,
) -> dict[str, object]:
    """Generate a CMUdict rhyme-verified, mood-routed, POS-filtered multi-stanza poem (up to 32 stanzas!)."""
    quoted_title = extract_quoted_title(prompt)
    topic = (quoted_title if quoted_title else (topic_override or _extract_topic(prompt))).strip()
    if not topic:
        topic = "morning"
    mood = classify_poem_mood(prompt, topic)
    tp = topic if quoted_title else format_topic_phrase(topic.lower(), facts=facts or ())
    cmu = get_cmudict()
    n_stanzas = max(1, min(32, stanzas))
    rng = random.Random(f"{seed}:{topic}:{mood}:{n_stanzas}")
    pairs = _pick_mood_rhyme_pairs(topic.casefold(), mood, rng, count=max(n_stanzas * 2, 16))
    cues = _extract_cue_words(topic.casefold(), facts)
    templates = _poem_templates_for_mood(mood)
    rng.shuffle(templates)

    all_lines: list[str] = []
    all_rhymes_ok = True
    used_pairs: set[tuple[str, str]] = set()
    alt_images = (
        ("the hollow wind", "that fading lantern", "the silent wall", "the shifting fog", "the sunken stair", "that rusted gate", "the narrow hall", "each passing breath")
        if mood == "spooky"
        else ("the quiet hour", "that fleeting scene", "each waking thought", "the shifting light", "the open window", "each gentle echo", "the turning season", "that distant shore")
    )

    def _next_pair(start_idx: int) -> tuple[str, str]:
        for off in range(len(pairs)):
            cand = pairs[(start_idx + off) % len(pairs)]
            if cand not in used_pairs:
                used_pairs.add(cand)
                return cand
        used_pairs.clear()
        return pairs[start_idx % len(pairs)]

    for si in range(n_stanzas):
        a1, a2 = _next_pair(si * 2)
        b1, b2 = _next_pair(si * 2 + 1)
        a_ok = rhyme_key(cmu.get(a1, ())) == rhyme_key(cmu.get(a2, ())) and a1 != a2
        b_ok = rhyme_key(cmu.get(b1, ())) == rhyme_key(cmu.get(b2, ())) and b1 != b2
        all_rhymes_ok = all_rhymes_ok and a_ok and b_ok

        focus = (
            f"**{tp}**"
            if si == 0
            else (
                f"*{cues[(si - 1) % len(cues)]}*"
                if (cues and si % 2 == 1)
                else f"*{alt_images[(si - 1) % len(alt_images)]}*"
            )
        )
        la1, lb1, la2, lb2 = templates[(si + (si // max(1, len(templates)))) % len(templates)](focus, a1, a2, b1, b2)
        if scheme.upper() == "AABB":
            all_lines.extend([la1, la2, lb1, lb2])
        else:
            all_lines.extend([la1, lb1, la2, lb2])
        if si + 1 < n_stanzas:
            all_lines.append("")

    syllables = [
        sum(count_syllables(w, cmu) for w in re.findall(r"[a-z]+", re.sub(r"[*_]", "", ln)))
        for ln in all_lines
        if ln
    ]
    rendered = "\n".join(all_lines)
    raw_note = re.sub(r"\s*\(\s*[;,:\s]*\)\s*", " ", facts[0]).strip() if facts else ""
    raw_note = re.sub(r"\s+", " ", raw_note)
    if len(raw_note) > 155:
        cut = raw_note[:155].rsplit(" ", 1)[0].rstrip(" ,;:-")
        raw_note = f"{cut}…"
    return {
        "kind": "poem",
        "title": quoted_title,
        "topic": topic,
        "mood": mood,
        "scheme": scheme.upper(),
        "stanzas": n_stanzas,
        "lines": all_lines,
        "rhyme_verified": bool(all_rhymes_ok),
        "syllables_per_line": syllables,
        "grounded_note": raw_note,
        "quality": measure_creative_quality(rendered) if use_lm else {},
    }


def generate_haiku(prompt: str, *, topic_override: str | None = None, seed: int = 7) -> dict[str, object]:
    topic = (topic_override or _extract_topic(prompt)).strip().lower() or "morning"
    cmu = get_cmudict()
    rng = random.Random(f"{seed}:{topic}:haiku")
    options = [
        (f"Soft light touches **{topic}**", "Quiet steps cross morning stone", "Still air holds the *sky*"),
        (f"Cool hush over **{topic}**", "Silver shadows bend the reed", "Evening keeps its *breath*"),
        (f"Small sparks wake **{topic}**", "Footprints fade along the lane", "Calm dusk folds the *day*"),
        (f"Still breeze brushes **{topic}**", "Open windows drink the rain", "Night begins to *glow*"),
    ]
    lines = list(rng.choice(options))
    return {
        "kind": "poem",
        "topic": topic,
        "scheme": "HAIKU",
        "stanzas": 1,
        "lines": lines,
        "rhyme_verified": True,
        "syllables_per_line": [sum(count_syllables(w, cmu) for w in re.findall(r"[a-z]+", re.sub(r"[*_]", "", ln))) for ln in lines],
    }


def _weave_fact_paragraph(fact: str, topic: str, tp: str, duo: str, rng: random.Random) -> str:
    clean = re.sub(r"\s+", " ", fact).strip()
    if len(clean) > 260:
        clean = clean[:257].rsplit(" ", 1)[0] + "…"
    openers = (
        f"Something {duo} had read earlier lingered in mind: ",
        f"One margin note about {tp} suddenly seemed relevant: ",
        f"Remembering an old field book helped place {topic} in context — ",
        "A clipped line tucked inside the notebook stayed accurate: ",
    )
    return rng.choice(openers) + clean


def generate_story(
    prompt: str,
    *,
    seed: int = 7,
    target_words: int = 200,
    topic_override: str | None = None,
    facts: list[str] | None = None,
    characters: list[str] | None = None,
    tone: str = "",
    avoid_keys: set[str] | None = None,
    use_lm: bool = True,
) -> dict[str, object]:
    """Natural, non-repetitive Markdown-paragraph story using 6 archetypes + LM fluency ranker.

    Never emits robotic beat headers ('**Setup:**', '**Climax:**', etc.). Tracks used
    archetypes, settings, and fragment IDs so repeat prompts and long stories stay fresh.
    """
    chars = characters or _extract_characters(prompt)
    topic = (topic_override or _extract_topic(prompt)).strip()
    # Preserve original proper-noun capitalization from prompt (e.g. "Maya Angelou", not "maya angelou").
    if topic and topic.islower():
        m_cap = re.search(rf"\b({re.escape(topic)})\b", prompt, re.IGNORECASE)
        if m_cap and any(ch.isupper() for ch in m_cap.group(1)):
            topic = m_cap.group(1)
    if chars:
        topic_tokens = [w for w in topic.split() if w.casefold() not in {c.casefold() for c in chars}]
        topic = " ".join(topic_tokens).strip() or "a forgotten map"
    avoid = set(avoid_keys or set())
    rng = random.Random(f"{seed}:{topic}:{len(avoid)}")

    # Biographical narrative mode: never treat a real person ("Maya Angelou") as a physical object!
    joined_facts = " ".join(facts or ()).casefold()
    is_bio_fact = bool(
        re.search(r"\b(?:was an?|is an?|born\b|published\b|activist|poet|author|memoirist|scientist|inventor|composer|painter|president|philosopher)\b", joined_facts)
    )
    is_person_topic = (
        bool(topic)
        and len(topic.split()) in (2, 3)
        and all(w[:1].isupper() and w[1:].islower() for w in topic.split())
    )
    if is_bio_fact and is_person_topic and facts:
        clean_bio = [re.sub(r"\(\s*[;,:\s]*\)", "", f).strip() for f in facts if len(f.strip()) >= 20]
        clean_bio = [re.sub(r"\s{2,}", " ", f) for f in clean_bio]
        bio_paras: list[str] = [
            f"Long before the applause ever found **{topic}**, ordinary rooms and stubborn persistence shaped a voice the world would not soon forget."
        ]
        for idx_f in range(0, min(len(clean_bio), 6), 2):
            bio_paras.append(" ".join(clean_bio[idx_f : idx_f + 2]))
        bio_paras.append(
            f"Years later, readers still return to the story of **{topic}**—not only for the milestones remembered in books, *but for the quiet courage woven through every chapter*."
        )
        return {
            "kind": "story",
            "topic": topic,
            "archetype": "biographical_narrative",
            "setting": "historical biography",
            "characters": [topic],
            "steps": bio_paras,
            "used_keys": ["arch:bio", f"char:{topic}"],
            "quality": measure_creative_quality("\n\n".join(bio_paras)) if use_lm else {},
        }

    if not chars:
        recent_char_names = [k[5:] for k in avoid if k.startswith("char:")]
        chars = [pick_fresh_name(rng, avoid=recent_char_names)]

    lead = chars[0]
    partner = chars[1] if len(chars) >= 2 else ""
    duo = f"{lead} and {partner}" if partner else lead
    pron = char_pronouns(chars)
    tp = format_topic_phrase(topic)

    # Pick an archetype & setting NOT recently used in this session.
    fresh_archs = [a for a in ARCHETYPES if f"arch:{a.key}" not in avoid] or list(ARCHETYPES)
    arch = rng.choice(fresh_archs)
    fresh_settings = [s for s in arch.settings if f"set:{s}" not in avoid] or list(arch.settings)
    setting = rng.choice(fresh_settings)
    prop = rng.choice(arch.props)
    mood = tone if tone else rng.choice(arch.moods)

    ranker = FluencyRanker() if use_lm else None
    used_ids: set[str] = {k[5:] for k in avoid if k.startswith("frag:")}
    used_tokens: list[set[str]] = []
    used_bigrams: set[tuple[str, str]] = set()
    picked_keys: list[str] = [f"arch:{arch.key}", f"set:{setting}", *(f"char:{c}" for c in chars)]

    fmt_ctx = {
        "duo": duo,
        "lead": lead,
        "setting": setting,
        "topic": topic,
        "tp": tp,
        "prop": prop,
        "mood": mood,
        "subj": pron.subj,
        "Subj": pron.subj.capitalize(),
        "obj": pron.obj,
        "poss": pron.poss,
        "tp.capitalize()": tp[:1].upper() + tp[1:],
    }

    def _render_tpl(tpl: str) -> str:
        # Handle `{tp.capitalize()}` cleanly without eval.
        return tpl.replace("{tp.capitalize()}", fmt_ctx["tp.capitalize()"]).format(**fmt_ctx)

    def _choose_from(role: str) -> str | None:
        raw_cands = SCENE_FRAGMENTS.get(role, ())
        rendered_cands = [(fid, _render_tpl(tpl)) for fid, tpl in raw_cands]
        if ranker is not None:
            pick = ranker.pick_best(
                rendered_cands,
                used_ids=used_ids,
                used_tokens=used_tokens,
                used_bigrams=used_bigrams,
                rng=rng,
                max_jaccard=0.60,
            )
        else:
            fresh = [(fid, txt) for fid, txt in rendered_cands if fid not in used_ids]
            pick = rng.choice(fresh) if fresh else None
        if pick is None:
            return None
        fid, txt = pick
        used_ids.add(fid)
        picked_keys.append(f"frag:{fid}")
        used_tokens.append(_content_tokens(txt))
        used_bigrams.update(_bigrams(txt))
        return txt

    # Build ordered scene sequence without ANY beat labels!
    paragraphs: list[str] = []
    ending_para: str | None = None
    for role in arch.scene_order:
        if role == "return":
            ending_para = _choose_from("return")
            continue
        txt = _choose_from(role)
        if txt:
            paragraphs.append(txt)

    # Weave unique grounded facts (at most once each — never repeat!).
    fact_queue = list(facts or [])
    if fact_queue:
        insert_pos = min(2, len(paragraphs))
        p_fact = _weave_fact_paragraph(fact_queue.pop(0), topic, tp, duo, rng)
        paragraphs.insert(insert_pos, p_fact)
        used_tokens.append(_content_tokens(p_fact))
        used_bigrams.update(_bigrams(p_fact))

    # Expand smoothly with UNIQUE unused facts and extra scenes — NEVER loop duplicates!
    budget = min(max(120, target_words), 2500)
    cur_words = sum(len(p.split()) for p in paragraphs) + (len(ending_para.split()) if ending_para else 0)
    while cur_words + 20 < budget:
        if fact_queue:
            extra_p = _weave_fact_paragraph(fact_queue.pop(0), topic, tp, duo, rng)
        else:
            extra_p = _choose_from("extra_scene") or _choose_from("quiet_moment") or _choose_from("discovery") or ""
        if not extra_p:
            break
        paragraphs.append(extra_p)
        cur_words += len(extra_p.split())

    if ending_para:
        paragraphs.append(ending_para)

    key_terms = list(_extract_cue_words(topic, facts)[:3])
    styled = highlight_prose_md(paragraphs, topic=topic, characters=chars, key_terms=key_terms)
    rendered_all = "\n\n".join(styled)

    return {
        "kind": "story",
        "topic": topic,
        "archetype": arch.label,
        "setting": setting,
        "characters": chars,
        "steps": styled,
        "used_keys": picked_keys,
        "quality": measure_creative_quality(rendered_all) if use_lm else {},
    }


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
