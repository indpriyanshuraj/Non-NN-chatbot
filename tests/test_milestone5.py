"""Tests for Milestone 5: PPM-D, Modified Kneser-Ney, PPMI+SVD, CTW, pragmatics, creative."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from assistant.config import Config
from assistant.lm.ctw import PredictionSuffixScorer
from assistant.lm.kneser_ney import ModifiedKneserNeyLM
from assistant.lm.ppm import PpmDModel
from assistant.lm.vectors import PpmiSvdVectors
from assistant.nonfact.creative import count_syllables, generate_haiku, generate_poem, generate_story, markov_order2_blend, rhyme_key
from assistant.nonfact.pragmatics import analyze_pragmatics
from assistant.pipeline.engine import PipelineEngine
from assistant.pipeline.ranker import rank_candidates
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

import build_language_layer  # noqa: E402

_CORPUS = (
    "The classical assistant runs locally in Python on a phone with SQLite caching.\n"
    "The classical assistant verifies every claim against retrieved Wikipedia passages.\n"
    "Python programs remain readable when functions stay small and focused.\n"
    "SQLite stores cached responses locally with strict memory and disk budgets.\n"
    "Simple algorithms perform reliably when measured against a real evaluation set.\n"
) * 4


class TestLanguageModelsAndVectors(unittest.TestCase):
    def test_ppm_d_scores_natural_prose_above_gibberish_and_persists(self) -> None:
        ppm = PpmDModel(max_order=5)
        ppm.train(_CORPUS)
        good_bpc = ppm.bits_per_char("The classical assistant verifies every claim.")
        bad_bpc = ppm.bits_per_char("qxzwj vkpbm fgyrl dtnhc")
        self.assertLess(good_bpc, bad_bpc)
        self.assertGreater(ppm.fluency_score("The classical assistant runs locally."), ppm.fluency_score("qxzwj vkpbm"))

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "ppm.json.gz"
            self.assertGreater(ppm.save(p), 0)
            reloaded = PpmDModel.load(p)
            self.assertAlmostEqual(reloaded.bits_per_char("SQLite stores cached"), ppm.bits_per_char("SQLite stores cached"), places=6)

    def test_kneser_ney_and_ctw_benchmark(self) -> None:
        sents = [s.strip() for s in _CORPUS.splitlines() if s.strip()]
        kn = ModifiedKneserNeyLM(order=3)
        kn.train(sents)
        self.assertLess(kn.perplexity("The classical assistant runs locally."), kn.perplexity("qxzwj vkpbm fgyrl"))

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "kn.json.gz"
            kn.save(p)
            reloaded = ModifiedKneserNeyLM.load(p)
            self.assertAlmostEqual(reloaded.perplexity("SQLite stores cached"), kn.perplexity("SQLite stores cached"), places=6)

        ctw = PredictionSuffixScorer(max_depth=4)
        ctw.train(_CORPUS)
        self.assertLess(ctw.bits_per_char("The classical assistant"), ctw.bits_per_char("qxzwj vkpbm"))

        bench = build_language_layer.benchmark_models(_CORPUS, "The classical assistant runs locally.")
        self.assertLess(bench["ppm_bpc_heldout"], bench["ppm_bpc_gibberish"])

    def test_ppmi_svd_int8_vectors_and_ranker_integration(self) -> None:
        docs = [s.strip() for s in _CORPUS.splitlines() if s.strip()]
        vec = PpmiSvdVectors.train(docs, max_vocab=200, dims=16)
        self.assertEqual(vec.vectors_int8.dtype.name, "int8")
        self.assertGreater(vec.sentence_similarity("classical assistant sqlite", "assistant sqlite caching"), 0.2)

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "vecs.npz"
            vec.save(p)
            reloaded = PpmiSvdVectors.load(p)
            self.assertEqual(len(reloaded.vocab), len(vec.vocab))

        ppm = PpmDModel(max_order=5)
        ppm.train(_CORPUS)
        kn = ModifiedKneserNeyLM(order=3)
        kn.train(docs)
        winner, _, _ = rank_candidates(
            "Where does SQLite store cached responses?",
            "SQLite stores cached responses locally with strict budgets. Bananas are yellow.",
            ppm_model=ppm,
            kn_model=kn,
            vectors=vec,
        )
        self.assertIsNotNone(winner)
        assert winner is not None
        self.assertIn("SQLite", winner.text)


class TestPragmaticsAndCreative(unittest.IsolatedAsyncioTestCase):
    def test_pragmatics_and_creative_modules(self) -> None:
        d = analyze_pragmatics("three hours fixing, five minutes to break")
        self.assertEqual(d.cue, "disproportion_effort")
        s = analyze_pragmatics("Fantastic, another crash right after saving")
        self.assertEqual(s.cue, "sarcasm_hedge")

        poem = generate_poem("Write a poem on monsoon", scheme="ABAB")
        self.assertTrue(poem["rhyme_verified"])
        self.assertEqual(len(poem["lines"]), 4)
        self.assertEqual(rhyme_key(("R", "EY1", "N")), rhyme_key(("P", "EY1", "N")))
        self.assertEqual(count_syllables("alone"), 2)

        haiku = generate_haiku("Compose a haiku about tea")
        self.assertEqual(len(haiku["lines"]), 3)

        story = generate_story("Write a story about a bicycle")
        self.assertGreaterEqual(len(story["steps"]), 5)

        blend = markov_order2_blend(["alpha beta gamma delta", "beta gamma epsilon zeta"], max_words=6)
        self.assertTrue(blend)

    async def test_pipeline_creative_and_pragmatic_live(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = Config(data_dir=Path(td), web_dir=Path(td))
            sessions = SessionStore(cfg.session_db_path)
            sessions.open()
            try:
                eng = PipelineEngine(cfg, sessions)
                p = await eng.run(AnswerRequest(session_id="cr", text="Write a poem on monsoon"))
                self.assertEqual(p.route_class, "creative")
                self.assertGreater(p.confidence, 0.7)
                self.assertIn("rhyme verified", p.answer)

                st = await eng.run(AnswerRequest(session_id="cr", text="Write a short story about a lighthouse"))
                self.assertEqual(st.route_class, "creative")
                self.assertNotIn("Resolution:", st.answer)
                self.assertNotIn("Setup:", st.answer)
                self.assertIn("lighthouse", st.answer.casefold())
                self.assertIn("**", st.answer)
                self.assertGreaterEqual(len([p for p in st.answer.split("\n\n") if p.strip()]), 5)

                pr = await eng.run(AnswerRequest(session_id="cr", text="Brilliant, forgot my umbrella on the only monsoon day"))
                self.assertEqual(pr.route_class, "pragmatic")
                self.assertGreater(pr.confidence, 0.7)
            finally:
                sessions.close()


if __name__ == "__main__":
    unittest.main()
