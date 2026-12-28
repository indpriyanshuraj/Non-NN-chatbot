"""Unit & integration tests for P4: MMR heading planner, feedback_log, ranker tuning, lazy sympy."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from assistant.pipeline.ranker import DEFAULT_WEIGHTS, suggest_tuned_weights
from assistant.pipeline.suggestions import build_suggestions
from assistant.storage.cache import CacheStore


class TestP4PlannerFeedbackAndPerf(unittest.TestCase):
    def test_heading_driven_mmr_suggestions_skip_covered_and_noise(self) -> None:
        sugs = build_suggestions(
            question="What are the pros of rain?",
            answer="Rain provides freshwater for crops and rivers.",
            route_class="factoid",
            available_headings=[
                "Overview",
                "Ecological benefits",
                "Hazards",
                "Formation mechanism",
                "History",
                "References",
                "External links",
            ],
            covered_sections=["Ecological benefits"],
            topic="Rain",
        )
        self.assertEqual(len(sugs), 3)
        joined = " | ".join(sugs).casefold()
        self.assertNotIn("references", joined)
        self.assertNotIn("external links", joined)
        self.assertNotIn("ecological benefits", joined)
        self.assertNotIn("the advantages of", joined)
        self.assertIn("rain", joined)

    def test_feedback_log_and_bounded_ranker_weight_tuning(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cache = CacheStore(Path(td) / "cache.sqlite3")
            cache.open()
            try:
                for _ in range(6):
                    cache.log_feedback("s1", "negative", source="emoji_reaction", route_class="factoid", query_preview="q")
                for _ in range(2):
                    cache.log_feedback("s1", "positive", source="emoji_reaction", route_class="factoid", query_preview="q")
                cache.log_feedback("s1", "chip_click", source="chip_simplify", route_class="factoid", query_preview="more simply")
                summ = cache.feedback_summary()
                self.assertEqual(summ["factoid"]["negative"], 6)
                self.assertEqual(summ["factoid"]["positive"], 2)
                self.assertEqual(summ["factoid"]["chip_click"], 1)

                tuned = suggest_tuned_weights(summ, base_weights=DEFAULT_WEIGHTS, max_drift=0.05)
                self.assertAlmostEqual(sum(tuned.values()), 1.0, places=3)
                # Negative feedback nudges retrieval grounding (R) slightly upward within bounds.
                self.assertGreater(tuned["R"], DEFAULT_WEIGHTS["R"])
                self.assertLessEqual(abs(tuned["R"] - DEFAULT_WEIGHTS["R"]), 0.06)

                # Insufficient feedback leaves defaults untouched.
                untouched = suggest_tuned_weights({"factoid": {"positive": 1}}, base_weights=DEFAULT_WEIGHTS)
                self.assertEqual(untouched, DEFAULT_WEIGHTS)
            finally:
                cache.close()

    def test_sympy_is_lazy_loaded_not_imported_at_startup(self) -> None:
        res = subprocess.run(
            [
                sys.executable,
                "-c",
                "import sys; import assistant.pipeline.execute, assistant.mcp; print('sympy' in sys.modules)",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(res.stdout.strip(), "False")


if __name__ == "__main__":
    unittest.main()
