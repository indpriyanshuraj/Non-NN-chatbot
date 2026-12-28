"""Tests for Sarvam Phase 1 foundation fixes: real LM APIs, sparse PPMI, MKN continuation counts, strict verify."""

from __future__ import annotations

import unittest

from assistant.lm.kneser_ney import ModifiedKneserNeyLM
from assistant.lm.vectors import PpmiSvdVectors
from assistant.pipeline.suggestions import _lm_fluency_score
from assistant.pipeline.verify import verify
from assistant.types import Citation, TaskResult


class TestSarvamFoundationFixes(unittest.TestCase):
    def test_suggestions_uses_real_lm_fluency_api_not_silent_fallback(self) -> None:
        # Must call real fluency_score() methods on loaded KN/PPM-D without catching AttributeError.
        good = _lm_fluency_score("Tell me more about the telephone")
        bad = _lm_fluency_score("zxqwkj vbnmqq plmkji qwerty")
        self.assertGreater(good, bad, f"Expected real LM scoring: good={good} vs bad={bad}")
        self.assertEqual(_lm_fluency_score("more about more about he"), -1.0)

    def test_sparse_ppmi_svd_trains_and_captures_similarity(self) -> None:
        corpus = [
            "rain clouds bring water to crops and rivers in summer",
            "monsoon rain fills reservoirs with freshwater for farming crops",
            "solar panels convert sunlight into clean electricity for homes",
            "solar energy reduces carbon emissions and powers electric grids",
            "electric grids distribute clean electricity to homes and cities",
        ] * 4
        vec = PpmiSvdVectors.train(corpus, max_vocab=200, dims=12, window=3)
        self.assertGreater(len(vec.vocab), 15)
        self.assertEqual(vec.vectors_int8.shape[1], 12)
        self.assertIsNotNone(vec.vector("rain"))
        sim_same = vec.cosine("rain", "monsoon")
        sim_diff = vec.cosine("rain", "electricity")
        self.assertNotEqual(sim_same, 0.0)
        self.assertGreaterEqual(sim_same, sim_diff - 0.15)

    def test_kneser_ney_continuation_tables_and_heldout_perplexity(self) -> None:
        train = [
            "the quick brown fox jumps over the lazy dog",
            "a quick brown cat runs across the green garden",
            "rain nourishes crops and fills rivers with fresh water",
            "solar energy converts sunlight into clean electrical power",
            "the telephone enabled voice communication across long distances",
        ] * 5
        lm = ModifiedKneserNeyLM(order=3)
        lm.train(train)
        self.assertTrue(lm.cont_counts[1], "Expected populated bigram continuation counts for order 3 MKN")
        ppl_good = lm.perplexity("rain fills rivers with fresh water")
        ppl_bad = lm.perplexity("rivers water zxqv fresh rain fills")
        self.assertLess(ppl_good, ppl_bad)
        self.assertGreater(lm.fluency_score("the quick brown fox"), lm.fluency_score("zxqv jklm bbbb qqqq"))

    def test_verify_tightens_comparison_and_checks_claims_and_status(self) -> None:
        # 1-of-2 comparison MUST NOT pass as fully verified!
        c1 = TaskResult(
            "t1",
            {"kind": "comparison_item", "title": "Python"},
            0.85,
            "wikipedia",
            1.0,
            citations=[Citation("wikipedia", "Python", "https://en.wikipedia.org/wiki/Python", "Python is a language.")],
        )
        c2 = TaskResult("t2", {"kind": "comparison_miss", "title": "FakeLang"}, 0.0, "wikipedia", 1.0, citations=[])
        v_partial = verify([c1, c2])
        self.assertFalse(v_partial.passed)
        self.assertEqual(v_partial.answer_status, "unverified")
        self.assertTrue(any("partial_comparison" in r for r in v_partial.reasons))

        # 2-of-2 comparison passes cleanly as verified.
        c2_ok = TaskResult(
            "t2",
            {"kind": "comparison_item", "title": "Java"},
            0.85,
            "wikipedia",
            1.0,
            citations=[Citation("wikipedia", "Java", "https://en.wikipedia.org/wiki/Java", "Java is a language.")],
        )
        v_both = verify([c1, c2_ok])
        self.assertTrue(v_both.passed)
        self.assertEqual(v_both.answer_status, "verified")

        # Maths is labeled "derived".
        m_ok = TaskResult("t1", {"kind": "maths", "recomputed_ok": True, "formatted": "4"}, 0.98, "sympy", 0.5)
        v_math = verify([m_ok])
        self.assertEqual(v_math.answer_status, "derived")

        # Unsupported year in summary vs passage snippet flags claim-level unverified!
        f_bad_year = TaskResult(
            "t1",
            {"kind": "factoid_wiki", "title": "Telephone", "summary": "Bell patented the telephone in 1999."},
            0.85,
            "wikipedia",
            1.0,
            citations=[Citation("wikipedia", "Telephone", "https://example.org", "Bell patented the telephone in 1876.")],
        )
        v_year = verify([f_bad_year])
        self.assertEqual(v_year.answer_status, "unverified")
        self.assertTrue(any("unsupported_year:1999" in r for r in v_year.reasons))


if __name__ == "__main__":
    unittest.main()
