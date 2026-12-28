"""Tests for Tier 1 classical IR v2 (BM25F, char n-grams, RM3 PRF), 24k WordNet graph,
and conversational wrapper / synonym robustness.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from assistant.nlp.wordnet_lite import lookup_senses, synonyms_for, wordnet_stats
from assistant.pipeline.ir_v2 import build_rm3_query, compute_char_ngram_scores, score_and_rank_rows
from assistant.pipeline.understand import _strip_conversational_wrappers, understand
from assistant.pipeline.normalise import normalise
from assistant.pipeline.language import identify_language_and_script
from assistant.storage.cache import CacheStore
from assistant.types import SessionState


class WordNetGraphTests(unittest.TestCase):
    def test_wordnet_graph_expanded_and_preserves_curated(self) -> None:
        st = wordnet_stats()
        self.assertGreaterEqual(st["graph_words"], 20_000)
        self.assertGreaterEqual(st["graph_senses"], 30_000)
        self.assertGreaterEqual(st["graph_synonym_edges"], 18_000)
        # Curated WSD senses preserved.
        self.assertEqual(len(lookup_senses("bank")), 2)
        # Expanded graph covers words outside the original 21-word list.
        algo = lookup_senses("algorithm")
        self.assertTrue(algo)
        self.assertIn("rule", algo[0].gloss.casefold())
        self.assertIn("rainfall", synonyms_for("rain"))


class IrV2Tests(unittest.TestCase):
    def test_bm25f_prefers_title_and_heading_over_body_mention(self) -> None:
        rows = [
            {
                "title": "General Science",
                "heading": "Notes",
                "body": "Many topics are discussed including solar energy and solar cells briefly.",
                "section_idx": 0,
            },
            {
                "title": "Solar energy",
                "heading": "Overview",
                "body": "Solar energy is radiant light and heat from the Sun harnessed by technologies.",
                "section_idx": 0,
            },
        ]
        ranked = score_and_rank_rows("solar energy", rows)
        self.assertEqual(ranked[0].row["title"], "Solar energy")
        self.assertGreater(ranked[0].bm25f, ranked[1].bm25f)

    def test_char_ngram_recovers_typos(self) -> None:
        rows = [
            {"title": "Photosynthesis", "heading": "", "body": "Process used by plants to convert light into energy."},
            {"title": "Thermodynamics", "heading": "", "body": "Branch of physics dealing with heat and work."},
        ]
        scores = compute_char_ngram_scores("photosyntesis", rows)
        self.assertGreater(scores[0], scores[1])
        ranked = score_and_rank_rows("photosyntesis", rows)
        self.assertEqual(ranked[0].row["title"], "Photosynthesis")

    def test_rm3_feedback_expands_top_doc_terms(self) -> None:
        docs_fields = [
            {"title": ["solar"], "heading": ["advantag"], "body": ["clean", "renew", "emiss", "sunlight"]},
            {"title": ["coal"], "heading": ["overview"], "body": ["fossil", "carbon", "pollut"]},
        ]
        fb = build_rm3_query({"solar": 1.0}, docs_fields, [2.0, 0.0], top_docs=1, fb_terms=4, alpha=0.7)
        self.assertIn("solar", fb)
        self.assertTrue(any(t in fb for t in ("renew", "clean", "sunlight", "emiss")))

    def test_cache_search_articles_handles_typo_and_filler(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = CacheStore(Path(tmp) / "c.sqlite3")
            cache.open()
            cache.index_article("Albert Einstein", "Albert Einstein was a theoretical physicist born in Germany.")
            cache.index_article("Photosynthesis", "Photosynthesis is used by green plants to convert sunlight.")
            hits_typo = cache.search_articles("Albrt Einstien", limit=2)
            self.assertTrue(hits_typo)
            self.assertEqual(hits_typo[0]["title"], "Albert Einstein")
            hits_filler = cache.search_articles("please quickly check Albert Einstein info", limit=2)
            self.assertTrue(hits_filler)
            self.assertEqual(hits_filler[0]["title"], "Albert Einstein")


class ParaphraseWrapperTests(unittest.TestCase):
    def test_conversational_wrappers_and_synonyms_route_cleanly(self) -> None:
        self.assertEqual(
            _strip_conversational_wrappers("Hey, could you please tell me capital of Gujarat if possible?"),
            "capital of Gujarat",
        )
        sess = SessionState(session_id="p1")
        for q, exp_intent in (
            ("Hey, could you please tell me meaning of resilience if possible?", "definition"),
            ("Quick question — main capital city of Gujarat, thanks!", "factoid"),
            ("Can you contrast Python and Java please?", "comparison"),
        ):
            n = normalise(q)
            l = identify_language_and_script(n.raw)
            fr = understand(n, l, sess)
            self.assertEqual(fr.intent, exp_intent, msg=f"Failed on {q!r}: got {fr.intent}")


if __name__ == "__main__":
    unittest.main()
