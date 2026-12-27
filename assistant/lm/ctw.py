"""Experimental Prediction Suffix Tree / CTW-style adaptive character scorer (§9.1).

Kept strictly as an eval-benchmarked experiment comparing against PPM-D and
Modified Kneser-Ney before ever deploying in the live pipeline.
"""

from __future__ import annotations

import math
from collections import defaultdict


class PredictionSuffixScorer:
    """Lightweight variable-order Dirichlet-smoothed suffix tree for benchmarking."""

    def __init__(self, max_depth: int = 5, alpha: float = 0.25) -> None:
        self.max_depth = max_depth
        self.alpha = alpha
        self.nodes: dict[str, dict[str, int]] = defaultdict(dict)
        self.totals: dict[str, int] = defaultdict(int)
        self.alphabet: set[str] = set()

    def train(self, text: str) -> None:
        self.alphabet.update(text)
        for i, ch in enumerate(text):
            ctx = text[max(0, i - self.max_depth) : i]
            for k in range(len(ctx) + 1):
                sub = ctx[k:]
                self.nodes[sub][ch] = self.nodes[sub].get(ch, 0) + 1
                self.totals[sub] += 1

    def char_prob(self, context: str, ch: str) -> float:
        alpha_sz = max(16, len(self.alphabet))
        ctx = context[-self.max_depth :]
        # Context-tree weighting mixture across suffixes.
        weighted = 0.0
        weight_sum = 0.0
        for k in range(len(ctx), -1, -1):
            sub = ctx[k:]
            tot = self.totals.get(sub, 0)
            if tot == 0 and sub != "":
                continue
            cnt = self.nodes.get(sub, {}).get(ch, 0)
            p_node = (cnt + self.alpha) / (tot + self.alpha * alpha_sz)
            depth_w = float(1 << (len(sub) + 1)) * min(1.0, tot / 4.0 + 0.1)
            weighted += depth_w * p_node
            weight_sum += depth_w
        return max(1e-9, weighted / max(1e-12, weight_sum))

    def bits_per_char(self, text: str) -> float:
        if not text:
            return 8.0
        total = 0.0
        for i, ch in enumerate(text):
            ctx = text[max(0, i - self.max_depth) : i]
            total -= math.log2(max(1e-12, self.char_prob(ctx, ch)))
        return total / len(text)
