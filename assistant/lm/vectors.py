"""PPMI + truncated SVD word vectors quantized to int8 (~2 MB for 20k x 100) (§3, §5.1)."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import numpy as np

_TOK_RE = re.compile(r"[a-z]+")


class PpmiSvdVectors:
    """Non-neural distributional word vectors quantized to int8 with per-row scales."""

    def __init__(self, vocab: dict[str, int], vectors_int8: np.ndarray, scales: np.ndarray) -> None:
        self.vocab = vocab
        self.inv_vocab = [w for w, _ in sorted(vocab.items(), key=lambda kv: kv[1])]
        self.vectors_int8 = vectors_int8
        self.scales = scales

    @classmethod
    def train(
        cls,
        documents: list[str],
        *,
        max_vocab: int = 20_000,
        dims: int = 100,
        window: int = 4,
        min_freq: int = 1,
    ) -> "PpmiSvdVectors":
        word_freq: Counter[str] = Counter()
        tokenized: list[list[str]] = []
        for doc in documents:
            toks = [t for t in _TOK_RE.findall(doc.casefold()) if len(t) >= 2]
            tokenized.append(toks)
            word_freq.update(toks)

        kept = [w for w, c in word_freq.most_common(max_vocab) if c >= max(1, min_freq)]
        if not kept:
            kept = [w for w, _ in word_freq.most_common(max_vocab)]
        vocab = {w: i for i, w in enumerate(kept)}
        v_size = len(vocab)
        if v_size == 0:
            raise ValueError("Cannot train vectors on empty corpus")

        # Sparse co-occurrence construction avoids the 1.6 GB dense matrix at 20k vocab.
        from collections import defaultdict

        import scipy.sparse as sp
        from scipy.sparse.linalg import svds

        pair_counts: dict[tuple[int, int], float] = defaultdict(float)
        for toks in tokenized:
            ids = [vocab[t] for t in toks if t in vocab]
            n = len(ids)
            for i, wi in enumerate(ids):
                left = max(0, i - window)
                right = min(n, i + window + 1)
                for j in range(left, right):
                    if i != j:
                        pair_counts[(wi, ids[j])] += 1.0

        if not pair_counts:
            return cls(vocab, np.zeros((v_size, 1), dtype=np.int8), np.ones(v_size, dtype=np.float32))

        rows = np.fromiter((k[0] for k in pair_counts), dtype=np.int32, count=len(pair_counts))
        cols = np.fromiter((k[1] for k in pair_counts), dtype=np.int32, count=len(pair_counts))
        vals = np.fromiter(pair_counts.values(), dtype=np.float32, count=len(pair_counts))
        cooc = sp.csr_matrix((vals, (rows, cols)), shape=(v_size, v_size), dtype=np.float32)

        total = float(cooc.sum())
        if total <= 0.0:
            return cls(vocab, np.zeros((v_size, 1), dtype=np.int8), np.ones(v_size, dtype=np.float32))

        row_sums = np.asarray(cooc.sum(axis=1)).ravel()
        col_sums = np.asarray(cooc.sum(axis=0)).ravel()
        coo = cooc.tocoo()
        denom = np.maximum(1e-12, row_sums[coo.row] * col_sums[coo.col])
        with np.errstate(divide="ignore", invalid="ignore"):
            pmi_vals = np.log((coo.data * total) / denom)
        ppmi_vals = np.maximum(0.0, np.nan_to_num(pmi_vals, nan=0.0, posinf=0.0, neginf=0.0))
        keep_mask = ppmi_vals > 0.0
        ppmi = sp.csr_matrix(
            (ppmi_vals[keep_mask].astype(np.float32), (coo.row[keep_mask], coo.col[keep_mask])),
            shape=(v_size, v_size),
            dtype=np.float32,
        )

        k = max(1, min(dims, v_size - 1 if v_size > 1 else 1))
        if v_size <= 2 or k >= v_size - 1 or ppmi.nnz == 0:
            dense_small = ppmi.toarray()
            u, s, _ = np.linalg.svd(dense_small, full_matrices=False)
            emb = (u[:, :k] * np.sqrt(np.maximum(0.0, s[:k]))).astype(np.float32)
        else:
            u, s, _ = svds(ppmi, k=k)
            order = np.argsort(-s)
            u = u[:, order]
            s = s[order]
            emb = (u * np.sqrt(np.maximum(0.0, s))).astype(np.float32)

        # Quantize rows symmetrically into int8 for tiny disk & RAM footprint.
        max_abs = np.max(np.abs(emb), axis=1)
        scales = np.where(max_abs > 1e-12, max_abs / 127.0, 1.0).astype(np.float32)
        quant = np.clip(np.round(emb / scales[:, None]), -127, 127).astype(np.int8)
        return cls(vocab, quant, scales)

    def vector(self, word: str) -> np.ndarray | None:
        idx = self.vocab.get(word.casefold())
        if idx is None:
            return None
        return self.vectors_int8[idx].astype(np.float32) * self.scales[idx]

    def cosine(self, a: str, b: str) -> float:
        va = self.vector(a)
        vb = self.vector(b)
        if va is None or vb is None:
            return 0.0
        na = float(np.linalg.norm(va))
        nb = float(np.linalg.norm(vb))
        if na == 0.0 or nb == 0.0:
            return 0.0
        return float(np.dot(va, vb) / (na * nb))

    def sentence_similarity(self, text_a: str, text_b: str) -> float:
        ta = [self.vector(w) for w in _TOK_RE.findall(text_a.casefold())]
        tb = [self.vector(w) for w in _TOK_RE.findall(text_b.casefold())]
        va_list = [v for v in ta if v is not None]
        vb_list = [v for v in tb if v is not None]
        if not va_list or not vb_list:
            return 0.0
        ma = np.mean(va_list, axis=0)
        mb = np.mean(vb_list, axis=0)
        na = float(np.linalg.norm(ma))
        nb = float(np.linalg.norm(mb))
        if na == 0.0 or nb == 0.0:
            return 0.0
        return max(0.0, min(1.0, float(np.dot(ma, mb) / (na * nb))))

    def most_similar(self, word: str, *, top_k: int = 5) -> list[tuple[str, float]]:
        q = self.vector(word)
        if q is None:
            return []
        qn = float(np.linalg.norm(q))
        if qn == 0.0:
            return []
        all_f = self.vectors_int8.astype(np.float32) * self.scales[:, None]
        norms = np.linalg.norm(all_f, axis=1)
        sims = (all_f @ q) / np.maximum(1e-12, norms * qn)
        idx_self = self.vocab[word.casefold()]
        sims[idx_self] = -2.0
        top = np.argsort(-sims)[:top_k]
        return [(self.inv_vocab[int(i)], round(float(sims[int(i)]), 4)) for i in top if sims[int(i)] > 0]

    def save(self, path: Path) -> int:
        path.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(
            path,
            vocab=np.array(self.inv_vocab, dtype=object),
            vectors=self.vectors_int8,
            scales=self.scales,
        )
        return path.stat().st_size

    @classmethod
    def load(cls, path: Path) -> "PpmiSvdVectors":
        data = np.load(path, allow_pickle=True)
        words = data["vocab"].tolist()
        vocab = {str(w): i for i, w in enumerate(words)}
        return cls(vocab, data["vectors"], data["scales"])
