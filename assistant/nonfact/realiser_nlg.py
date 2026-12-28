"""Tier 3 Classical NLG: Proposition-to-Text Aggregation, REG, PCFG Over-Generate & Rank, Compression.

Strictly non-neural (Reiter & Dale 1997 / Barzilay & Lapata 2008):
1. Clause aggregation: merges atomic `(entity, relation, value, unit)` propositions
   sharing the same subject instead of emitting repetitive single-fact sentences.
2. Referring Expression Generation (REG): cycles full entity name -> gender/number
   pronoun (`assistant.nlp.lexicon`) -> definite NP (`the topic`) across sentences.
3. PCFG-style Over-Generate & Rank: produces multiple valid syntactic realizations
   and scores them with our already-loaded Modified Kneser-Ney / PPM-D LM + entity-grid coherence.
4. Clause-aware compression: trims parentheticals/trailing qualifiers before slicing mid-sentence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

from assistant.nlp.lexicon import is_name_token, name_gender
from assistant.nonfact.coherence import entity_grid_coherence
from assistant.nonfact.story_library import FluencyRanker


@dataclass(frozen=True)
class Proposition:
    entity: str
    relation: str
    value: str
    unit: str = ""
    source: str = ""

    def formatted_value(self) -> str:
        v = self.value.strip()
        return f"{v} {self.unit.strip()}".strip() if self.unit.strip() else v


def _referring_expr(entity: str, mention_idx: int) -> str:
    """REG: mention 0 = full name, mention 1 = pronoun (when safe), mention 2+ = alternating NP."""
    clean = entity.strip()
    if not clean or mention_idx == 0:
        return clean
    first = clean.split()[0]
    if is_name_token(first):
        g = name_gender(first)
        if mention_idx % 2 == 1:
            if g == "female":
                return "She"
            if g == "male":
                return "He"
            return "They"
        return clean
    if mention_idx % 2 == 1:
        # Plural heuristic if trailing s (not ss).
        if clean.casefold().endswith("s") and not clean.casefold().endswith("ss") and len(clean.split()) == 1:
            return "They"
        return "It"
    return f"the {clean}" if not clean.casefold().startswith(("the ", "a ", "an ")) else clean


def _join_clauses(items: Sequence[str]) -> str:
    vals = [x.strip() for x in items if x.strip()]
    if not vals:
        return ""
    if len(vals) == 1:
        return vals[0]
    if len(vals) == 2:
        return f"{vals[0]} and {vals[1]}"
    return ", ".join(vals[:-1]) + f", and {vals[-1]}"


def _predicate_phrase(rel: str, val: str, *, plural: bool = False) -> str:
    r = rel.strip().replace("_", " ").casefold()
    have = "have" if plural else "has"
    be = "are" if plural else "is"
    if r in {"is", "are", "was", "were"}:
        return f"{r} **{val}**"
    if r in {"capital", "symbol", "atomic number", "number", "phase", "category", "author", "inventor", "creator", "founder"}:
        return f"{have} {r} **{val}**"
    if r in {"located in", "location", "born in"}:
        return f"{be} {r} **{val}**"
    if r in {"melt", "melting point", "boil", "boiling point", "density", "atomic mass", "elevation", "population", "radius"}:
        return f"{have} a {r} of **{val}**"
    return f"{have} {r} **{val}**"


def _candidate_realisations(entity: str, props: Sequence[Proposition], mention_idx: int) -> list[str]:
    """Small PCFG-style production bank generating diverse valid English realizations."""
    ref = _referring_expr(entity, mention_idx)
    plural = ref == "They"
    phrases = [_predicate_phrase(p.relation, p.formatted_value(), plural=plural) for p in props]
    joined = _join_clauses(phrases)
    # Candidate 1: aggregated canonical SVO clause.
    cands = [f"{ref} {joined}."]
    # Candidate 2: appositive / topic-fronted form (when >= 2 props).
    if len(props) >= 2:
        p0, rest = props[0], props[1:]
        r0 = p0.relation.replace("_", " ").casefold()
        rest_j = _join_clauses([_predicate_phrase(p.relation, p.formatted_value(), plural=plural) for p in rest])
        cands.append(f"With {r0} **{p0.formatted_value()}**, {ref if ref == entity else ref.lower()} {rest_j}.")
        cands.append(f"{ref} {phrases[0]}; additionally, {_referring_expr(entity, mention_idx + 1).lower()} {rest_j}.")
    else:
        p0 = props[0]
        r0 = p0.relation.replace("_", " ").casefold()
        if mention_idx == 0:
            cands.append(f"The {r0} of **{entity}** is **{p0.formatted_value()}**.")
            cands.append(f"For **{entity}**, {r0} is **{p0.formatted_value()}**.")
        else:
            poss = {"She": "Her", "He": "His", "They": "Their", "It": "Its"}.get(ref, f"{ref}'s")
            cands.append(f"{poss} {r0} is **{p0.formatted_value()}**.")
            cands.append(f"For {ref.lower()}, {r0} is **{p0.formatted_value()}**.")
    return cands


def compress_to_word_budget(text: str, max_words: int) -> str:
    """Classical clause-aware sentence compression: drop parentheticals & trailing clauses cleanly."""
    clean = re.sub(r"\s+", " ", (text or "")).strip()
    if max_words <= 0 or len(clean.split()) <= max_words:
        return clean
    # Step 1: drop bracketed/parenthetical asides.
    no_paren = re.sub(r"\s*\([^)]{1,140}\)", "", clean)
    no_paren = re.sub(r"\s+", " ", no_paren).strip()
    if len(no_paren.split()) <= max_words:
        return no_paren
    # Step 2: drop trailing non-essential clauses after semicolons/em-dashes per sentence.
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", no_paren) if s.strip()]
    trimmed: list[str] = []
    used = 0
    for s in sents:
        core = re.split(r"\s*(?:;|—|,\s+(?:which|while|whereas|although|including|especially))\s*", s, maxsplit=1)[0].strip()
        if core and not core.endswith((".", "!", "?")):
            core += "."
        wc = len(core.split())
        if used + wc <= max_words:
            trimmed.append(core)
            used += wc
        elif not trimmed:
            words = core.split()[:max_words]
            trimmed.append(" ".join(words).rstrip(" ,;:-") + ".")
            break
        else:
            break
    return " ".join(trimmed).strip()


def realise_propositions(
    propositions: Sequence[Proposition],
    *,
    prev_text: str = "",
    max_words: int | None = None,
    use_lm: bool = True,
) -> str:
    """Group atomic propositions by entity, aggregate clauses, apply REG, and rank N-best via LM + coherence."""
    if not propositions:
        return ""
    grouped: dict[str, list[Proposition]] = {}
    for p in propositions:
        ent = p.entity.strip()
        if ent and p.relation.strip() and p.value.strip():
            grouped.setdefault(ent, []).append(p)
    if not grouped:
        return ""

    ranker = FluencyRanker() if use_lm else None
    sentences: list[str] = []
    ctx = prev_text.strip()
    for ent_idx, (ent, ent_props) in enumerate(grouped.items()):
        # Split large entity bundles into balanced sentences (max 3 aggregated clauses each).
        for chunk_i in range(0, len(ent_props), 3):
            chunk = ent_props[chunk_i : chunk_i + 3]
            mention_idx = 0 if chunk_i == 0 else (chunk_i // 3)
            # If entity already appeared in previous text, allow pronoun/definite NP on first sentence.
            if chunk_i == 0 and ent_idx == 0 and ctx and ent.casefold() in ctx.casefold():
                mention_idx = 1
            cands = _candidate_realisations(ent, chunk, mention_idx)
            if len(cands) == 1:
                best = cands[0]
            else:
                def _score(cand: str) -> float:
                    lm_sc = ranker.score_candidate(cand, used_tokens=[], used_bigrams=set()) if ranker is not None else 0.0
                    coh_sc = entity_grid_coherence([ctx, cand]) if ctx else 0.0
                    # Gentle preference for concise non-redundant phrasing.
                    len_pen = 0.002 * max(0, len(cand.split()) - 28)
                    return lm_sc + 0.35 * coh_sc - len_pen

                best = max(cands, key=_score)
            sentences.append(best)
            ctx = best

    out = " ".join(sentences).strip()
    if max_words is not None and max_words > 0:
        out = compress_to_word_budget(out, max_words)
    return out
