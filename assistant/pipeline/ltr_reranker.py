"""Tier 3 Linear Pairwise Learning-to-Rank (RankNet-style Logistic LTR, strictly non-NN).

Replaces arbitrary hand-tuned RRF constants with a convex L2-regularized pairwise
ranker `P(d_pos > d_neg) = sigmoid(w · (f_pos - f_neg))` trained once via pure NumPy
over 10 real IR features:
  0. bm25f_norm       (field-weighted BM25F)
  1. char_ngram_cos   (typo/morphological resilience)
  2. rm3_norm         (pseudo-relevance feedback)
  3. ppr_score        (Personalized PageRank multi-hop graph)
  4. svd_cos          (PPMI+SVD semantic similarity)
  5. exact_title_hit  (query topic equals/matches title)
  6. heading_hit      (aspect/query matches heading)
  7. idf_coverage     (fraction of query content terms covered)
  8. proximity_span   (tightness of matched query term window)
  9. answer_type_fit  (WHO->person/name, WHEN->year, WHERE->place, HOW_MANY->number)
"""

from __future__ import annotations

import re
from typing import Any

import numpy as np

from assistant.nlp.lexicon import is_name_token

FEATURE_NAMES: tuple[str, ...] = (
    "bm25f_norm",
    "char_ngram_cos",
    "rm3_norm",
    "ppr_score",
    "svd_cos",
    "exact_title_hit",
    "heading_hit",
    "idf_coverage",
    "proximity_span",
    "answer_type_fit",
)

_YEAR_RE = re.compile(r"\b(?:1[0-9]{3}|20[0-9]{2})\b")
_NUM_RE = re.compile(r"\b\d+(?:[.,]\d+)?\b")
_WHERE_RE = re.compile(r"\b(?:located|situated|capital|city|country|state|continent|born in|found in)\b", re.IGNORECASE)
_WHO_RE = re.compile(r"\b(?:invented|discovered|created|wrote|authored|founded|born|pioneer(?:ed)?|developed|built|designed|scientist|politician|author|poet|president)\b", re.IGNORECASE)
_TWO_WORD_NAME_RE = re.compile(r"\b[A-Z][a-z]{2,}\s+[A-Z][a-z]{2,}\b")
_WORD_RE = re.compile(r"[a-z0-9]{3,}")
_STOP = frozenset({"the", "and", "for", "that", "this", "with", "from", "what", "who", "when", "where", "which", "how", "why", "are", "was", "were", "does", "did", "about"})


def answer_type_compatibility(query: str, text: str) -> float:
    """IBM-Watson-style non-NN answer-type compatibility check."""
    ql = (query or "").strip().casefold()
    t = text or ""
    if re.match(r"^(?:when|what year)\b", ql):
        return 1.0 if _YEAR_RE.search(t) else 0.0
    if re.match(r"^(?:how many|how much|what is the (?:atomic number|population|mass|density|elevation))\b", ql):
        return 1.0 if _NUM_RE.search(t) else 0.0
    if re.match(r"^(?:where|in which)\b", ql):
        return 1.0 if _WHERE_RE.search(t) else 0.0
    if re.match(r"^(?:who)\b", ql):
        has_name = any(is_name_token(w) for w in re.findall(r"[A-Z][a-z]{2,}", t)[:25])
        return 1.0 if (has_name or _TWO_WORD_NAME_RE.search(t) or _WHO_RE.search(t)) else 0.0
    return 0.5


def proximity_score(query_terms: list[str], text: str) -> float:
    """Normalized inverse minimum span covering matched query terms in `text`."""
    if len(query_terms) <= 1:
        return 1.0 if (query_terms and query_terms[0] in (text or "").casefold()) else 0.0
    toks = [t for t in re.findall(r"[a-z0-9]+", (text or "").casefold())]
    positions: dict[str, list[int]] = {}
    qset = set(query_terms)
    for i, tok in enumerate(toks):
        if tok in qset:
            positions.setdefault(tok, []).append(i)
    if len(positions) <= 1:
        return 0.25 if positions else 0.0
    # Compute span from earliest to latest nearest matched occurrences.
    all_pos = sorted(p for lst in positions.values() for p in lst[:3])
    min_span = all_pos[-1] - all_pos[0] + 1
    best_cov = len(positions) / len(qset)
    tightness = max(0.1, min(1.0, (len(positions) * 2.5) / max(1, min_span)))
    return round(best_cov * tightness, 4)


def extract_ltr_features(
    query: str,
    topic: str,
    row: dict[str, Any],
    *,
    bm25f_norm: float,
    char_cos: float,
    rm3_norm: float,
    ppr_score: float,
    svd_cos: float,
    matched_headings: set[str],
) -> np.ndarray:
    title = str(row.get("title") or "")
    heading = str(row.get("heading") or "")
    body = str(row.get("body") or row.get("summary") or "")
    hay = f"{title} {heading} {body}".casefold()

    topic_l = topic.strip().casefold()
    exact_title = 1.0 if (topic_l and title.strip().casefold() == topic_l) else (0.5 if (topic_l and topic_l in title.casefold()) else 0.0)
    head_hit = 1.0 if heading.strip().casefold() in matched_headings else 0.0

    q_terms = [t for t in _WORD_RE.findall(f"{topic} {query}".casefold()) if t not in _STOP]
    q_uniq = list(dict.fromkeys(q_terms))
    cov = (sum(1 for t in q_uniq if t in hay) / len(q_uniq)) if q_uniq else 0.0
    prox = proximity_score(q_uniq, hay)
    atype = answer_type_compatibility(query, f"{title} {heading} {body[:500]}")

    return np.array(
        [bm25f_norm, char_cos, rm3_norm, ppr_score, svd_cos, exact_title, head_hit, cov, prox, atype],
        dtype=np.float64,
    )


# Synthetic feature-space preference pairs (strictly disjoint from any eval corpus).
# Encoding domain priors: exact title + heading + BM25F + answer_type + proximity + PPR + char-ngram.
_SYNTHETIC_PAIRS: tuple[tuple[list[float], list[float]], ...] = (
    # Strong title/BM25F/coverage beats loose body mention.
    ([0.95, 0.70, 0.90, 0.85, 0.50, 1.0, 0.0, 0.90, 0.85, 0.5], [0.25, 0.20, 0.30, 0.20, 0.20, 0.0, 0.0, 0.40, 0.20, 0.5]),
    # Exact heading match beats same-article unrelated heading.
    ([0.70, 0.55, 0.65, 0.60, 0.40, 1.0, 1.0, 0.80, 0.75, 0.5], [0.65, 0.50, 0.60, 0.55, 0.35, 1.0, 0.0, 0.60, 0.50, 0.5]),
    # Answer-type match (e.g. WHEN has year, WHO has name) beats keyword bag lacking answer type!
    ([0.65, 0.50, 0.60, 0.50, 0.30, 0.5, 0.0, 0.70, 0.70, 1.0], [0.75, 0.55, 0.70, 0.50, 0.30, 0.5, 0.0, 0.70, 0.60, 0.0]),
    # Typo recovery via char_ngram cosine beats zero-hit doc.
    ([0.10, 0.80, 0.15, 0.40, 0.20, 0.0, 0.0, 0.30, 0.40, 0.5], [0.10, 0.12, 0.10, 0.10, 0.05, 0.0, 0.0, 0.10, 0.10, 0.5]),
    # Multi-hop PPR bridge passage beats distractor with low PPR.
    ([0.30, 0.20, 0.45, 0.95, 0.55, 0.0, 0.0, 0.40, 0.50, 0.5], [0.30, 0.20, 0.20, 0.10, 0.15, 0.0, 0.0, 0.35, 0.25, 0.5]),
    # Proximity span beats scattered term occurrences.
    ([0.60, 0.45, 0.55, 0.50, 0.35, 0.5, 0.0, 0.80, 0.95, 0.5], [0.60, 0.45, 0.55, 0.50, 0.35, 0.5, 0.0, 0.80, 0.15, 0.5]),
    # SVD semantic fit breaks ties when lexical signals are equal.
    ([0.50, 0.40, 0.50, 0.50, 0.85, 0.5, 0.0, 0.60, 0.60, 0.5], [0.50, 0.40, 0.50, 0.50, 0.10, 0.5, 0.0, 0.60, 0.60, 0.5]),
)


class LinearPairwiseLTR:
    """Convex L2-regularized pairwise logistic reranker (pure NumPy)."""

    def __init__(self, pairs: tuple[tuple[list[float], list[float]], ...] = _SYNTHETIC_PAIRS) -> None:
        self.weights = self._fit(pairs)

    @staticmethod
    def _fit(
        pairs: tuple[tuple[list[float], list[float]], ...],
        *,
        epochs: int = 240,
        lr: float = 0.8,
        l2: float = 0.02,
    ) -> np.ndarray:
        diffs = np.array(
            [np.array(pos, dtype=np.float64) - np.array(neg, dtype=np.float64) for pos, neg in pairs],
            dtype=np.float64,
        )
        n_pairs, n_feat = diffs.shape
        w = np.ones(n_feat, dtype=np.float64) * 0.2
        for _ in range(epochs):
            z = np.clip(diffs @ w, -20.0, 20.0)
            # P(pos > neg) = sigmoid(z); gradient of -log(sigmoid(z)) is -(1 - sigmoid(z)) * diff
            err = 1.0 / (1.0 + np.exp(z))
            grad = -(diffs.T @ err) / n_pairs + l2 * w
            w -= lr * grad
        # Keep learned feature weights non-negative for monotonic IR stability.
        w = np.maximum(w, 0.05)
        total = float(w.sum()) or 1.0
        return w / total

    def score(self, feats: np.ndarray) -> float:
        return float(feats @ self.weights)


_DEFAULT_LTR: LinearPairwiseLTR | None = None


def get_ltr_reranker() -> LinearPairwiseLTR:
    global _DEFAULT_LTR
    if _DEFAULT_LTR is None:
        _DEFAULT_LTR = LinearPairwiseLTR()
    return _DEFAULT_LTR


def rank_rows_ltr(
    query: str,
    topic: str,
    rows: list[dict[str, Any]],
    *,
    bm25f_map: dict[str, float],
    char_map: dict[str, float],
    rm3_map: dict[str, float],
    ppr_map: dict[str, float],
    svd_map: dict[str, float],
    matched_headings: list[str],
    doc_id_fn: Any | None = None,
) -> list[str]:
    """Return doc_ids ordered by learned pairwise LTR score over all 10 IR signals."""
    if not rows:
        return []
    ltr = get_ltr_reranker()
    mh_set = {h.strip().casefold() for h in matched_headings}

    def _norm_map(m: dict[str, float]) -> dict[str, float]:
        mx = max(m.values()) if m else 0.0
        return {k: (v / mx if mx > 1e-9 else 0.0) for k, v in m.items()}

    nb, nc, nr, nppr, ns = _norm_map(bm25f_map), _norm_map(char_map), _norm_map(rm3_map), _norm_map(ppr_map), _norm_map(svd_map)
    scored: list[tuple[float, str]] = []
    for i, r in enumerate(rows):
        did = str(doc_id_fn(r)) if doc_id_fn is not None else f"{r.get('title', '')}#{r.get('section_idx', i)}"
        feats = extract_ltr_features(
            query,
            topic,
            r,
            bm25f_norm=nb.get(did, 0.0),
            char_cos=nc.get(did, 0.0),
            rm3_norm=nr.get(did, 0.0),
            ppr_score=nppr.get(did, 0.0),
            svd_cos=ns.get(did, 0.0),
            matched_headings=mh_set,
        )
        scored.append((ltr.score(feats), did))
    scored.sort(key=lambda kv: (-kv[0], kv[1]))
    return [did for _, did in scored]
