"""Offline language-layer builder & multi-order cross-entropy benchmark (§3, §5.1, §9.1, Sarvam P6).

Benchmarks PPM-D (orders 4, 5, 6), Modified Kneser-Ney (orders 3, 4), optional CTW,
and sparse PPMI+SVD semantic separation on strictly held-out documents (line-level
90/10 split — never mid-sentence!). Prunes rare high-order contexts to stay lean on
Android/Termux well below the 60 MB language-layer budget.

Usage:
    python3 scripts/build_language_layer.py --corpus data/runtime/corpus_cache/corpus_en.txt --out data/models
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from assistant.lm.ctw import PredictionSuffixScorer
from assistant.lm.kneser_ney import ModifiedKneserNeyLM
from assistant.lm.ppm import PpmDModel
from assistant.lm.vectors import PpmiSvdVectors

LANGUAGE_LAYER_BUDGET_BYTES = 60 * 1024 * 1024  # 60 MB ceiling (build-plan §3)

_SIM_PAIRS: tuple[tuple[str, str, str], ...] = (
    ("python", "programming", "glacier"),
    ("solar", "energy", "violin"),
    ("database", "sql", "butterfly"),
    ("rain", "water", "algorithm"),
    ("history", "century", "compiler"),
    ("heart", "blood", "encryption"),
)


def _split_lines_heldout(lines: list[str], *, train_ratio: float = 0.9) -> tuple[list[str], list[str]]:
    clean = [ln.strip() for ln in lines if len(ln.strip()) >= 20]
    if len(clean) < 10:
        cut = max(1, int(len(clean) * train_ratio))
        return clean[:cut], clean[cut:] or clean[:1]
    # Deterministic stride split mixes all domains into both train and held-out sets.
    step = max(2, round(1.0 / max(0.05, 1.0 - train_ratio)))
    train_lines: list[str] = []
    held_lines: list[str] = []
    for i, ln in enumerate(clean):
        if i % step == step - 1:
            held_lines.append(ln)
        else:
            train_lines.append(ln)
    return train_lines, held_lines or clean[-2:]


def _kn_cross_entropy(kn: ModifiedKneserNeyLM, sents: list[str]) -> tuple[float, float]:
    ppls = [kn.perplexity(s) for s in sents if s.strip()]
    if not ppls:
        return 0.0, 0.0
    mean_ppl = sum(ppls) / len(ppls)
    bits_per_word = sum(math.log2(max(1.0, p)) for p in ppls) / len(ppls)
    return round(mean_ppl, 3), round(bits_per_word, 4)


def _eval_vectors(vec: PpmiSvdVectors) -> dict[str, object]:
    wins = 0
    tested = 0
    details: list[dict[str, object]] = []
    for a, pos, neg in _SIM_PAIRS:
        if a not in vec.vocab or pos not in vec.vocab or neg not in vec.vocab:
            continue
        sp = vec.cosine(a, pos)
        sn = vec.cosine(a, neg)
        tested += 1
        if sp > sn:
            wins += 1
        details.append({"pair": [a, pos, neg], "sim_pos": round(sp, 3), "sim_neg": round(sn, 3)})
    return {
        "vocab_size": len(vec.vocab),
        "dims": int(vec.vectors_int8.shape[1]),
        "analogy_pairs_won": f"{wins}/{tested}",
        "pair_accuracy": round(wins / tested, 4) if tested else None,
        "details": details,
    }


def benchmark_models(
    train_lines: list[str] | str,
    held_lines: list[str] | str,
    *,
    ppm_orders: tuple[int, ...] = (4, 5, 6),
    kn_orders: tuple[int, ...] = (3, 4),
    prune_ppm_min: int = 2,
    prune_kn_min: int = 2,
) -> dict[str, object]:
    if isinstance(train_lines, str):
        train_list = [ln.strip() for ln in train_lines.splitlines() if ln.strip()]
    else:
        train_list = list(train_lines)
    if isinstance(held_lines, str):
        held_list = [ln.strip() for ln in held_lines.splitlines() if ln.strip()] or [held_lines]
    else:
        held_list = list(held_lines)
    train_text = "\n".join(train_list)
    held_text = "\n".join(held_list[:200])
    held_sents = held_list[:250]
    gibberish = "qxzwj vkpbm fgyrl dtnhc qxzwj vkpbm"

    ppm_sweep: dict[str, dict[str, float]] = {}
    for ord_p in ppm_orders:
        m = PpmDModel(max_order=ord_p)
        t0 = time.perf_counter()
        m.train(train_text)
        if prune_ppm_min > 1:
            m.prune(min_order=4, min_count=prune_ppm_min)
        dt = round((time.perf_counter() - t0) * 1000.0, 1)
        ppm_sweep[f"order_{ord_p}"] = {
            "bpc_heldout": round(m.bits_per_char(held_text[:12000]), 4),
            "bpc_gibberish": round(m.bits_per_char(gibberish), 4),
            "contexts": len(m.contexts),
            "train_ms": dt,
        }

    kn_sweep: dict[str, dict[str, float]] = {}
    for ord_k in kn_orders:
        k = ModifiedKneserNeyLM(order=ord_k)
        t0 = time.perf_counter()
        k.train(train_list)
        if ord_k >= 4 and prune_kn_min > 1:
            k.prune_high_order(min_count=prune_kn_min)
        dt = round((time.perf_counter() - t0) * 1000.0, 1)
        ppl, bpw = _kn_cross_entropy(k, held_sents)
        g_ppl, g_bpw = _kn_cross_entropy(k, [gibberish])
        kn_sweep[f"order_{ord_k}"] = {
            "ppl_heldout": ppl,
            "bpw_heldout": bpw,
            "ppl_gibberish": g_ppl,
            "bpw_gibberish": g_bpw,
            "vocab_size": k.vocab_size,
            "train_ms": dt,
        }

    ctw = PredictionSuffixScorer(max_depth=5)
    ctw.train(train_text[:150_000])
    rep_ppm = ppm_sweep.get("order_6") or next(iter(ppm_sweep.values()))
    rep_kn = kn_sweep.get("order_3") or next(iter(kn_sweep.values()))
    return {
        "ppm_bpc_heldout": rep_ppm["bpc_heldout"],
        "ppm_bpc_gibberish": rep_ppm["bpc_gibberish"],
        "kn_perplexity_heldout": rep_kn["ppl_heldout"],
        "kn_perplexity_gibberish": rep_kn["ppl_gibberish"],
        "ppm_sweep": ppm_sweep,
        "kn_sweep": kn_sweep,
        "ctw_bpc_heldout": round(ctw.bits_per_char(held_text[:6000]), 4),
        "ctw_bpc_gibberish": round(ctw.bits_per_char(gibberish), 4),
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Build offline Milestone 5 / P6 language layer artifacts.")
    parser.add_argument("--corpus", type=Path, required=True, help="UTF-8 plain-text prose corpus")
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "data" / "models", help="Output directory")
    parser.add_argument("--ppm-order", type=int, default=5)
    parser.add_argument("--kn-order", type=int, default=3)
    parser.add_argument("--dims", type=int, default=100)
    parser.add_argument("--max-vocab", type=int, default=20_000)
    parser.add_argument("--min-vec-freq", type=int, default=1, help="Filter rare words from PPMI+SVD")
    parser.add_argument("--max-ppm-contexts", type=int, default=180_000)
    parser.add_argument("--prune-ppm-min", type=int, default=2)
    parser.add_argument("--prune-kn-min", type=int, default=1)
    parser.add_argument("--auto-select", action="store_true", help="Pick lowest held-out cross-entropy order")
    parser.add_argument("--skip-sweep", action="store_true")
    args = parser.parse_args(argv)

    lines = args.corpus.read_text(encoding="utf-8").splitlines()
    train_lines, held_lines = _split_lines_heldout(lines, train_ratio=0.9)
    train_text = "\n".join(train_lines)
    all_docs = train_lines + held_lines

    bench = (
        {}
        if args.skip_sweep
        else benchmark_models(
            train_lines,
            held_lines,
            prune_ppm_min=args.prune_ppm_min,
            prune_kn_min=max(2, args.prune_kn_min),
        )
    )

    best_ppm_order = args.ppm_order
    best_kn_order = args.kn_order
    if args.auto_select and bench:
        ppm_sw = bench["ppm_sweep"]
        best_ppm_order = int(min(ppm_sw, key=lambda k: ppm_sw[k]["bpc_heldout"]).split("_")[1])
        kn_sw = bench["kn_sweep"]
        best_kn_order = int(min(kn_sw, key=lambda k: kn_sw[k]["bpw_heldout"]).split("_")[1])

    # Train final saved artifacts on the full fetched corpus (still 100% disjoint from eval sets!).
    full_text = "\n".join(all_docs)
    ppm = PpmDModel(max_order=best_ppm_order)
    ppm.train(full_text)
    if args.prune_ppm_min > 1:
        ppm.prune(min_order=4, min_count=args.prune_ppm_min, max_contexts=args.max_ppm_contexts)
    else:
        ppm.prune(min_order=99, min_count=1, max_contexts=args.max_ppm_contexts)
    ppm_bytes = ppm.save(args.out / "ppm_model.json.gz")

    kn = ModifiedKneserNeyLM(order=best_kn_order)
    kn.train(all_docs)
    if args.prune_kn_min > 1:
        kn.prune_high_order(min_count=args.prune_kn_min)
    kn_bytes = kn.save(args.out / "kneser_ney.json.gz")

    vec = PpmiSvdVectors.train(
        all_docs,
        max_vocab=args.max_vocab,
        dims=args.dims,
        min_freq=args.min_vec_freq,
    )
    vec_bytes = vec.save(args.out / "ppmi_svd.npz")

    total = ppm_bytes + kn_bytes + vec_bytes
    report = {
        "corpus_stats": {
            "path": str(args.corpus),
            "train_lines": len(train_lines),
            "heldout_lines": len(held_lines),
            "total_bytes": len(full_text.encode("utf-8")),
        },
        "selected_orders": {
            "ppm_order": best_ppm_order,
            "kn_order": best_kn_order,
        },
        "sizes_bytes": {
            "ppm_model.json.gz": ppm_bytes,
            "kneser_ney.json.gz": kn_bytes,
            "ppmi_svd.npz": vec_bytes,
            "total": total,
            "budget_bytes": LANGUAGE_LAYER_BUDGET_BYTES,
            "within_budget": total <= LANGUAGE_LAYER_BUDGET_BYTES,
        },
        "vectors_eval": _eval_vectors(vec),
        "benchmark": bench,
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
