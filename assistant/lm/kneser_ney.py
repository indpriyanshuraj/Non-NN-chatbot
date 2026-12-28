"""Modified Kneser-Ney word-level language model (orders 3–5) (§9.1).

Uses integer-interned token IDs packed into single Python ints (20 bits/token)
and unified `(total, n1, n2, n3p)` context-stat tuples to cut Android/Termux RAM
and load time sharply without sacrificing held-out perplexity.
"""

from __future__ import annotations

import gzip
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

_WORD_RE = re.compile(r"[a-z0-9']+|[.,!?;:]")
_BITS = 20
_MASK = (1 << _BITS) - 1
_MAX_VOCAB = _MASK - 1  # reserves +1 offset so (0,) != (0, 0)


def tokenize_lm(text: str) -> list[str]:
    return _WORD_RE.findall(text.casefold())


def _pack(ids: list[int] | tuple[int, ...]) -> int:
    key = 0
    for tid in ids:
        key = (key << _BITS) | (tid + 1)
    return key


def _build_ctx_stats(counts: dict[int, int]) -> dict[int, tuple[int, int, int, int]]:
    totals: dict[int, int] = defaultdict(int)
    n1: dict[int, int] = defaultdict(int)
    n2: dict[int, int] = defaultdict(int)
    n3p: dict[int, int] = defaultdict(int)
    for ng_key, cnt in counts.items():
        ctx = ng_key >> _BITS
        totals[ctx] += cnt
        if cnt == 1:
            n1[ctx] += 1
        elif cnt == 2:
            n2[ctx] += 1
        elif cnt >= 3:
            n3p[ctx] += 1
    return {ctx: (tot, n1[ctx], n2[ctx], n3p[ctx]) for ctx, tot in totals.items()}


class ModifiedKneserNeyLM:
    """Interpolated Modified Kneser-Ney LM with estimated D1, D2, D3+ discounts."""

    def __init__(self, order: int = 3) -> None:
        if order < 2 or order > 5:
            raise ValueError("order must be between 2 and 5")
        self.order = order
        self.token_to_id: dict[str, int] = {"<s>": 0, "</s>": 1, "<unk>": 2}
        self.id_to_token: list[str] = ["<s>", "</s>", "<unk>"]
        self.ngram_counts: list[dict[int, int]] = [{} for _ in range(order)]
        self.context_stats: list[dict[int, tuple[int, int, int, int]]] = [{} for _ in range(order)]
        # Lower-order continuation counts N1+(• ctx word) for true Modified Kneser-Ney (orders 2..order-1).
        self.cont_counts: list[dict[int, int]] = [{} for _ in range(order)]
        self.cont_stats: list[dict[int, tuple[int, int, int, int]]] = [{} for _ in range(order)]
        self.continuation_prob_by_id: dict[int, float] = {}
        self.discounts: list[tuple[float, float, float]] = [(0.5, 0.75, 0.9) for _ in range(order)]
        self.vocab_size = 1

    def _intern(self, tok: str) -> int:
        tid = self.token_to_id.get(tok)
        if tid is not None:
            return tid
        if len(self.id_to_token) >= _MAX_VOCAB:
            return 2  # <unk>
        tid = len(self.id_to_token)
        self.token_to_id[tok] = tid
        self.id_to_token.append(tok)
        return tid

    def train(self, sentences: list[str]) -> None:
        counts: list[Counter[int]] = [Counter() for _ in range(self.order)]
        bos = [0] * (self.order - 1)
        seen_unigrams: set[int] = set()
        for sent in sentences:
            tids = bos + [self._intern(t) for t in tokenize_lm(sent)] + [1]
            for i in range(self.order - 1, len(tids)):
                key = 0
                for n in range(1, self.order + 1):
                    tid = tids[i - n + 1]
                    # Build n-gram suffix ending at tids[i]: walk backward cleanly via slice.
                    if n == 1:
                        key = tids[i] + 1
                        seen_unigrams.add(tids[i])
                    else:
                        key = key | ((tid + 1) << (_BITS * (n - 1)))
                    counts[n - 1][key] += 1

        self.ngram_counts = [dict(c) for c in counts]
        self.vocab_size = len(seen_unigrams | {2})

        # Estimate Modified Kneser-Ney discounts D1, D2, D3+ per order from count-of-counts.
        for idx in range(self.order):
            cc = Counter(self.ngram_counts[idx].values())
            n1, n2, n3, n4 = cc[1], cc[2], cc[3], cc[4]
            if n1 > 0 and n2 > 0:
                y = n1 / (n1 + 2.0 * n2)
                d1 = max(0.05, min(0.95, 1.0 - 2.0 * y * (n2 / n1)))
                d2 = max(0.05, min(1.8, 2.0 - 3.0 * y * (n3 / n2))) if n3 > 0 else 0.75
                d3p = max(0.05, min(2.8, 3.0 - 4.0 * y * (n4 / n3))) if (n3 > 0 and n4 > 0) else 0.9
                self.discounts[idx] = (d1, d2, d3p)
            self.context_stats[idx] = _build_ctx_stats(self.ngram_counts[idx])

        self._build_continuation_tables(self.ngram_counts)

        # Unigram continuation probabilities from unique bigram predecessors.
        bigram_preds: dict[int, set[int]] = defaultdict(set)
        for bg_key in self.ngram_counts[1]:
            w_sym = bg_key & _MASK
            prev_sym = bg_key >> _BITS
            bigram_preds[w_sym - 1].add(prev_sym - 1)
        total_bigrams = max(1, len(self.ngram_counts[1]))
        self.continuation_prob_by_id = {
            tid: len(preds) / total_bigrams for tid, preds in bigram_preds.items()
        }

    def _build_continuation_tables(self, counts: list[dict[int, int]]) -> None:
        self.cont_counts = [{} for _ in range(self.order)]
        self.cont_stats = [{} for _ in range(self.order)]
        for idx in range(1, self.order - 1):
            higher = counts[idx + 1]
            suffix_mask = (1 << (_BITS * (idx + 1))) - 1
            shift_lead = _BITS * (idx + 1)
            preds: dict[int, set[int]] = defaultdict(set)
            for ng_key in higher:
                suffix = ng_key & suffix_mask
                lead = ng_key >> shift_lead
                preds[suffix].add(lead)
            cc_map = {k: len(v) for k, v in preds.items()}
            self.cont_counts[idx] = cc_map
            self.cont_stats[idx] = _build_ctx_stats(cc_map)

    def _discount_for(self, order_idx: int, count: int) -> float:
        d1, d2, d3p = self.discounts[order_idx]
        if count <= 0:
            return 0.0
        if count == 1:
            return d1
        if count == 2:
            return d2
        return d3p

    def _prob_ids(self, ctx_key: int, word_id: int, n: int) -> float:
        if n <= 1:
            return max(
                1.0 / (self.vocab_size * 4.0),
                self.continuation_prob_by_id.get(word_id, 0.0),
            )
        idx = n - 1
        ctx_mask = (1 << (_BITS * (n - 1))) - 1
        ctx = ctx_key & ctx_mask
        ng_key = (ctx << _BITS) | (word_id + 1)
        use_cont = n < self.order and idx < len(self.cont_counts) and bool(self.cont_counts[idx])
        if use_cont:
            stats = self.cont_stats[idx].get(ctx)
            cnt = self.cont_counts[idx].get(ng_key, 0)
        else:
            stats = self.context_stats[idx].get(ctx)
            cnt = self.ngram_counts[idx].get(ng_key, 0)
        lower = self._prob_ids(ctx, word_id, n - 1)
        if stats is None or stats[0] == 0:
            return lower
        total, n1, n2, n3p = stats
        d1, d2, d3p = self.discounts[idx]
        disc = self._discount_for(idx, cnt)
        gamma = (d1 * n1 + d2 * n2 + d3p * n3p) / total
        return max(1e-12, max(0.0, cnt - disc) / total + max(0.0, gamma) * lower)

    def perplexity(self, sentence: str) -> float:
        tok_ids = [0] * (self.order - 1) + [self.token_to_id.get(t, 2) for t in tokenize_lm(sentence)] + [1]
        log_sum = 0.0
        steps = 0
        ctx_mask = (1 << (_BITS * (self.order - 1))) - 1
        ctx_key = 0
        for i in range(self.order - 1):
            ctx_key = ((ctx_key << _BITS) | (tok_ids[i] + 1)) & ctx_mask
        for i in range(self.order - 1, len(tok_ids)):
            wid = tok_ids[i]
            p = self._prob_ids(ctx_key, wid, self.order)
            log_sum += math.log(max(1e-12, p))
            steps += 1
            ctx_key = ((ctx_key << _BITS) | (wid + 1)) & ctx_mask
        if steps == 0:
            return float(self.vocab_size)
        return math.exp(-log_sum / steps)

    def fluency_score(self, sentence: str) -> float:
        ppl = self.perplexity(sentence)
        return max(0.0, min(1.0, 1.0 - math.log10(max(1.0, ppl)) / 3.5))

    def predict_next(self, prefix: str, *, top_k: int = 5) -> list[tuple[str, float]]:
        """Suggest highest-probability next tokens given a text prefix."""
        tids = [0] * (self.order - 1) + [self.token_to_id.get(t, 2) for t in tokenize_lm(prefix)]
        hist = tids[-(self.order - 1) :]
        ctx_full = _pack(hist)
        candidates: set[int] = set()
        for n in range(self.order, 1, -1):
            idx = n - 1
            ctx_mask = (1 << (_BITS * (n - 1))) - 1
            ctx = ctx_full & ctx_mask
            for ng_key in self.ngram_counts[idx]:
                if (ng_key >> _BITS) == ctx:
                    wid = (ng_key & _MASK) - 1
                    if wid >= 3:
                        candidates.add(wid)
            if len(candidates) >= top_k * 4:
                break
        if not candidates:
            return []
        scored = [
            (self.id_to_token[wid], self._prob_ids(ctx_full, wid, self.order))
            for wid in candidates
            if 0 <= wid < len(self.id_to_token)
        ]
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
            self.context_stats[idx] = _build_ctx_stats(kept)
        if removed:
            self._build_continuation_tables(self.ngram_counts)
        return removed

    def save(self, path: Path) -> int:
        path.parent.mkdir(parents=True, exist_ok=True)
        flat_ngrams: list[list[int]] = []
        for level in self.ngram_counts:
            arr: list[int] = []
            for k, v in level.items():
                arr.append(k)
                arr.append(v)
            flat_ngrams.append(arr)
        flat_cp: list[float | int] = []
        for tid, prob in self.continuation_prob_by_id.items():
            flat_cp.append(tid)
            flat_cp.append(prob)
        payload = {
            "format": "kn_int_v2",
            "order": self.order,
            "vocab_size": self.vocab_size,
            "vocab": self.id_to_token,
            "discounts": self.discounts,
            "cont_prob": flat_cp,
            "ngrams": flat_ngrams,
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
        lm.discounts = [(float(d[0]), float(d[1]), float(d[2])) for d in payload["discounts"]]

        if payload.get("format") == "kn_int_v2":
            lm.id_to_token = [str(w) for w in payload["vocab"]]
            lm.token_to_id = {w: i for i, w in enumerate(lm.id_to_token)}
            cp_raw = payload["cont_prob"]
            lm.continuation_prob_by_id = {
                int(cp_raw[i]): float(cp_raw[i + 1]) for i in range(0, len(cp_raw), 2)
            }
            lm.ngram_counts = []
            lm.context_stats = []
            for arr in payload["ngrams"]:
                parsed = {int(arr[i]): int(arr[i + 1]) for i in range(0, len(arr), 2)}
                lm.ngram_counts.append(parsed)
                lm.context_stats.append(_build_ctx_stats(parsed))
        else:
            # Backwards-compatible loader for legacy string-keyed JSON artifacts.
            lm.ngram_counts = []
            lm.context_stats = []
            for level in payload["ngrams"]:
                parsed_l: dict[int, int] = {}
                for k_str, v in level.items():
                    ids = [lm._intern(t) for t in k_str.split(" ")]
                    parsed_l[_pack(ids)] = int(v)
                lm.ngram_counts.append(parsed_l)
                lm.context_stats.append(_build_ctx_stats(parsed_l))
            lm.continuation_prob_by_id = {
                lm._intern(w): float(p) for w, p in payload.get("continuation_prob", {}).items()
            }

        lm._build_continuation_tables(lm.ngram_counts)
        return lm
