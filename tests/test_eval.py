"""Tests validating the Phase 0 evaluation dataset and runner utilities."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "eval") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "eval"))

import run_eval  # noqa: E402


class TestEvalDataset(unittest.TestCase):
    def test_questions_jsonl_integrity(self) -> None:
        dataset_path = REPO_ROOT / "eval" / "questions.jsonl"
        self.assertTrue(dataset_path.is_file())
        rows = run_eval.load_dataset(dataset_path)
        self.assertGreaterEqual(len(rows), 150)
        self.assertLessEqual(len(rows), 300)

        seen: set[tuple[str, tuple[str, ...]]] = set()
        categories: set[str] = set()
        for row in rows:
            self.assertIn("question", row)
            self.assertIsInstance(row["question"], str)
            cat = row.get("category")
            self.assertIn(cat, run_eval.VALID_CATEGORIES)
            categories.add(cat)
            if cat == "factoid":
                self.assertTrue(row.get("expected_article"))
                self.assertTrue(row.get("expected_answer"))
            key = (row["question"], tuple(row.get("setup_turns") or ()))
            self.assertNotIn(key, seen, f"Duplicate eval row: {key}")
            seen.add(key)

        for required in ("factoid", "live_data", "maths", "pragmatic", "memory", "creative", "language_id"):
            self.assertIn(required, categories)


class TestEvalRunnerHelpers(unittest.IsolatedAsyncioTestCase):
    def test_percentile_and_compare(self) -> None:
        self.assertEqual(run_eval.percentile([1.0, 2.0, 3.0, 4.0], 50), 2.0)
        self.assertEqual(run_eval.percentile([1.0, 2.0, 3.0, 4.0], 95), 4.0)
        self.assertEqual(run_eval.percentile([], 50), 0.0)

        deltas = run_eval.compare_reports(
            {"metrics": {"fact_exact_match": 0.42, "latency_p50_ms": 5.0}},
            {"metrics": {"fact_exact_match": 0.10, "latency_p50_ms": 3.5}},
        )
        self.assertEqual(deltas["fact_exact_match"], 0.32)
        self.assertEqual(deltas["latency_p50_ms"], 1.5)

    async def test_setup_turns_and_fluency_sample(self) -> None:
        rows = [
            {
                "question": "Who am I?",
                "category": "memory",
                "setup_turns": ["My name is Maya"],
                "expected_answer": "Maya",
                "expected_route_class": "memory",
                "should_abstain": False,
            },
            {
                "question": "Aap kaise ho?",
                "category": "language_id",
                "expected_language": "hi",
                "expected_script": "Latin",
                "expected_romanized": True,
            },
        ]
        report, records = await run_eval.evaluate(rows)
        self.assertEqual(report["metrics"]["fact_exact_match"], 1.0)
        self.assertEqual(report["metrics"]["route_accuracy"], 1.0)
        self.assertEqual(report["metrics"]["romanized_accuracy"], 1.0)
        self.assertEqual(report["metrics"]["incorrect_english_rate"], 0.0)
        sample = run_eval.select_fluency_sample(records, sample_size=30, seed=42)
        self.assertEqual(len(sample), 2)
        md = run_eval.render_fluency_markdown(sample, Path("eval/questions.jsonl"))
        self.assertIn("Human Fluency Review Sheet", md)
        self.assertIn("Maya", md)


if __name__ == "__main__":
    unittest.main()
