"""Tier 1 Classical IR v2: BM25F + char n-gram TF-IDF + RM3 Pseudo-Relevance Feedback.

Strictly non-neural, zero extra heavyweight dependencies (stdlib math + collections).
Improves retrieval recall & precision on paraphrased, typo-noisy, and morphological queries:
1. BM25F: field-weighted saturation scoring (`title` 3.0x, `heading` 2.2x, `first_sentence` 1.6x, `body` 1.0x).
2. Char 3-5 gram TF-IDF cosine: resilient to typos (`photosyntesis`, `modrint`, `wheater`), stems & compounds.
3. RM3 / Rocchio Pseudo-Relevance Feedback: extracts discriminative TF-IDF terms from top pass-1 docs
   and interpolates them with the original query (`alpha * q + (1 - alpha) * feedback`) for pass-2 ranking.
4. WordNet synonym expansion: queries the lazy-loaded offline WordNet graph (`wordnet_lite.expand_query_terms`).
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

from assistant.nlp.stemmer import stem_token
from assistant.nlp.wordnet_lite import expand_query_terms

_WORD_RE = re.compile(r"[a-z0-9]+")
_SENT_FIRST_RE = re.compile(r"^[^.!?\n]{10,260}[.!?]?")
_STOP = frozenset(
    {
        "the", "and", "for", "that", "this", "with", "from", "into", "over", "under",
        "was", "were", "are", "is", "be", "been", "had", "has", "have", "not", "but",
        "what", "when", "where", "which", "who", "whom", "why", "how", "did", "does",
        "do", "can", "could", "would", "should", "will", "just", "about", "there",
        "their", "they", "them", "its", "her", "his", "she", "you", "your", "our",
        "please", "tell", "give", "show", "find", "check", "help", "quick", "hey",
        "hi", "thanks", "possible", "right", "now", "more", "some", "very", "also",
        "main", "info", "information", "question", "wondering",
    }
)


def tokenize_stemmed(text: str) -> list[str]:
    out: list[str] = []
    for tok in _WORD_RE.findall((text or "").casefold()):
        if len(tok) < 2 or tok in _STOP:
            continue
        out.append(stem_token(tok))
    return out


def char_ngrams(text: str, *, lo: int = 3, hi: int = 5) -> Counter[str]:
    clean = re.sub(r"\s+", " ", (text or "").casefold()).strip()
    clean = f" {clean} "
    counts: Counter[str] = Counter()
    for n in range(lo, hi + 1):
        if len(clean) < n:
            continue
        for i in range(len(clean) - n + 1):
            gram = clean[i : i + n]
            if not gram.strip():
                continue
            counts[gram] += 1
    return counts


def _cosine_counter(a: dict[str, float], b: dict[str, float]) -> float:
    if not a or not b:
        return 0.0
    if len(a) > len(b):
        a, b = b, a
    dot = sum(v * b[k] for k, v in a.items() if k in b)
    if dot <= 0.0:
        return 0.0
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    return dot / (na * nb) if (na > 0.0 and nb > 0.0) else 0.0


@dataclass(frozen=True)
class ScoredDoc:
    doc_id: str
    row: dict[str, Any]
    bm25f: float
    char_cos: float
    rm3: float
    combined: float


def _doc_fields(row: dict[str, Any]) -> dict[str, list[str]]:
    title = str(row.get("title") or "")
    heading = str(row.get("heading") or "")
    body = str(row.get("body") or row.get("summary") or "")
    m_first = _SENT_FIRST_RE.match(body.strip())
    first_sent = m_first.group(0) if m_first else body[:220]
    return {
        "title": tokenize_stemmed(title),
        "heading": tokenize_stemmed(heading),
        "first_sentence": tokenize_stemmed(first_sent),
        "body": tokenize_stemmed(body),
    }


def _compute_bm25f_scores(
    q_weights: dict[str, float],
    docs_fields: list[dict[str, list[str]]],
    *,
    field_weights: dict[str, float] | None = None,
    k1: float = 1.4,
    b: float = 0.65,
) -> list[float]:
    fw = field_weights or {"title": 3.0, "heading": 2.2, "first_sentence": 1.6, "body": 1.0}
    n_docs = len(docs_fields)
    if n_docs == 0 or not q_weights:
        return [0.0] * n_docs

    # Precompute field counts and average lengths.
    avg_len: dict[str, float] = {}
    tfs_per_doc: list[dict[str, Counter[str]]] = []
    df: Counter[str] = Counter()
    for d in docs_fields:
        doc_tfs: dict[str, Counter[str]] = {}
        seen_terms: set[str] = set()
        for f_name, toks in d.items():
            c = Counter(toks)
            doc_tfs[f_name] = c
            seen_terms.update(c.keys())
        tfs_per_doc.append(doc_tfs)
        for t in seen_terms:
            df[t] += 1
    for f_name in fw:
        avg_len[f_name] = max(1.0, sum(len(d.get(f_name, ())) for d in docs_fields) / n_docs)

    scores: list[float] = []
    for doc_idx, doc_tfs in enumerate(tfs_per_doc):
        d_raw = docs_fields[doc_idx]
        total = 0.0
        for term, qw in q_weights.items():
            df_t = df.get(term, 0)
            if df_t == 0:
                continue
            idf = math.log(1.0 + (n_docs - df_t + 0.5) / (df_t + 0.5))
            tf_tilde = 0.0
            for f_name, weight in fw.items():
                raw_tf = doc_tfs.get(f_name, Counter()).get(term, 0)
                if raw_tf == 0:
                    continue
                f_len = len(d_raw.get(f_name, ()))
                norm = 1.0 - b + b * (f_len / avg_len[f_name])
                tf_tilde += weight * (raw_tf / max(0.25, norm))
            if tf_tilde > 0.0:
                total += qw * idf * (tf_tilde / (k1 + tf_tilde))
        scores.append(total)
    return scores


def expand_query_with_wordnet(query: str, *, max_added: int = 8) -> dict[str, float]:
    """Build weighted stemmed query vector with WordNet synonym/hypernym expansion."""
    raw_toks = [t for t in _WORD_RE.findall((query or "").casefold()) if len(t) >= 2 and t not in _STOP]
    weights: dict[str, float] = {}
    for t in raw_toks:
        st = stem_token(t)
        weights[st] = weights.get(st, 0.0) + 1.0
    if not raw_toks:
        return weights
    expanded = expand_query_terms(set(raw_toks))
    added = 0
    for e_term in sorted(expanded):
        if e_term in raw_toks or e_term in _STOP or len(e_term) < 3:
            continue
        st = stem_token(e_term)
        if st not in weights:
            weights[st] = 0.35
            added += 1
            if added >= max_added:
                break
    return weights


def compute_char_ngram_scores(query: str, rows: list[dict[str, Any]]) -> list[float]:
    if not rows:
        return []
    q_ng = char_ngrams(query)
    if not q_ng:
        return [0.0] * len(rows)
    docs_ng = [
        char_ngrams(f"{r.get('title', '')} {r.get('heading', '')} {str(r.get('body') or r.get('summary') or '')[:500]}")
        for r in rows
    ]
    n_docs = len(docs_ng)
    df: Counter[str] = Counter()
    for d in docs_ng:
        for g in d.keys():
            df[g] += 1

    def _tfidf(c: Counter[str]) -> dict[str, float]:
        return {
            g: (1.0 + math.log(cnt)) * math.log((n_docs + 1.0) / (df.get(g, 0) + 1.0) + 1.0)
            for g, cnt in c.items()
        }

    q_vec = _tfidf(q_ng)
    return [_cosine_counter(q_vec, _tfidf(d)) for d in docs_ng]


def build_rm3_query(
    base_q: dict[str, float],
    docs_fields: list[dict[str, list[str]]],
    pass1_scores: list[float],
    *,
    top_docs: int = 3,
    fb_terms: int = 8,
    alpha: float = 0.72,
) -> dict[str, float]:
    """Interpolate original query with top-document feedback term distribution (RM3)."""
    if not base_q or not docs_fields or not any(s > 0.0 for s in pass1_scores):
        return dict(base_q)
    ranked_idx = sorted(range(len(pass1_scores)), key=lambda i: -pass1_scores[i])[:top_docs]
    top_s = [max(0.0, pass1_scores[i]) for i in ranked_idx]
    s_sum = sum(top_s)
    if s_sum <= 0.0:
        return dict(base_q)

    # Document frequency across candidate pool to suppress ubiquitous boilerplate terms.
    df: Counter[str] = Counter()
    for d in docs_fields:
        seen = set(d["title"]) | set(d["heading"]) | set(d["body"])
        for t in seen:
            df[t] += 1
    n_docs = max(1, len(docs_fields))

    fb_scores: dict[str, float] = {}
    for rank_pos, doc_i in enumerate(ranked_idx):
        p_doc = top_s[rank_pos] / s_sum
        d_all = docs_fields[doc_i]["title"] + docs_fields[doc_i]["heading"] + docs_fields[doc_i]["body"]
        if not d_all:
            continue
        tf = Counter(d_all)
        d_len = len(d_all)
        for term, cnt in tf.items():
            if len(term) < 3 or term in _STOP:
                continue
            idf = math.log(1.0 + n_docs / (df.get(term, 0) + 0.5))
            fb_scores[term] = fb_scores.get(term, 0.0) + p_doc * (cnt / d_len) * idf

    if not fb_scores:
        return dict(base_q)
    top_fb = sorted(fb_scores.items(), key=lambda kv: -kv[1])[:fb_terms]
    fb_norm = sum(v for _, v in top_fb) or 1.0
    base_norm = sum(base_q.values()) or 1.0

    merged: dict[str, float] = {}
    for t, w in base_q.items():
        merged[t] = alpha * (w / base_norm)
    for t, w in top_fb:
        merged[t] = merged.get(t, 0.0) + (1.0 - alpha) * (w / fb_norm)
    return merged


def score_and_rank_rows(
    query: str,
    rows: list[dict[str, Any]],
    *,
    doc_id_fn: Any | None = None,
) -> list[ScoredDoc]:
    """Rank candidate rows using BM25F + char n-gram TF-IDF + RM3 PRF (pure classical IR)."""
    if not rows:
        return []
    docs_fields = [_doc_fields(r) for r in rows]
    base_q = expand_query_with_wordnet(query)
    bm25f_pass1 = _compute_bm25f_scores(base_q, docs_fields)
    rm3_q = build_rm3_query(base_q, docs_fields, bm25f_pass1)
    rm3_scores = _compute_bm25f_scores(rm3_q, docs_fields)
    char_scores = compute_char_ngram_scores(query, rows)

    def _norm(vals: list[float]) -> list[float]:
        mx = max(vals) if vals else 0.0
        return [v / mx if mx > 1e-9 else 0.0 for v in vals]

    n_b = _norm(bm25f_pass1)
    n_c = _norm(char_scores)
    n_r = _norm(rm3_scores)

    scored: list[ScoredDoc] = []
    for i, r in enumerate(rows):
        did = doc_id_fn(r) if doc_id_fn is not None else f"{r.get('title', '')}#{r.get('section_idx', i)}"
        comb = 0.45 * n_b[i] + 0.30 * n_c[i] + 0.25 * n_r[i]
        scored.append(
            ScoredDoc(
                doc_id=str(did),
                row=r,
                bm25f=bm25f_pass1[i],
                char_cos=char_scores[i],
                rm3=rm3_scores[i],
                combined=comb,
            )
        )
    scored.sort(key=lambda sd: (-sd.combined, sd.doc_id))
    return scored
