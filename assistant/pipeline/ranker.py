"""Candidate sentence generation, two hard gates, and multi-scorer ranking (§8.9)."""

from __future__ import annotations

from typing import Any

import math
import re
from dataclasses import dataclass

from assistant.nlp.stemmer import stemmed_tokens
from assistant.nlp.wordnet_lite import expand_query_terms
from assistant.pipeline.claims import (
    sanitize_external_text,
    split_claims,
    verify_claim_against_passage,
)

_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
_STOPWORDS = frozenset(
    {
        "the", "and", "is", "are", "was", "were", "a", "an", "of", "to", "in",
        "on", "for", "with", "that", "this", "it", "be", "as", "by", "at", "or",
        "who", "what", "when", "where", "which", "how", "did", "does", "do",
    }
)

# Normalised [0, 1] weights calibrated as Milestone 3 baseline (re-calibrated in M5 with PPM/KN).
DEFAULT_WEIGHTS = {
    "R": 0.50,  # Retrieval relevance (BM25 / IDF overlap)
    "N": 0.10,  # Word-level fluency baseline (upgraded to modified Kneser-Ney in M5)
    "P": 0.10,  # Character-level fluency baseline (upgraded to PPM-D in M5)
    "V": 0.20,  # Semantic overlap baseline (WordNet expansion; PPMI+SVD in M5)
    "G": 0.10,  # Grammaticality baseline
}


@dataclass(frozen=True)
class RankedCandidate:
    text: str
    score: float
    terms: dict[str, float]
    passed_claim_gate: bool
    passed_constraint_gate: bool
    rejection_reasons: tuple[str, ...]
    injection_flagged: bool


def split_passage_sentences(passage: str, *, max_sentences: int = 20) -> list[str]:
    clean = re.sub(r"\s+", " ", passage or "").strip()
    if not clean:
        return []
    sents = [s.strip() for s in _SENT_SPLIT_RE.split(clean) if len(s.strip()) >= 15]
    return sents[:max_sentences]


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


def _score_relevance(query: str, candidate: str, *, expand: bool = False) -> float:
    q_toks = {t for t in stemmed_tokens(query, "en") if t not in _STOPWORDS and len(t) >= 2}
    c_toks = stemmed_tokens(candidate, "en")
    if not q_toks or not c_toks:
        return 0.0
    c_set = set(c_toks)
    if expand:
        q_set = expand_query_terms(q_toks)
    else:
        q_set = q_toks

    hits = 0.0
    for term in q_set:
        if term in c_set:
            # Prefer exact verb/content matches slightly higher than synonym expansions.
            hits += 1.0 if term in q_toks else 0.75
    denom = max(1.0, len(q_toks))
    # Also boost substring match of unstemmed high-signal query verbs (e.g. "invented", "patented", "discovered").
    q_low = query.casefold()
    c_low = candidate.casefold()
    bonus = 0.0
    for kw, equivalents in (
        ("invent", ("invent", "patent", "credit")),
        ("discover", ("discover", "identif", "isolat")),
        ("capital", ("capital", "seat of government")),
        ("born", ("born", "birth")),
        ("symbol", ("symbol",)),
        ("atomic number", ("atomic number",)),
        ("end", ("end", "ended", "surrender")),
        ("first", ("first",)),
    ):
        if kw in q_low and any(eq in c_low for eq in equivalents):
            bonus += 0.35
    return _clamp01((hits / denom) * 0.75 + bonus)


def _score_word_fluency(candidate: str) -> float:
    words = candidate.split()
    if len(words) < 4:
        return 0.2
    # Reward clean sentence length (8–32 words) and low word repetition.
    unique_ratio = len({w.casefold() for w in words}) / len(words)
    len_score = 1.0 if 8 <= len(words) <= 32 else max(0.3, 1.0 - abs(len(words) - 20) / 40.0)
    return _clamp01(0.55 * unique_ratio + 0.45 * len_score)


def _score_char_fluency(candidate: str) -> float:
    if not candidate:
        return 0.0
    printable = sum(1 for ch in candidate if ch.isprintable()) / len(candidate)
    letters = [ch.casefold() for ch in candidate if ch.isalpha()]
    if not letters:
        return 0.2
    vowel_ratio = sum(1 for ch in letters if ch in "aeiou") / len(letters)
    # Normal English prose has ~0.35–0.44 vowel fraction.
    v_score = max(0.0, 1.0 - abs(vowel_ratio - 0.38) * 3.0)
    return _clamp01(0.5 * printable + 0.5 * v_score)


def _score_grammaticality(candidate: str) -> float:
    s = candidate.strip()
    if not s:
        return 0.0
    score = 0.2
    if s[0].isupper():
        score += 0.25
    if s[-1] in ".!?":
        score += 0.25
    if s.count("(") == s.count(")") and s.count('"') % 2 == 0:
        score += 0.2
    if "  " not in s:
        score += 0.1
    return _clamp01(score)


def rank_candidates(
    query: str,
    passage: str,
    *,
    max_candidates: int = 5,
    max_words: int = 120,
    weights: dict[str, float] | None = None,
    ppm_model: Any = None,
    kn_model: Any = None,
    vectors: Any = None,
) -> tuple[RankedCandidate | None, list[RankedCandidate], bool]:
    """Generate 3–5 sentence candidates, apply two hard gates, and rank survivors.

    Uses optional eval-gated PPM-D (`ppm_model`), Modified Kneser-Ney (`kn_model`),
    and PPMI+SVD (`vectors`) when supplied; otherwise falls back to lightweight
    classical baselines. Returns (winner_or_None, all_evaluated_candidates, any_injection_flagged).
    """
    scan = sanitize_external_text(passage)
    raw_sents = split_passage_sentences(scan.sanitized, max_sentences=25)
    if not raw_sents:
        return None, [], scan.flagged

    # Pre-select top sentences by quick relevance + keep opening sentence for context.
    scored_pre = sorted(
        enumerate(raw_sents),
        key=lambda iv: _score_relevance(query, iv[1], expand=True),
        reverse=True,
    )
    selected_indices: list[int] = []
    for idx, _ in scored_pre[:max_candidates]:
        selected_indices.append(idx)
    if 0 not in selected_indices and len(selected_indices) < max_candidates:
        selected_indices.append(0)
    candidate_texts = [raw_sents[i] for i in sorted(set(selected_indices))[:max_candidates]]

    w = weights or DEFAULT_WEIGHTS
    evaluated: list[RankedCandidate] = []
    for cand in candidate_texts:
        # Gate 1: claim-level support against the bound passage (hard gate!)
        claims = split_claims(cand)
        gate_reasons: list[str] = []
        claim_ok = True
        for cl in claims:
            check = verify_claim_against_passage(cl, scan.sanitized)
            if not check.supported:
                claim_ok = False
                gate_reasons.extend(check.reasons)

        # Gate 2: constraint satisfaction (length, non-empty, no unredacted script tags)
        constraint_ok = True
        if len(cand.split()) > max_words:
            constraint_ok = False
            gate_reasons.append(f"exceeds_max_words:{max_words}")
        if "<script" in cand.casefold():
            constraint_ok = False
            gate_reasons.append("unsafe_html_script")

        r_score = _score_relevance(query, cand, expand=False)
        n_score = kn_model.fluency_score(cand) if kn_model is not None else _score_word_fluency(cand)
        p_score = ppm_model.fluency_score(cand) if ppm_model is not None else _score_char_fluency(cand)
        if vectors is not None:
            v_score = _clamp01(0.5 * _score_relevance(query, cand, expand=True) + 0.5 * vectors.sentence_similarity(query, cand))
        else:
            v_score = _score_relevance(query, cand, expand=True)
        g_score = _score_grammaticality(cand)
        total = (
            w["R"] * r_score
            + w["N"] * n_score
            + w["P"] * p_score
            + w["V"] * v_score
            + w["G"] * g_score
        )
        evaluated.append(
            RankedCandidate(
                text=cand,
                score=round(total, 4),
                terms={
                    "R": round(r_score, 3),
                    "N": round(n_score, 3),
                    "P": round(p_score, 3),
                    "V": round(v_score, 3),
                    "G": round(g_score, 3),
                },
                passed_claim_gate=claim_ok,
                passed_constraint_gate=constraint_ok,
                rejection_reasons=tuple(dict.fromkeys(gate_reasons)),
                injection_flagged=scan.flagged,
            )
        )

    survivors = [c for c in evaluated if c.passed_claim_gate and c.passed_constraint_gate]
    survivors.sort(key=lambda c: c.score, reverse=True)
    winner = survivors[0] if survivors else None
    evaluated.sort(key=lambda c: (c.passed_claim_gate and c.passed_constraint_gate, c.score), reverse=True)
    return winner, evaluated, scan.flagged


def rank_multi_sentences(
    query: str,
    passage: str,
    *,
    target_sentences: int = 3,
    max_words: int = 320,
    weights: dict[str, float] | None = None,
    ppm_model: Any = None,
    kn_model: Any = None,
    vectors: Any = None,
) -> tuple[str, list[RankedCandidate], bool]:
    """Select multiple claim-verified sentences fitting target_sentences and max_words.

    Gives richer Wikipedia answers when allowed instead of clipping to a single sentence.
    """
    winner, evaluated, flagged = rank_candidates(
        query,
        passage,
        max_candidates=max(5, target_sentences + 3),
        max_words=min(200, max(80, max_words)),
        weights=weights,
        ppm_model=ppm_model,
        kn_model=kn_model,
        vectors=vectors,
    )
    if winner is None:
        return "", evaluated, flagged

    survivors = [c for c in evaluated if c.passed_claim_gate and c.passed_constraint_gate]
    # Also scan full passage ordering to pull clean supporting context without repeating.
    scan = sanitize_external_text(passage)
    all_sents = split_passage_sentences(scan.sanitized, max_sentences=30)
    chosen: list[str] = []
    seen_low: set[str] = set()
    used_words = 0

    for cand in survivors:
        if len(chosen) >= target_sentences:
            break
        key = cand.text.casefold()
        if key in seen_low or key.startswith(("this article is about", "for other uses")):
            continue
        wc = len(cand.text.split())
        if chosen and used_words + wc > max_words:
            break
        chosen.append(cand.text)
        seen_low.add(key)
        used_words += wc

    # If still under target_sentences and budget allows, append crisp lead context sentences.
    if len(chosen) < target_sentences and all_sents:
        for sent in all_sents:
            if len(chosen) >= target_sentences:
                break
            key = sent.casefold()
            if key in seen_low or key.startswith(("this article is about", "for other uses")):
                continue
            wc = len(sent.split())
            if used_words + wc > max_words:
                break
            chosen.append(sent)
            seen_low.add(key)
            used_words += wc

    return " ".join(chosen).strip(), evaluated, flagged


def suggest_tuned_weights(
    feedback_summary: dict[str, dict[str, int]],
    *,
    base_weights: dict[str, float] | None = None,
    max_drift: float = 0.05,
) -> dict[str, float]:
    """Bounded, eval-gated weight proposal from local feedback counts (never mutates defaults)."""
    base = dict(base_weights or DEFAULT_WEIGHTS)
    pos = sum(int(v.get("positive", 0)) for v in feedback_summary.values())
    neg = sum(int(v.get("negative", 0)) for v in feedback_summary.values())
    total = pos + neg
    if total < 5:
        return base
    # Negative bias slightly raises retrieval grounding (R) and semantic overlap (V).
    pressure = max(-1.0, min(1.0, (neg - pos) / max(1, total)))
    drift = round(pressure * max_drift, 4)
    proposed = {
        "R": max(0.05, base.get("R", 0.50) + drift),
        "N": max(0.02, base.get("N", 0.10) - drift * 0.25),
        "P": max(0.02, base.get("P", 0.10) - drift * 0.25),
        "V": max(0.05, base.get("V", 0.20) + drift * 0.25),
        "G": max(0.02, base.get("G", 0.10) - drift * 0.25),
    }
    norm = sum(proposed.values()) or 1.0
    return {k: round(v / norm, 4) for k, v in proposed.items()}
