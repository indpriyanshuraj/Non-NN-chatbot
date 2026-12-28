"""PPM-D (Prediction by Partial Matching, Method D) character model (§5.1, §9.1).

Uses escape probability `d / (2 * N)` with exclusion across descending orders
up to `max_order` (default 6, supports 5–8) and uniform fallback over the
observed alphabet size (plus unseen byte fallback).
"""

from __future__ import annotations

import gzip
import json
import math
from collections import defaultdict
from pathlib import Path


class PpmDModel:
    """Compact PPM-D character fluency scorer with lazy file persistence."""

    def __init__(self, max_order: int = 6, *, alphabet_size: int = 256) -> None:
        if max_order < 1 or max_order > 8:
            raise ValueError("max_order must be between 1 and 8")
        self.max_order = max_order
        self.alphabet_size = max(16, alphabet_size)
        # contexts[context_str] -> {char: count}
        self.contexts: dict[str, dict[str, int]] = defaultdict(dict)
        self.total_chars = 0

    def train(self, text: str) -> None:
        if not text:
            return
        self.total_chars += len(text)
        for i, ch in enumerate(text):
            start = max(0, i - self.max_order)
            ctx = text[start:i]
            for k in range(len(ctx) + 1):
                sub = ctx[k:]
                bucket = self.contexts[sub]
                bucket[ch] = bucket.get(ch, 0) + 1

    def char_prob(self, context: str, ch: str) -> float:
        """PPM-D probability with exclusion across orders max_order -> 0 -> uniform."""
        excluded: set[str] = set()
        prob = 1.0
        ctx = context[-self.max_order :]

        for k in range(len(ctx) + 1):
            sub = ctx[k:]
            bucket = self.contexts.get(sub)
            if not bucket:
                continue
            if not excluded:
                total = sum(bucket.values())
                distinct = len(bucket)
                cnt = bucket.get(ch)
                if cnt is not None:
                    return prob * max(1e-9, (cnt - 0.5) / float(total))
                prob *= max(1e-6, (0.5 * distinct) / float(total))
                excluded.update(bucket.keys())
                continue
            # Exclude symbols already accounted for at higher orders.
            active = {sym: c for sym, c in bucket.items() if sym not in excluded}
            if not active:
                continue
            total = sum(active.values())
            distinct = len(active)
            # Method D: assign count 0.5 to each distinct symbol and 0.5 * distinct to escape.
            denom = float(total)
            if ch in active:
                p_here = max(1e-9, (active[ch] - 0.5) / denom)
                return prob * p_here
            p_esc = max(1e-6, (0.5 * distinct) / denom)
            prob *= p_esc
            excluded.update(active.keys())

        remaining_alpha = max(1, self.alphabet_size - len(excluded))
        return max(1e-9, prob / remaining_alpha)

    def prune(self, *, min_order: int = 4, min_count: int = 2, max_contexts: int = 180_000) -> int:
        """Drop rare high-order contexts to stay compact and fast within mobile RAM/disk budgets."""
        removed = 0
        for ctx_key in list(self.contexts.keys()):
            if len(ctx_key) >= min_order:
                bucket = self.contexts[ctx_key]
                tot = sum(bucket.values())
                if tot < min_count:
                    del self.contexts[ctx_key]
                    removed += 1
        if len(self.contexts) > max_contexts:
            scored = sorted(
                self.contexts.items(),
                key=lambda kv: (len(kv[0]) <= 2, sum(kv[1].values())),
                reverse=True,
            )[:max_contexts]
            removed += len(self.contexts) - len(scored)
            self.contexts = defaultdict(dict, scored)
        return removed

    def bits_per_char(self, text: str) -> float:
        if not text:
            return 8.0
        total_bits = 0.0
        for i, ch in enumerate(text):
            ctx = text[max(0, i - self.max_order) : i]
            p = self.char_prob(ctx, ch)
            total_bits -= math.log2(max(1e-12, p))
        return total_bits / len(text)

    def fluency_score(self, text: str) -> float:
        """Normalise cross-entropy bits/char into [0, 1] (lower bpc -> higher fluency)."""
        bpc = self.bits_per_char(text)
        # Typical natural prose sits ~1.5–4.5 bpc; random ASCII sits ~6–8 bpc.
        return max(0.0, min(1.0, (7.0 - bpc) / 5.5))

    def save(self, path: Path) -> int:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "max_order": self.max_order,
            "alphabet_size": self.alphabet_size,
            "total_chars": self.total_chars,
            "contexts": dict(self.contexts),
        }
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        with gzip.open(path, "wb") as f:
            f.write(raw)
        return path.stat().st_size

    @classmethod
    def load(cls, path: Path) -> "PpmDModel":
        with gzip.open(path, "rb") as f:
            payload = json.loads(f.read().decode("utf-8"))
        model = cls(
            max_order=int(payload["max_order"]),
            alphabet_size=int(payload["alphabet_size"]),
        )
        model.total_chars = int(payload.get("total_chars", 0))
        model.contexts = defaultdict(dict, payload.get("contexts", {}))
        return model
