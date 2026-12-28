"""Compact local WordNet-style subset + Lesk WSD (build-plan §5.1, §9.1, §9.3).

Provides offline synonyms, antonyms (for contradiction checks), hypernyms,
and dictionary sense glosses with Lesk disambiguation weighted by IDF-like overlap.
"""

from __future__ import annotations

import gzip
import json
import math
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from assistant.nlp.stemmer import stemmed_tokens

_GRAPH_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "lexicon" / "wordnet_graph.json.gz"
_GRAPH_CACHE: dict[str, tuple[WordSense, ...]] | None = None


def _load_graph() -> dict[str, tuple[WordSense, ...]]:
    """Lazy-load 24k-word offline WordNet 3.0 synonym/gloss graph (zero idle RAM cost)."""
    global _GRAPH_CACHE
    if _GRAPH_CACHE is not None:
        return _GRAPH_CACHE
    parsed: dict[str, tuple[WordSense, ...]] = {}
    if _GRAPH_PATH.is_file():
        try:
            with gzip.open(_GRAPH_PATH, "rb") as f:
                raw = json.loads(f.read().decode("utf-8"))
            if isinstance(raw, dict):
                for word, items in raw.items():
                    if not isinstance(items, list):
                        continue
                    senses: list[WordSense] = []
                    for idx, it in enumerate(items, start=1):
                        if not isinstance(it, list) or len(it) < 3:
                            continue
                        pos = str(it[0])
                        gloss = str(it[1])
                        syns = tuple(str(s) for s in (it[2] or []))
                        senses.append(WordSense(f"{word}.{pos[:1]}.{idx}", pos, gloss, syns, ()))
                    if senses:
                        parsed[str(word)] = tuple(senses)
        except OSError:
            pass
    _GRAPH_CACHE = parsed
    return _GRAPH_CACHE


def wordnet_stats() -> dict[str, int]:
    g = _load_graph()
    return {
        "curated_words": len(_LEXICON),
        "graph_words": len(g),
        "graph_senses": sum(len(v) for v in g.values()),
        "graph_synonym_edges": sum(len(s.synonyms) for v in g.values() for s in v),
    }

_STOP = frozenset(
    {
        "a", "an", "the", "of", "to", "in", "on", "for", "with", "and", "or", "is",
        "are", "was", "were", "by", "as", "be", "at", "that", "this", "it", "from",
    }
)


@dataclass(frozen=True)
class WordSense:
    sense_id: str
    pos: str
    gloss: str
    synonyms: tuple[str, ...] = ()
    hypernyms: tuple[str, ...] = ()


# Compact local subset covering definitions, query expansion, and WSD examples.
_LEXICON: dict[str, tuple[WordSense, ...]] = {
    "pernicious": (
        WordSense("pernicious.a.1", "adj", "having a harmful effect especially in a gradual or subtle way", ("harmful", "destructive", "deadly"), ("bad",)),
    ),
    "ephemeral": (
        WordSense("ephemeral.a.1", "adj", "lasting for a very short time fleeting brief", ("brief", "short-lived", "fleeting", "transient"), ("temporary",)),
    ),
    "ubiquitous": (
        WordSense("ubiquitous.a.1", "adj", "present appearing or found everywhere at the same time", ("everywhere", "omnipresent", "pervasive"), ("common",)),
    ),
    "pragmatic": (
        WordSense("pragmatic.a.1", "adj", "dealing with things sensibly and realistically using practical considerations", ("practical", "realistic", "sensible"), ("matter-of-fact",)),
    ),
    "ambiguous": (
        WordSense("ambiguous.a.1", "adj", "open to more than one interpretation having a double meaning unclear", ("unclear", "equivocal", "vague"), ("uncertain",)),
    ),
    "serendipity": (
        WordSense("serendipity.n.1", "noun", "the occurrence of finding valuable or agreeable things by chance or luck", ("luck", "chance", "fortune"), ("discovery",)),
    ),
    "resilient": (
        WordSense("resilient.a.1", "adj", "able to withstand or recover quickly from difficult conditions", ("tough", "adaptable", "strong"), ("robust",)),
    ),
    "lucid": (
        WordSense("lucid.a.1", "adj", "expressed clearly easy to understand transparent", ("clear", "plain", "coherent"), ("intelligible",)),
    ),
    "candid": (
        WordSense("candid.a.1", "adj", "truthful and straightforward frank honest", ("honest", "frank", "open"), ("direct",)),
    ),
    "altruism": (
        WordSense("altruism.n.1", "noun", "disinterested and selfless concern for the well-being of others", ("selflessness", "generosity", "charity"), ("virtue",)),
    ),
    "mitigate": (
        WordSense("mitigate.v.1", "verb", "make less severe serious or painful reduce", ("reduce", "lessen", "alleviate"), ("change",)),
    ),
    "brevity": (
        WordSense("brevity.n.1", "noun", "concise and exact use of words short duration", ("shortness", "conciseness"), ("length",)),
    ),
    "verbose": (
        WordSense("verbose.a.1", "adj", "using or expressed in more words than are needed wordy", ("wordy", "long-winded", "prolix"), ("talkative",)),
    ),
    "tenacious": (
        WordSense("tenacious.a.1", "adj", "tending to keep a firm hold persistent determined", ("persistent", "determined", "resolute"), ("firm",)),
    ),
    "eloquent": (
        WordSense("eloquent.a.1", "adj", "fluent or persuasive in speaking or writing expressive", ("fluent", "articulate", "expressive"), ("effective",)),
    ),
    "invent": (
        WordSense("invent.v.1", "verb", "create or design something that has not existed before patent", ("create", "design", "develop", "patent", "originate"), ("make",)),
    ),
    "discover": (
        WordSense("discover.v.1", "verb", "find unexpectedly or in the course of a search identify", ("find", "uncover", "identify", "detect"), ("learn",)),
    ),
    # Classic ambiguous words for Lesk WSD uncertainty path.
    "bank": (
        WordSense("bank.n.1", "noun", "a financial institution that accepts deposits lends money accounts checks", ("lender", "treasury"), ("institution",)),
        WordSense("bank.n.2", "noun", "sloping land beside a river stream water shore edge", ("shore", "embankment", "riverside"), ("land",)),
    ),
    "bat": (
        WordSense("bat.n.1", "noun", "a nocturnal flying mammal with wings echoes cave night", ("chiropteran",), ("mammal",)),
        WordSense("bat.n.2", "noun", "a wooden club or racket used to hit the ball in cricket or baseball", ("club", "racket"), ("equipment",)),
    ),
    "plant": (
        WordSense("plant.n.1", "noun", "a living organism such as a tree flower grass growing in soil using sunlight photosynthesis", ("flora", "herb", "tree"), ("organism",)),
        WordSense("plant.n.2", "noun", "an industrial factory facility building with machinery manufacturing power", ("factory", "mill", "facility"), ("building",)),
    ),
    "spring": (
        WordSense("spring.n.1", "noun", "the season after winter when flowers bloom warm weather", ("springtime",), ("season",)),
        WordSense("spring.n.2", "noun", "a resilient metal coil device that stores mechanical energy", ("coil", "elastic"), ("device",)),
        WordSense("spring.n.3", "noun", "a natural source of groundwater flowing out of the earth", ("fountain", "wellspring"), ("water",)),
    ),
}

_ANTONYM_PAIRS: tuple[tuple[str, str], ...] = (
    ("true", "false"),
    ("yes", "no"),
    ("increase", "decrease"),
    ("increased", "decreased"),
    ("higher", "lower"),
    ("highest", "lowest"),
    ("largest", "smallest"),
    ("tallest", "shortest"),
    ("before", "after"),
    ("always", "never"),
    ("safe", "unsafe"),
    ("possible", "impossible"),
    ("supported", "unsupported"),
    ("alive", "dead"),
    ("open", "closed"),
    ("hot", "cold"),
    ("fast", "slow"),
    ("good", "bad"),
    ("more", "less"),
    ("maximum", "minimum"),
    ("start", "end"),
    ("born", "died"),
    ("win", "lose"),
    ("accept", "reject"),
)

_ANTONYM_MAP: dict[str, set[str]] = {}
for _a, _b in _ANTONYM_PAIRS:
    _ANTONYM_MAP.setdefault(_a, set()).add(_b)
    _ANTONYM_MAP.setdefault(_b, set()).add(_a)


def lookup_senses(word: str) -> tuple[WordSense, ...]:
    low = word.casefold().strip()
    if not low:
        return ()
    if low in _LEXICON:
        return _LEXICON[low]
    return _load_graph().get(low, ())


def synonyms_for(word: str) -> set[str]:
    low = word.casefold().strip()
    if not low:
        return set()
    out: set[str] = set()
    for sense in _LEXICON.get(low, ()):
        out.update(sense.synonyms)
    for sense in _load_graph().get(low, ()):
        out.update(sense.synonyms)
    return out


def antonyms_for(word: str) -> set[str]:
    return set(_ANTONYM_MAP.get(word.casefold().strip(), ()))


def are_antonyms(a: str, b: str) -> bool:
    return b.casefold() in _ANTONYM_MAP.get(a.casefold(), ())


def expand_query_terms(terms: set[str]) -> set[str]:
    expanded = set(terms)
    for t in list(terms):
        expanded.update(synonyms_for(t))
        # Also catch stemmed/inflected invent/discover cues.
        if t.startswith("invent"):
            expanded.update({"invent", "invented", "inventor", "patent", "patented", "credited"})
        elif t.startswith("discov"):
            expanded.update({"discover", "discovered", "discoverer", "identified", "isolated"})
        elif t.startswith("creat"):
            expanded.update({"create", "created", "creator", "authored", "designed", "developed"})
        elif t.startswith("wrote") or t.startswith("writ"):
            expanded.update({"wrote", "written", "author", "authored", "composed"})
        elif t.startswith("paint"):
            expanded.update({"paint", "painted", "painter", "artist"})
        elif t.startswith("found"):
            expanded.update({"found", "founded", "founder", "established"})
    return expanded


def lesk_disambiguate(
    word: str,
    context_sentence: str,
    senses: tuple[WordSense, ...] | None = None,
) -> tuple[WordSense | None, float]:
    """Classical Lesk WSD with IDF-weighted overlap (build-plan §9.1, §9.3)."""
    cand_senses = senses if senses is not None else lookup_senses(word)
    if not cand_senses:
        return None, 0.0
    if len(cand_senses) == 1:
        return cand_senses[0], 1.0

    ctx_tokens = {
        t for t in stemmed_tokens(context_sentence, "en") if t not in _STOP and t != word.casefold()
    }
    if not ctx_tokens:
        return cand_senses[0], 0.3

    # Build document frequency across candidate sense glosses (PPMI-style rarity weighting).
    sense_toks: list[set[str]] = []
    df: Counter[str] = Counter()
    for s in cand_senses:
        bag = " ".join((s.gloss, " ".join(s.synonyms), " ".join(s.hypernyms)))
        toks = {t for t in stemmed_tokens(bag, "en") if t not in _STOP and t != word.casefold()}
        sense_toks.append(toks)
        for tok in toks:
            df[tok] += 1

    n = len(cand_senses)
    best_idx = 0
    best_score = -1.0
    total = 0.0
    for i, toks in enumerate(sense_toks):
        overlap = ctx_tokens & toks
        score = sum(math.log((1.0 + n) / (1.0 + df[t])) + 0.5 for t in overlap)
        total += score
        if score > best_score:
            best_score = score
            best_idx = i

    if best_score <= 0.0:
        return cand_senses[0], 0.3
    conf = min(0.95, 0.45 + 0.50 * (best_score / (total or 1.0)))
    return cand_senses[best_idx], round(conf, 4)
