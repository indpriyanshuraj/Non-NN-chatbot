"""Offline language-layer builder & PPM/Kneser-Ney/CTW benchmark (§3, §5.1, §9.1).

Designed to run once on a laptop/build host on a 20–40 MB prose corpus,
writing compact budgeted artifacts into data/models/:
  - ppm_model.json.gz     (PPM-D order 5–8)
  - kneser_ney.json.gz    (Modified Kneser-Ney order 3–5)
  - ppmi_svd.npz          (PPMI+SVD int8 vectors + per-row scales)

Usage:
    python3 scripts/build_language_layer.py --corpus path/to/prose.txt --out data/models
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from assistant.lm.ctw import PredictionSuffixScorer
from assistant.lm.kneser_ney import ModifiedKneserNeyLM
from assistant.lm.ppm import PpmDModel
from assistant.lm.vectors import PpmiSvdVectors

LANGUAGE_LAYER_BUDGET_BYTES = 60 * 1024 * 1024  # 60 MB ceiling (build-plan §3)


def benchmark_models(train_text: str, heldout_text: str) -> dict[str, object]:
    """Compare PPM-D, Modified Kneser-Ney, and experimental CTW on heldout text."""
    ppm = PpmDModel(max_order=6)
    ppm.train(train_text)
    ctw = PredictionSuffixScorer(max_depth=5)
    ctw.train(train_text)

    train_sents = [s.strip() for s in train_text.splitlines() if s.strip()]
    held_sents = [s.strip() for s in heldout_text.splitlines() if s.strip()] or [heldout_text]
    kn = ModifiedKneserNeyLM(order=3)
    kn.train(train_sents)

    gibberish = "qxzwj vkpbm fgyrl dtnhc qxzwj vkpbm"
    return {
        "ppm_bpc_heldout": round(ppm.bits_per_char(heldout_text), 4),
        "ppm_bpc_gibberish": round(ppm.bits_per_char(gibberish), 4),
        "ctw_bpc_heldout": round(ctw.bits_per_char(heldout_text), 4),
        "ctw_bpc_gibberish": round(ctw.bits_per_char(gibberish), 4),
        "kn_perplexity_heldout": round(
            sum(kn.perplexity(s) for s in held_sents) / len(held_sents), 3
        ),
        "kn_perplexity_gibberish": round(kn.perplexity(gibberish), 3),
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Build offline Milestone 5 language layer artifacts.")
    parser.add_argument("--corpus", type=Path, required=True, help="UTF-8 plain-text prose corpus")
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "data" / "models", help="Output directory")
    parser.add_argument("--ppm-order", type=int, default=6)
    parser.add_argument("--kn-order", type=int, default=3)
    parser.add_argument("--dims", type=int, default=100)
    parser.add_argument("--max-vocab", type=int, default=20_000)
    args = parser.parse_args(argv)

    text = args.corpus.read_text(encoding="utf-8")
    split = int(len(text) * 0.9)
    train_text, heldout_text = text[:split], text[split:] or text[:200]
    docs = [line.strip() for line in train_text.splitlines() if line.strip()]

    ppm = PpmDModel(max_order=args.ppm_order)
    ppm.train(train_text)
    ppm_bytes = ppm.save(args.out / "ppm_model.json.gz")

    kn = ModifiedKneserNeyLM(order=args.kn_order)
    kn.train(docs)
    kn_bytes = kn.save(args.out / "kneser_ney.json.gz")

    vec = PpmiSvdVectors.train(docs, max_vocab=args.max_vocab, dims=args.dims)
    vec_bytes = vec.save(args.out / "ppmi_svd.npz")

    total = ppm_bytes + kn_bytes + vec_bytes
    report = {
        "sizes_bytes": {
            "ppm_model.json.gz": ppm_bytes,
            "kneser_ney.json.gz": kn_bytes,
            "ppmi_svd.npz": vec_bytes,
            "total": total,
            "budget_bytes": LANGUAGE_LAYER_BUDGET_BYTES,
            "within_budget": total <= LANGUAGE_LAYER_BUDGET_BYTES,
        },
        "benchmark": benchmark_models(train_text, heldout_text),
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
