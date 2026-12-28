"""POS-based Shallow Dependency / SVO Triple Parser (zero neural networks).

Uses POS tags from `assistant.nlp.lexicon`, verb inflection awareness, and canonical
relation normalization (creator/inventor, capital, location, attribute, definition,
comparison, weather) so paraphrased sentence orders yield the exact same triple:
- "What is the melting point of iron?"  -> query(entity="iron", attr="melt")
- "Iron's melting point?"               -> query(entity="iron", attr="melt")
- "At what temperature does iron melt?" -> query(entity="iron", attr="melt")
- "Who built the telephone?"            -> query(entity="telephone", rel="creator")
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from assistant.nlp.lexicon import lookup_pos

_TOK_RE = re.compile(r"[A-Za-z0-9]+(?:'s)?|[?.!,]")
_PREP_WORDS = frozenset({"of", "in", "for", "at", "from", "to", "about", "by", "on", "with", "between", "around", "near"})
_DET_AUX = frozenset({"the", "a", "an", "is", "are", "was", "were", "do", "does", "did", "can", "could", "would", "should", "be", "been", "please"})

_REL_CANON: dict[str, tuple[str, ...]] = {
    "inventor": ("invent", "invented", "inventor", "create", "created", "creator", "creater", "build", "built", "develop", "developed", "design", "designed", "make", "made", "author", "authored", "write", "wrote", "compose", "composed"),
    "discoverer": ("discover", "discovered", "discoverer", "find", "found", "isolate", "isolated", "identify", "identified"),
    "capital": ("capital",),
    "population": ("population", "inhabitants", "residents", "populous"),
    "location": ("located", "situated", "found", "place", "country", "state", "city"),
    "definition": ("define", "definition", "meaning", "mean", "means"),
    "comparison": ("compare", "contrast", "difference", "differences", "versus", "vs"),
    "weather": ("weather", "wheater", "weater", "forecast", "temperature", "rain", "humidity"),
}

_ATTR_CANON: dict[str, tuple[str, ...]] = {
    "melt": ("melt", "melts", "melting"),
    "boil": ("boil", "boils", "boiling"),
    "mass": ("mass", "weight", "heavy", "heaviest"),
    "density": ("density", "dense", "densest"),
    "symbol": ("symbol",),
    "number": ("number",),
    "radius": ("radius", "size"),
    "elevation": ("elevation", "height", "tall", "high"),
    "birth_date": ("born", "birth", "birthday"),
}


@dataclass(frozen=True)
class SVOTriple:
    subject: str = ""
    predicate: str = ""
    obj: str = ""
    canonical_rel: str = "unknown"
    attr: str = ""
    prep_phrases: dict[str, str] = field(default_factory=dict)
    question_type: str = "declarative"

    def to_dict(self) -> dict[str, object]:
        return {
            "subject": self.subject,
            "predicate": self.predicate,
            "obj": self.obj,
            "canonical_rel": self.canonical_rel,
            "attr": self.attr,
            "prep_phrases": dict(self.prep_phrases),
            "question_type": self.question_type,
        }


def _detect_qtype(raw: str) -> str:
    low = raw.strip().casefold()
    m = re.match(r"^(who|what|when|where|why|which|how)\b", low)
    if m:
        return m.group(1)
    if re.match(r"^(?:is|are|was|were|do|does|did|can|could|would|should)\b", low):
        return "yes_no"
    if re.match(r"^(?:tell|give|show|list|find|define|explain|describe|compare|contrast|check|return)\b", low):
        return "imperative"
    return "declarative"


def _canon_from_tokens(toks_low: list[str], table: dict[str, tuple[str, ...]]) -> str:
    for canon, syns in table.items():
        if any(t in syns for t in toks_low):
            return canon
    return ""


def parse_svo_triple(text: str) -> SVOTriple:
    """Parse an English query/sentence into a normalized SVO + attribute triple."""
    raw = (text or "").strip()
    if not raw:
        return SVOTriple()
    q_type = _detect_qtype(raw)
    toks = [t for t in _TOK_RE.findall(raw) if t not in "?.!,"]
    toks_low = [t.casefold() for t in toks]
    pos_seq = [lookup_pos(t[:-2] if t.endswith("'s") else t) for t in toks]

    # Collect prepositional phrases (`of iron`, `in Delhi`, `for tomorrow`).
    prep_phrases: dict[str, str] = {}
    i = 0
    while i < len(toks):
        low = toks_low[i]
        if low in _PREP_WORDS and i + 1 < len(toks):
            span: list[str] = []
            j = i + 1
            while j < len(toks) and toks_low[j] not in _PREP_WORDS and toks_low[j] not in _DET_AUX | {"and", "or", "point"}:
                span.append(toks[j])
                j += 1
            if span and low not in prep_phrases:
                prep_phrases[low] = " ".join(span)
            i = j
            continue
        i += 1

    # Possessive inversion: "Iron's melting point" -> entity="Iron", attr="melt"
    poss_entity = ""
    for t in toks:
        if t.endswith("'s") and len(t) > 2:
            poss_entity = t[:-2]
            break

    # Detect predicate verb using POS tags & canonical relation dictionary.
    predicate = ""
    for idx, (tok, low, pos) in enumerate(zip(toks, toks_low, pos_seq)):
        if low in _DET_AUX or low in {"who", "what", "when", "where", "why", "which", "how"}:
            continue
        if pos == "verb" or any(low in syns for syns in _REL_CANON.values()) or any(low in syns for syns in _ATTR_CANON.values()):
            predicate = low
            # Prefer explicit action verb over noun-like attr when found later (e.g. "does iron melt").
            if idx >= 1 and toks_low[idx - 1] in {"do", "does", "did", "who"}:
                break

    canonical_rel = _canon_from_tokens(toks_low, _REL_CANON) or "unknown"
    attr = _canon_from_tokens(toks_low, _ATTR_CANON)
    if attr and (
        canonical_rel == "unknown"
        or (canonical_rel == "weather" and not any(t in {"weather", "wheater", "weater", "forecast", "rain", "humidity"} for t in toks_low))
    ):
        canonical_rel = "attribute"

    # Extract entity/subject & object across syntactic shapes:
    # 1. Prepositional "of <entity>" (e.g. "capital of Gujarat", "melting point of iron", "meaning of ephemeral")
    # 2. Possessive "<entity>'s <attr>"
    # 3. Verb-object "<verb> <entity>" ("Who built the telephone?", "does iron melt")
    # 4. Content noun/name fallback
    subj = ""
    obj = ""
    if poss_entity:
        subj = poss_entity
    elif "of" in prep_phrases and canonical_rel in {"capital", "population", "attribute", "definition", "unknown"}:
        subj = prep_phrases["of"]
    elif "about" in prep_phrases:
        subj = prep_phrases["about"]
    elif "in" in prep_phrases and canonical_rel == "weather":
        subj = prep_phrases["in"]
    elif "for" in prep_phrases and canonical_rel == "weather":
        subj = prep_phrases["for"]

    # Check "does <entity> <verb>" / "where is <entity> located"
    if not subj:
        m_aux = re.search(
            r"\b(?:does|did|is|was|are|were)\s+(?:the\s+)?([A-Za-z][A-Za-z0-9\s\-]{1,28}?)\s+(?:melt|boil|located|situated|born|invented|created|discovered|work|live)\b",
            raw,
            re.IGNORECASE,
        )
        if m_aux:
            subj = m_aux.group(1).strip()

    # Check "<predicate> [the] <obj>" ("Who built the telephone", "define resilience")
    if predicate and not obj:
        try:
            p_idx = toks_low.index(predicate)
            rest = [
                toks[k] for k in range(p_idx + 1, len(toks))
                if toks_low[k] not in _DET_AUX and toks_low[k] not in _PREP_WORDS and toks_low[k] not in {"point", "temperature", "value", "mean"}
            ]
            if rest:
                obj = " ".join(rest[:4])
        except ValueError:
            pass

    if not subj and obj:
        subj = obj
        obj = ""
    if not subj:
        content = [
            tok for tok, low, pos in zip(toks, toks_low, pos_seq)
            if low not in _DET_AUX | _PREP_WORDS | {"who", "what", "when", "where", "why", "which", "how", "point", "temperature"}
            and (pos in {"noun", "name", "unknown"} or tok[:1].isupper())
        ]
        if content:
            subj = " ".join(content[:3])

    return SVOTriple(
        subject=subj.strip(),
        predicate=predicate,
        obj=obj.strip(),
        canonical_rel=canonical_rel,
        attr=attr,
        prep_phrases=prep_phrases,
        question_type=q_type,
    )
