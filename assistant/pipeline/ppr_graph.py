"""Tier 3 HippoRAG-style Non-NN Personalized PageRank (PPR) Entity-Chunk Graph Retrieval.

Pure `scipy.sparse` bipartite Entity <-> Chunk graph enabling multi-hop retrieval
when a relevant passage shares bridging entities with the query even if direct
surface keyword overlap is zero. Runs 12 power iterations in < 5 ms on mobile CPUs.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

import numpy as np
from scipy import sparse

_ENTITY_SPAN_RE = re.compile(r"\b([A-Z][a-zA-Z0-9\-]*(?:\s+[A-Z][a-zA-Z0-9\-]*){0,2})\b")
_WORD_RE = re.compile(r"[a-z][a-z0-9\-]{3,}")
_STOP = frozenset(
    {
        "the", "this", "that", "these", "those", "with", "from", "into", "over", "under",
        "about", "after", "before", "between", "through", "during", "where", "which",
        "what", "when", "whom", "whose", "while", "because", "their", "there", "they",
        "have", "been", "were", "also", "more", "some", "many", "most", "other", "such",
        "only", "than", "then", "very", "just", "here", "does", "used", "known",
    }
)


def extract_graph_entities(text: str, *, title: str = "", max_terms: int = 16) -> list[str]:
    """Extract normalized salient entity/concept nodes from a chunk or query."""
    found: Counter[str] = Counter()
    if title.strip():
        found[title.strip().casefold()] += 3
    for m in _ENTITY_SPAN_RE.finditer(text or ""):
        span = m.group(1).strip().casefold()
        if span and span not in _STOP and len(span) >= 3:
            found[span] += 2
    for tok in _WORD_RE.findall((text or "").casefold()):
        if tok not in _STOP:
            found[tok] += 1
    return [k for k, _ in found.most_common(max_terms)]


class EntityChunkPPRGraph:
    """Bipartite Entity <-> Chunk Personalized PageRank graph using CSR sparse matrices."""

    def __init__(self, rows: list[dict[str, Any]], *, doc_id_fn: Any | None = None) -> None:
        self.rows = rows
        self.doc_ids: list[str] = [
            str(doc_id_fn(r)) if doc_id_fn is not None else f"{r.get('title', '')}#{r.get('section_idx', i)}"
            for i, r in enumerate(rows)
        ]
        self.n_chunks = len(rows)
        self.node_to_idx: dict[str, int] = {}
        self.entity_to_idx: dict[str, int] = {}

        for ci, did in enumerate(self.doc_ids):
            self.node_to_idx[f"C:{did}"] = ci

        edge_src: list[int] = []
        edge_dst: list[int] = []
        edge_val: list[float] = []

        # Collect entity DF so super-generic words don't flood the graph.
        chunk_ents: list[list[str]] = []
        df: Counter[str] = Counter()
        for r in rows:
            txt = f"{r.get('heading', '')} {r.get('body') or r.get('summary') or ''}"
            ents = extract_graph_entities(txt, title=str(r.get("title") or ""))
            chunk_ents.append(ents)
            for e in set(ents):
                df[e] += 1

        max_df = max(2, int(0.85 * max(1, self.n_chunks)))
        next_idx = self.n_chunks
        for ci, ents in enumerate(chunk_ents):
            for e in ents:
                if self.n_chunks >= 4 and df[e] > max_df:
                    continue
                e_idx = self.entity_to_idx.get(e)
                if e_idx is None:
                    e_idx = next_idx
                    self.entity_to_idx[e] = e_idx
                    next_idx += 1
                w = 1.0 / (1.0 + 0.5 * max(0, df[e] - 1))
                # Symmetric undirected bipartite edges (chunk <-> entity).
                edge_src.extend((ci, e_idx))
                edge_dst.extend((e_idx, ci))
                edge_val.extend((w, w))

        self.n_nodes = next_idx
        if edge_src:
            mat = sparse.csr_matrix(
                (np.array(edge_val, dtype=np.float64), (edge_src, edge_dst)),
                shape=(self.n_nodes, self.n_nodes),
            )
            row_sums = np.asarray(mat.sum(axis=1)).ravel()
            inv = np.where(row_sums > 0.0, 1.0 / np.maximum(row_sums, 1e-12), 0.0)
            self.trans = sparse.diags(inv) @ mat
            self.trans_t = self.trans.T.tocsr()
        else:
            self.trans_t = sparse.csr_matrix((self.n_nodes, self.n_nodes), dtype=np.float64)

    def score(self, query: str, *, alpha: float = 0.72, iters: int = 12) -> dict[str, float]:
        """Run PPR from query entity nodes and return chunk_id -> relevance score."""
        if self.n_chunks == 0 or not self.entity_to_idx:
            return {did: 0.0 for did in self.doc_ids}
        q_ents = extract_graph_entities(query)
        seed = np.zeros(self.n_nodes, dtype=np.float64)
        matched = 0
        for e in q_ents:
            idx = self.entity_to_idx.get(e)
            if idx is not None:
                seed[idx] += 1.0
                matched += 1
        # Also allow partial word overlap with multi-word entity node keys.
        if matched == 0:
            q_toks = set(_WORD_RE.findall((query or "").casefold())) - _STOP
            for e, idx in self.entity_to_idx.items():
                if q_toks and any(t in e.split() for t in q_toks):
                    seed[idx] += 0.5
                    matched += 1
        s_sum = float(seed.sum())
        if s_sum <= 0.0:
            return {did: 0.0 for did in self.doc_ids}
        seed /= s_sum

        p = seed.copy()
        teleport = (1.0 - alpha) * seed
        for _ in range(iters):
            p = teleport + alpha * (self.trans_t @ p)

        chunk_scores = p[: self.n_chunks]
        mx = float(chunk_scores.max()) if len(chunk_scores) else 0.0
        if mx > 1e-12:
            chunk_scores = chunk_scores / mx
        return {did: round(float(chunk_scores[i]), 6) for i, did in enumerate(self.doc_ids)}


def ppr_rank_rows(
    query: str,
    rows: list[dict[str, Any]],
    *,
    doc_id_fn: Any | None = None,
) -> dict[str, float]:
    """Convenience helper building a tiny query-local bipartite graph and running PPR."""
    if len(rows) <= 1:
        did = str(doc_id_fn(rows[0])) if (rows and doc_id_fn) else (f"{rows[0].get('title', '')}#0" if rows else "")
        return {did: 1.0} if did else {}
    return EntityChunkPPRGraph(rows, doc_id_fn=doc_id_fn).score(query)
