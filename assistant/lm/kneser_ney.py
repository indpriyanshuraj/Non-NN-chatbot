"""Modified Kneser-Ney word-level language model (orders 3–5) (§9.1)."""

from __future__ import annotations

import gzip
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

_WORD_RE = re.compile(r"[a-z0-9']+|[.,!?;:]")


def tokenize_lm(text: str) -> list[str]:
    return _WORD_RE.findall(text.casefold())


class ModifiedKneserNeyLM:
    """Interpolated Modified Kneser-Ney LM with estimated D1, D2, D3+ discounts."""

    def __init__(self, order: int = 3) -> None:
        if order < 2 or order > 5:
            raise ValueError("order must be between 2 and 5")
        self.order = order
        self.ngram_counts: list[dict[tuple[str, ...], int]] = [{} for _ in range(order)]
        self.context_totals: list[dict[tuple[str, ...], int]] = [{} for _ in range(order)]
        self.context_n1: list[dict[tuple[str, ...], int]] = [{} for _ in range(order)]
        self.context_n2: list[dict[tuple[str, ...], int]] = [{} for _ in range(order)]
        self.context_n3p: list[dict[tuple[str, ...], int]] = [{} for _ in range(order)]
        self.continuation_prob: dict[str, float] = {}
        # Lower-order continuation counts N1+(• ctx word) for true Modified Kneser-Ney (orders 2..order-1).
        self.cont_counts: list[dict[tuple[str, ...], int]] = [{} for _ in range(order)]
        self.cont_context_totals: list[dict[tuple[str, ...], int]] = [{} for _ in range(order)]
        self.cont_context_n1: list[dict[tuple[str, ...], int]] = [{} for _ in range(order)]
        self.cont_context_n2: list[dict[tuple[str, ...], int]] = [{} for _ in range(order)]
        self.cont_context_n3p: list[dict[tuple[str, ...], int]] = [{} for _ in range(order)]
        self.discounts: list[tuple[float, float, float]] = [(0.5, 0.75, 0.9) for _ in range(order)]
        self.vocab_size = 1

    def train(self, sentences: list[str]) -> None:
        counts: list[Counter[tuple[str, ...]]] = [Counter() for _ in range(self.order)]
        bos = ("<s>",) * (self.order - 1)
        for sent in sentences:
            toks = list(bos) + tokenize_lm(sent) + ["</s>"]
            for i in range(self.order - 1, len(toks)):
                for n in range(1, self.order + 1):
                    counts[n - 1][tuple(toks[i - n + 1 : i + 1])] += 1

        self.ngram_counts = [dict(c) for c in counts]
        vocab = {ng[0] for ng in counts[0]} | {"<unk>"}
        self.vocab_size = len(vocab)

        # Estimate Modified Kneser-Ney discounts D1, D2, D3+ per order from count-of-counts.
        for idx in range(self.order):
            cc = Counter(counts[idx].values())
            n1, n2, n3, n4 = cc[1], cc[2], cc[3], cc[4]
            if n1 > 0 and n2 > 0:
                y = n1 / (n1 + 2.0 * n2)
                d1 = max(0.05, min(0.95, 1.0 - 2.0 * y * (n2 / n1)))
                d2 = max(0.05, min(1.8, 2.0 - 3.0 * y * (n3 / n2))) if n3 > 0 else 0.75
                d3p = max(0.05, min(2.8, 3.0 - 4.0 * y * (n4 / n3))) if (n3 > 0 and n4 > 0) else 0.9
                self.discounts[idx] = (d1, d2, d3p)

            ctx_tot: dict[tuple[str, ...], int] = defaultdict(int)
            c1: dict[tuple[str, ...], int] = defaultdict(int)
            c2: dict[tuple[str, ...], int] = defaultdict(int)
            c3: dict[tuple[str, ...], int] = defaultdict(int)
            for ng, cnt in counts[idx].items():
                ctx = ng[:-1]
                ctx_tot[ctx] += cnt
                if cnt == 1:
                    c1[ctx] += 1
                elif cnt == 2:
                    c2[ctx] += 1
                elif cnt >= 3:
                    c3[ctx] += 1
            self.context_totals[idx] = dict(ctx_tot)
            self.context_n1[idx] = dict(c1)
            self.context_n2[idx] = dict(c2)
            self.context_n3p[idx] = dict(c3)

        # Build lower-order continuation counts N1+(• history word) for orders 2..order-1.
        self._build_continuation_tables(counts)

        # Unigram continuation probabilities from unique bigram predecessors.
        bigram_preds: dict[str, set[str]] = defaultdict(set)
        for ng in counts[1]:
            bigram_preds[ng[1]].add(ng[0])
        total_bigrams = max(1, len(counts[1]))
        self.continuation_prob = {
            w: len(preds) / total_bigrams for w, preds in bigram_preds.items()
        }

    def _build_continuation_tables(self, counts: list[dict[tuple[str, ...], int]] | list[Counter[tuple[str, ...]]]) -> None:
        self.cont_counts = [{} for _ in range(self.order)]
        self.cont_context_totals = [{} for _ in range(self.order)]
        self.cont_context_n1 = [{} for _ in range(self.order)]
        self.cont_context_n2 = [{} for _ in range(self.order)]
        self.cont_context_n3p = [{} for _ in range(self.order)]
        for idx in range(1, self.order - 1):
            # Unique preceding word types for each (idx+1)-gram come from (idx+2)-grams.
            higher = counts[idx + 1]
            preds: dict[tuple[str, ...], set[str]] = defaultdict(set)
            for ng in higher:
                preds[ng[1:]].add(ng[0])
            cc_map = {k: len(v) for k, v in preds.items()}
            self.cont_counts[idx] = cc_map
            tot: dict[tuple[str, ...], int] = defaultdict(int)
            c1: dict[tuple[str, ...], int] = defaultdict(int)
            c2: dict[tuple[str, ...], int] = defaultdict(int)
            c3: dict[tuple[str, ...], int] = defaultdict(int)
            for ng, cnt in cc_map.items():
                ctx = ng[:-1]
                tot[ctx] += cnt
                if cnt == 1:
                    c1[ctx] += 1
                elif cnt == 2:
                    c2[ctx] += 1
                elif cnt >= 3:
                    c3[ctx] += 1
            self.cont_context_totals[idx] = dict(tot)
            self.cont_context_n1[idx] = dict(c1)
            self.cont_context_n2[idx] = dict(c2)
            self.cont_context_n3p[idx] = dict(c3)

    def _discount_for(self, order_idx: int, count: int) -> float:
        d1, d2, d3p = self.discounts[order_idx]
        if count <= 0:
            return 0.0
        if count == 1:
            return d1
        if count == 2:
            return d2
        return d3p

    def _prob(self, history: tuple[str, ...], word: str, n: int) -> float:
        if n <= 1:
            return max(1.0 / (self.vocab_size * 4.0), self.continuation_prob.get(word, 0.0))
        idx = n - 1
        ctx = history[-(n - 1) :]
        # True Modified Kneser-Ney: highest order uses raw counts; lower orders use continuation counts.
        use_cont = n < self.order and idx < len(self.cont_counts) and bool(self.cont_counts[idx])
        if use_cont:
            total = self.cont_context_totals[idx].get(ctx, 0)
            cnt = self.cont_counts[idx].get(ctx + (word,), 0)
            n1 = self.cont_context_n1[idx].get(ctx, 0)
            n2 = self.cont_context_n2[idx].get(ctx, 0)
            n3p = self.cont_context_n3p[idx].get(ctx, 0)
        else:
            total = self.context_totals[idx].get(ctx, 0)
            cnt = self.ngram_counts[idx].get(ctx + (word,), 0)
            n1 = self.context_n1[idx].get(ctx, 0)
            n2 = self.context_n2[idx].get(ctx, 0)
            n3p = self.context_n3p[idx].get(ctx, 0)
        lower = self._prob(ctx, word, n - 1)
        if total == 0:
            return lower
        d1, d2, d3p = self.discounts[idx]
        disc = self._discount_for(idx, cnt)
        gamma = (d1 * n1 + d2 * n2 + d3p * n3p) / total
        return max(1e-12, max(0.0, cnt - disc) / total + max(0.0, gamma) * lower)

    def perplexity(self, sentence: str) -> float:
        toks = ["<s>"] * (self.order - 1) + tokenize_lm(sentence) + ["</s>"]
        log_sum = 0.0
        steps = 0
        for i in range(self.order - 1, len(toks)):
            p = self._prob(tuple(toks[i - self.order + 1 : i]), toks[i], self.order)
            log_sum += math.log(max(1e-12, p))
            steps += 1
        if steps == 0:
            return float(self.vocab_size)
        return math.exp(-log_sum / steps)

    def fluency_score(self, sentence: str) -> float:
        ppl = self.perplexity(sentence)
        # Map log-perplexity smoothly to [0, 1].
        return max(0.0, min(1.0, 1.0 - math.log10(max(1.0, ppl)) / 3.5))

    def predict_next(self, prefix: str, *, top_k: int = 5) -> list[tuple[str, float]]:
        """Suggest highest-probability next tokens given a text prefix."""
        toks = ["<s>"] * (self.order - 1) + tokenize_lm(prefix)
        history = tuple(toks[-(self.order - 1) :])
        candidates: set[str] = set()
        for n in range(self.order, 1, -1):
            idx = n - 1
            ctx = history[-(n - 1) :]
            for ng in self.ngram_counts[idx]:
                if ng[:-1] == ctx and ng[-1] not in {"</s>", "<s>", "<unk>"}:
                    candidates.add(ng[-1])
            if len(candidates) >= top_k * 4:
                break
        if not candidates:
            return []
        scored = [(w, self._prob(history, w, self.order)) for w in candidates]
        scored.sort(key=lambda kv: (-kv[1], kv[0]))
        return scored[:top_k]

    def prune_high_order(self, *, min_count: int = 2) -> int:
        """Optionally prune singleton n-grams at orders >= 3 to keep disk/RAM lean."""
        removed = 0
        for idx in range(2, self.order):
            old = self.ngram_counts[idx]
            kept = {k: v for k, v in old.items() if v >= min_count}
            removed += len(old) - len(kept)
            self.ngram_counts[idx] = kept
            ct: dict[tuple[str, ...], int] = defaultdict(int)
            c1: dict[tuple[str, ...], int] = defaultdict(int)
            c2: dict[tuple[str, ...], int] = defaultdict(int)
            c3: dict[tuple[str, ...], int] = defaultdict(int)
            for ng, cnt in kept.items():
                ctx = ng[:-1]
                ct[ctx] += cnt
                if cnt == 1:
                    c1[ctx] += 1
                elif cnt == 2:
                    c2[ctx] += 1
                else:
                    c3[ctx] += 1
            self.context_totals[idx] = dict(ct)
            self.context_n1[idx] = dict(c1)
            self.context_n2[idx] = dict(c2)
            self.context_n3p[idx] = dict(c3)
        if removed:
            self._build_continuation_tables(self.ngram_counts)
        return removed

    def save(self, path: Path) -> int:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "order": self.order,
            "vocab_size": self.vocab_size,
            "discounts": self.discounts,
            "continuation_prob": self.continuation_prob,
            "ngrams": [
                {" ".join(k): v for k, v in level.items()} for level in self.ngram_counts
            ],
        }
        with gzip.open(path, "wb") as f:
            f.write(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
        return path.stat().st_size

    @classmethod
    def load(cls, path: Path) -> "ModifiedKneserNeyLM":
        with gzip.open(path, "rb") as f:
            payload = json.loads(f.read().decode("utf-8"))
        lm = cls(order=int(payload["order"]))
        lm.vocab_size = int(payload["vocab_size"])
        lm.discounts = [tuple(d) for d in payload["discounts"]]
        lm.continuation_prob = dict(payload["continuation_prob"])
        lm.ngram_counts = []
        lm.context_totals = []
        lm.context_n1 = []
        lm.context_n2 = []
        lm.context_n3p = []
        for idx, level in enumerate(payload["ngrams"]):
            parsed = {tuple(k.split(" ")): int(v) for k, v in level.items()}
            lm.ngram_counts.append(parsed)
            ct: dict[tuple[str, ...], int] = defaultdict(int)
            c1: dict[tuple[str, ...], int] = defaultdict(int)
            c2: dict[tuple[str, ...], int] = defaultdict(int)
            c3: dict[tuple[str, ...], int] = defaultdict(int)
            for ng, cnt in parsed.items():
                ctx = ng[:-1]
                ct[ctx] += cnt
                if cnt == 1:
                    c1[ctx] += 1
                elif cnt == 2:
                    c2[ctx] += 1
                else:
                    c3[ctx] += 1
            lm.context_totals.append(dict(ct))
            lm.context_n1.append(dict(c1))
            lm.context_n2.append(dict(c2))
            lm.context_n3p.append(dict(c3))
        lm._build_continuation_tables(lm.ngram_counts)
        return lm
