"""TextRank extractive summarisation (build-plan §9.1, §10, §14).

Uses numpy power iteration over a sentence cosine-overlap similarity graph.
Used for both "what did we talk about" (last 20 turns) and >500-word inputs.
"""

from __future__ import annotations

import math
import re
from collections import Counter

import numpy as np

from assistant.nlp.stemmer import stemmed_tokens

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?।])\s+|\n+")
_STOPWORDS = frozenset(
    {
        "the", "and", "is", "are", "was", "were", "a", "an", "of", "to", "in",
        "on", "for", "with", "that", "this", "it", "be", "as", "by", "at", "or",
        "from", "but", "not", "you", "your", "i", "my", "me", "we", "our",
    }
)


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE_SPLIT_RE.split(text.strip()) if len(s.strip()) >= 3]


def _sentence_vec(sentence: str, language: str = "en") -> Counter[str]:
    toks = [t for t in stemmed_tokens(sentence, language) if t not in _STOPWORDS and len(t) >= 2]
    return Counter(toks)


def _cosine(a: Counter[str], b: Counter[str]) -> float:
    if not a or not b:
        return 0.0
    common = set(a.keys()) & set(b.keys())
    if not common:
        return 0.0
    dot = sum(a[k] * b[k] for k in common)
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def textrank_summarize(
    sentences: list[str],
    *,
    top_k: int = 3,
    damping: float = 0.85,
    max_iter: int = 25,
    language: str = "en",
) -> list[str]:
    """Return top_k salient sentences preserving original order."""
    clean = [s.strip() for s in sentences if s and s.strip()]
    if len(clean) <= top_k:
        return clean

    # Cap graph size so >500-word or long logs stay well inside request budget.
    clean = clean[:80]
    n = len(clean)
    vecs = [_sentence_vec(s, language) for s in clean]

    sim = np.zeros((n, n), dtype=np.float64)
    for i in range(n):
        for j in range(i + 1, n):
            score = _cosine(vecs[i], vecs[j])
            if score > 0.0:
                sim[i, j] = score
                sim[j, i] = score

    row_sums = sim.sum(axis=1)
    # Build column-stochastic transition matrix; dangling nodes distribute uniformly.
    trans = np.zeros((n, n), dtype=np.float64)
    for i in range(n):
        if row_sums[i] > 0.0:
            trans[:, i] = sim[i] / row_sums[i]
        else:
            trans[:, i] = 1.0 / n

    ranks = np.full(n, 1.0 / n, dtype=np.float64)
    base = (1.0 - damping) / n
    for _ in range(max_iter):
        next_ranks = base + damping * (trans @ ranks)
        if np.max(np.abs(next_ranks - ranks)) < 1e-6:
            ranks = next_ranks
            break
        ranks = next_ranks

    # Select top_k by score, then sort back into chronological order.
    top_indices = sorted(np.argsort(-ranks)[:top_k].tolist())
    return [clean[i] for i in top_indices]


def summarize_text(text: str, *, top_k: int = 3, language: str = "en") -> list[str]:
    return textrank_summarize(split_sentences(text), top_k=top_k, language=language)


def top_terms(texts: list[str], *, limit: int = 5, language: str = "en") -> list[str]:
    counts: Counter[str] = Counter()
    for text in texts:
        for tok in stemmed_tokens(text, language):
            if tok not in _STOPWORDS and len(tok) >= 3 and not tok.isdigit():
                counts[tok] += 1
    return [term for term, _ in counts.most_common(limit)]
