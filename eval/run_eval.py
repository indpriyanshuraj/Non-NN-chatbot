"""Phase 0 evaluation harness scaffold (build-plan §15).

Runs a JSONL evaluation set against the in-process PipelineEngine and reports:
- fact exact-match rate (substring match on expected_answer)
- abstain rate
- latency p50 and p95 (ms)
- language / script / romanized / mixed accuracy
- incorrect-English classification rate (romanized text misread as English)
- retrieval hit@1 placeholder (populated when retrieval citations are wired)

Usage:
    python3 eval/run_eval.py --dataset eval/questions.jsonl
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from assistant.config import Config
from assistant.pipeline.engine import PipelineEngine
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return ordered[idx]


def load_dataset(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        item = json.loads(stripped)
        if not isinstance(item, dict) or "question" not in item:
            raise ValueError(f"{path}:{lineno}: each row must be a JSON object with 'question'")
        rows.append(item)
    return rows


async def evaluate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        cfg = Config(data_dir=tmp_path, web_dir=REPO_ROOT / "web")
        sessions = SessionStore(cfg.session_db_path)
        sessions.open()
        engine = PipelineEngine(cfg, sessions)

        latencies: list[float] = []
        fact_total = fact_hit = 0
        retrieval_total = retrieval_hit = 0
        abstain_total = abstain_hit = 0
        lang_total = lang_hit = 0
        script_total = script_hit = 0
        roman_total = roman_hit = roman_misread_en = 0
        mixed_total = mixed_hit = 0

        try:
            for idx, row in enumerate(rows):
                resp = await engine.run(
                    AnswerRequest(session_id=f"eval-{idx}", text=row["question"])
                )
                latencies.append(resp.elapsed_ms)

                expected_ans = row.get("expected_answer")
                if expected_ans:
                    fact_total += 1
                    if expected_ans.casefold() in resp.answer.casefold():
                        fact_hit += 1

                expected_art = row.get("expected_article")
                if expected_art:
                    retrieval_total += 1
                    if resp.citations and resp.citations[0].title.casefold() == expected_art.casefold():
                        retrieval_hit += 1

                if "should_abstain" in row:
                    abstain_total += 1
                    abstained = resp.confidence < 0.4
                    if abstained == bool(row["should_abstain"]):
                        abstain_hit += 1

                if row.get("expected_language"):
                    lang_total += 1
                    if resp.language.language == row["expected_language"]:
                        lang_hit += 1

                if row.get("expected_script"):
                    script_total += 1
                    if resp.language.script == row["expected_script"]:
                        script_hit += 1

                if row.get("expected_romanized"):
                    roman_total += 1
                    if resp.language.romanized:
                        roman_hit += 1
                    if resp.language.language == "en":
                        roman_misread_en += 1

                if "expected_mixed" in row:
                    mixed_total += 1
                    if resp.language.mixed == bool(row["expected_mixed"]):
                        mixed_hit += 1
        finally:
            sessions.close()

    def rate(num: int, den: int) -> float | None:
        return round(num / den, 4) if den else None

    return {
        "total": len(rows),
        "retrieval_hit_at_1": rate(retrieval_hit, retrieval_total),
        "fact_exact_match": rate(fact_hit, fact_total),
        "abstain_accuracy": rate(abstain_hit, abstain_total),
        "language_accuracy": rate(lang_hit, lang_total),
        "script_accuracy": rate(script_hit, script_total),
        "romanized_accuracy": rate(roman_hit, roman_total),
        "mixed_accuracy": rate(mixed_hit, mixed_total),
        "incorrect_english_rate": rate(roman_misread_en, roman_total),
        "latency_p50_ms": round(percentile(latencies, 50), 3),
        "latency_p95_ms": round(percentile(latencies, 95), 3),
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run Non-NN Assistant evaluation.")
    parser.add_argument(
        "--dataset",
        type=Path,
        default=REPO_ROOT / "eval" / "questions.jsonl",
        help="Path to JSONL evaluation dataset",
    )
    args = parser.parse_args(argv)
    if not args.dataset.is_file():
        print(
            f"Dataset not found: {args.dataset}\n"
            "See eval/schema.md to create the 150-300 question Phase 0 eval set.",
            file=sys.stderr,
        )
        sys.exit(2)
    rows = load_dataset(args.dataset)
    report = asyncio.run(evaluate(rows))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
