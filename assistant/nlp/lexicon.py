"""Lazy-loaded offline built-in mini dictionary + POS/Pronoun/Verb/Name/Phrase lexicon.

Zero idle startup RAM cost: files under `data/lexicon/` load only on first lookup.
Supports context-pointing rules (pronoun person/number/gender/case), grammatical
usage of unknown words by POS (`noun`, `verb`, `adjective`, `adverb`, `pronoun`,
`phrase`), verb inflection, and expanded creative name pools (240+ names).
"""

from __future__ import annotations

import gzip
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_LEXICON_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "lexicon"


@dataclass(frozen=True)
class LocalDictEntry:
    word: str
    pos: str
    definition: str


_DICT_CACHE: dict[str, list[str]] | None = None
_POS_CACHE: dict[str, Any] | None = None
_NAME_GENDER_CACHE: dict[str, str] | None = None


def _load_dict() -> dict[str, list[str]]:
    global _DICT_CACHE
    if _DICT_CACHE is not None:
        return _DICT_CACHE
    p = DEFAULT_LEXICON_DIR / "dictionary_mini.json.gz"
    if p.is_file():
        try:
            with gzip.open(p, "rb") as f:
                raw = json.loads(f.read().decode("utf-8"))
            if isinstance(raw, dict):
                _DICT_CACHE = raw
                return _DICT_CACHE
        except OSError:
            pass
    _DICT_CACHE = {}
    return _DICT_CACHE


def _load_pos() -> dict[str, Any]:
    global _POS_CACHE, _NAME_GENDER_CACHE
    if _POS_CACHE is not None:
        return _POS_CACHE
    p = DEFAULT_LEXICON_DIR / "pos_lexicon.json.gz"
    if p.is_file():
        try:
            with gzip.open(p, "rb") as f:
                raw = json.loads(f.read().decode("utf-8"))
            if isinstance(raw, dict):
                _POS_CACHE = raw
                ng: dict[str, str] = {}
                names_obj = raw.get("names") or {}
                for g_lbl in ("female", "male", "neutral"):
                    for nm in names_obj.get(g_lbl) or []:
                        ng[str(nm).casefold()] = g_lbl
                _NAME_GENDER_CACHE = ng
                return _POS_CACHE
        except OSError:
            pass
    _POS_CACHE = {}
    _NAME_GENDER_CACHE = {}
    return _POS_CACHE


def lookup_local_dict(word: str) -> LocalDictEntry | None:
    """Instant offline lookup in built-in Webster's 1913 mini dictionary or phrases."""
    clean = (word or "").strip().casefold()
    if not clean:
        return None
    pos_data = _load_pos()
    phrases = pos_data.get("phrases") or {}
    if clean in phrases:
        return LocalDictEntry(word=clean, pos="phrase", definition=str(phrases[clean]))
    d = _load_dict()
    hit = d.get(clean)
    if isinstance(hit, list) and len(hit) >= 2:
        return LocalDictEntry(word=clean, pos=str(hit[0]), definition=str(hit[1]))
    return None


def get_pronoun_info(word: str) -> dict[str, str] | None:
    """Return `{person, number, gender, case, category}` for context-pointing rules."""
    clean = (word or "").strip().casefold()
    if not clean:
        return None
    prons = _load_pos().get("pronouns") or {}
    info = prons.get(clean)
    return dict(info) if isinstance(info, dict) else None


def lookup_pos(word: str) -> str:
    """Return part of speech (`noun`, `pronoun`, `verb`, `adjective`, `adverb`, `phrase`, `name`, `unknown`).

    Common lowercase dictionary words (e.g. "harsh", "grace", "lily", "sky") return
    their grammatical POS instead of colliding with homonymous first names. Capitalized
    tokens (e.g. "Harsh", "Maya") and names absent from the dictionary return `"name"`.
    """
    raw = (word or "").strip()
    clean = raw.casefold()
    if not clean:
        return "unknown"
    pos_data = _load_pos()
    if clean in (pos_data.get("phrases") or {}):
        return "phrase"
    if clean in (pos_data.get("pronouns") or {}):
        return "pronoun"
    if raw[:1].isupper() and is_known_name(clean):
        return "name"
    if clean in (pos_data.get("verbs") or {}):
        return "verb"
    hit = _load_dict().get(clean)
    if isinstance(hit, list) and hit:
        return str(hit[0])
    if is_known_name(clean):
        return "name"
    return "unknown"


def is_name_token(raw_word: str) -> bool:
    """True when `raw_word` is unambiguously a person name (capitalized OR not a common dict word)."""
    raw = (raw_word or "").strip()
    if not raw:
        return False
    clean = raw.casefold()
    if not is_known_name(clean):
        return False
    if raw[:1].isupper():
        return True
    return clean not in _load_dict()


def resolve_pronoun_candidate(pronoun: str, candidates: list[str]) -> str | None:
    """Pick the best context candidate matching a pronoun's gender and number rules.

    Uses `get_pronoun_info()` + `name_gender()` on each candidate's first token:
    - `her`/`she`/`hers`/`herself` prefers a candidate whose first name is female.
    - `him`/`he`/`his`/`himself` prefers a candidate whose first name is male.
    - `it`/`its`/`itself` prefers a non-person (unknown-name) entity.
    - `they`/`them`/`their`/`themselves` matches plural or falls back to most recent.
    Falls back cleanly to the most recent candidate whose gender doesn't strictly conflict.
    """
    info = get_pronoun_info(pronoun)
    clean_cands = [c.strip() for c in candidates if c and c.strip()]
    if not info or not clean_cands:
        return None
    want_gender = info.get("gender", "any")
    want_num = info.get("number", "sg")

    if want_gender in {"female", "male"}:
        # 1. Strict match on known first-name gender.
        for cand in clean_cands:
            first = cand.split()[0]
            if name_gender(first) == want_gender:
                return cand
        # 2. If none matched explicitly, avoid picking a candidate with the OPPOSITE known gender.
        opposite = "male" if want_gender == "female" else "female"
        for cand in clean_cands:
            first = cand.split()[0]
            if name_gender(first) != opposite:
                return cand
        return None

    if want_gender in {"neutral", "neuter"} and want_num == "sg":
        for cand in clean_cands:
            first = cand.split()[0]
            if not is_name_token(first):
                return cand
        return None

    return clean_cands[0]


def inflect_verb(word: str, form: str = "s") -> str:
    """Return `s` (3sg), `ed` (past), or `ing` (gerund) inflection from built-in lexicon."""
    clean = (word or "").strip().casefold()
    verbs = _load_pos().get("verbs") or {}
    forms = verbs.get(clean)
    if isinstance(forms, list) and len(forms) == 3:
        idx = {"s": 0, "ed": 1, "ing": 2}.get(form, 0)
        return str(forms[idx])
    if form == "s":
        return clean + "es" if clean.endswith(("s", "x", "z", "ch", "sh", "o")) else clean + "s"
    if form == "ed":
        return clean + "d" if clean.endswith("e") else clean + "ed"
    return (clean[:-1] + "ing") if clean.endswith("e") and len(clean) > 2 else clean + "ing"


def is_known_name(word: str) -> bool:
    _load_pos()
    return bool(_NAME_GENDER_CACHE and (word or "").strip().casefold() in _NAME_GENDER_CACHE)


def name_gender(word: str) -> str | None:
    _load_pos()
    return _NAME_GENDER_CACHE.get((word or "").strip().casefold()) if _NAME_GENDER_CACHE else None


def all_names() -> tuple[str, ...]:
    names_obj = _load_pos().get("names") or {}
    out: list[str] = []
    for g_lbl in ("female", "male", "neutral"):
        out.extend(str(n) for n in (names_obj.get(g_lbl) or []))
    return tuple(out)


def lexicon_stats() -> dict[str, int]:
    d = _load_dict()
    p = _load_pos()
    names_obj = p.get("names") or {}
    return {
        "dictionary_entries": len(d),
        "nouns": len(p.get("nouns") or ()),
        "verbs": len(p.get("verbs") or ()),
        "adjectives": len(p.get("adjectives") or ()),
        "adverbs": len(p.get("adverbs") or ()),
        "pronouns": len(p.get("pronouns") or ()),
        "names": sum(len(names_obj.get(k) or ()) for k in ("female", "male", "neutral")),
        "phrases": len(p.get("phrases") or ()),
    }


def describe_word_usage(word: str, pos: str) -> str:
    """Explain how to use an unfamiliar word grammatically given its POS."""
    p = (pos or "unknown").casefold()
    if p == "noun":
        return f"Use **`{word}`** as a naming word (subject/object), e.g., *\"the {word}\"* or *\"a {word}\"* (if countable)."
    if p == "pronoun":
        info = get_pronoun_info(word)
        if info:
            return (
                f"**`{word}`** is a {info['category']} pronoun "
                f"(person `{info['person']}`, number `{info['number']}`, gender `{info['gender']}`, case `{info['case']}`)."
            )
        return f"Use **`{word}`** in place of a previously mentioned noun or person from context."
    if p == "verb":
        s_form = inflect_verb(word, "s")
        ed_form = inflect_verb(word, "ed")
        return f"Use **`{word}`** as an action word (never *\"a {word}\"*), e.g., *\"to {word}\"*, *\"{s_form}\"*, or *\"{ed_form}\"*."
    if p == "adjective":
        return f"Use **`{word}`** to describe a noun, e.g., *\"a {word} moment\"* or *\"it feels {word}\"*."
    if p == "adverb":
        return f"Use **`{word}`** to modify a verb or adjective, e.g., *\"moved {word}\"*."
    if p == "phrase":
        return f"Use **`{word}`** as a complete expression/idiom rather than splitting it word-by-word."
    return f"Part of speech: **`{p}`**."
