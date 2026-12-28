"""Tests for Tier 3 classical NLG & multi-hop IR:
- Proposition-to-text aggregation, gender-aware REG, PCFG N-best ranking, clause-aware compression
- HippoRAG-style Personalized PageRank (`EntityChunkPPRGraph`) true 2-hop retrieval
- Linear pairwise LTR reranker (`LinearPairwiseLTR`) + answer-type compatibility
"""

from __future__ import annotations

import time
import unittest

from assistant.nonfact.realiser_nlg import Proposition, compress_to_word_budget, realise_propositions
from assistant.pipeline.ltr_reranker import answer_type_compatibility, get_ltr_reranker, proximity_score, rank_rows_ltr
from assistant.pipeline.ppr_graph import EntityChunkPPRGraph, ppr_rank_rows


class RealiserNlgTier3Tests(unittest.TestCase):
    def test_clause_aggregation_and_gender_reg(self) -> None:
        props = [
            Proposition("Iron", "symbol", "Fe"),
            Proposition("Iron", "atomic number", "26"),
            Proposition("Iron", "density", "7.874", "g/cm³"),
        ]
        out = realise_propositions(props, use_lm=False)
        self.assertIn("Iron", out)
        self.assertIn("Fe", out)
        self.assertIn("26", out)
        self.assertIn("7.874 g/cm³", out)
        # Aggregated into ONE sentence instead of 3 repetitive "Iron has..." lines!
        import re as _re

        self.assertEqual(len([s for s in _re.split(r"\.(?:\s|$)", out) if s.strip()]), 1)

        # Gender-aware REG: Maya Angelou -> She (when repeated across chunks or prev_text).
        maya_out = realise_propositions(
            [Proposition("Maya Angelou", "category", "poet")],
            prev_text="We were discussing Maya Angelou earlier.",
            use_lm=False,
        )
        self.assertTrue(maya_out.startswith("She ") or "she " in maya_out.casefold())

        rohan_out = realise_propositions(
            [Proposition("Rohan Sharma", "category", "engineer")],
            prev_text="Rohan Sharma visited the workshop.",
            use_lm=False,
        )
        self.assertTrue(rohan_out.startswith("He ") or "he " in rohan_out.casefold())

    def test_clause_aware_compression_preserves_clean_ending(self) -> None:
        txt = (
            "Solar power (which uses photovoltaic panels installed across rooftops and open fields) "
            "converts sunlight into electricity; meanwhile, grid storage balances overnight demand."
        )
        comp = compress_to_word_budget(txt, 10)
        self.assertLessEqual(len(comp.split()), 10)
        self.assertTrue(comp.endswith("."))
        self.assertNotIn("which uses", comp)


class PprGraphRetrievalTests(unittest.TestCase):
    def test_two_hop_entity_bridge_outranks_distractor(self) -> None:
        # Query mentions "AlphaTech". Chunk 0 bridges AlphaTech -> PhotonChip.
        # Chunk 1 mentions PhotonChip -> QuantumLab (ZERO direct mention of AlphaTech!).
        # Chunk 2 is an unrelated distractor.
        rows = [
            {"title": "AlphaTech", "heading": "Products", "body": "AlphaTech designed the PhotonChip processor in Zurich.", "section_idx": 0},
            {"title": "QuantumLab", "heading": "Partners", "body": "QuantumLab runs PhotonChip benchmarks inside cryogenic chambers.", "section_idx": 0},
            {"title": "Bakery", "heading": "Bread", "body": "Sourdough bread ferments slowly using flour, salt, and water.", "section_idx": 0},
        ]
        graph = EntityChunkPPRGraph(rows)
        t0 = time.perf_counter()
        scores = graph.score("AlphaTech", alpha=0.72, iters=12)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.assertGreater(scores["AlphaTech#0"], scores["QuantumLab#0"])
        self.assertGreater(scores["QuantumLab#0"], scores["Bakery#0"])
        self.assertLess(elapsed_ms, 50.0)

        quick = ppr_rank_rows("AlphaTech", rows)
        self.assertGreater(quick["QuantumLab#0"], quick["Bakery#0"])


class PairwiseLtrRerankerTests(unittest.TestCase):
    def test_answer_type_proximity_and_pairwise_ranking(self) -> None:
        self.assertEqual(answer_type_compatibility("When was Python released?", "Released in 1991 by Guido."), 1.0)
        self.assertEqual(answer_type_compatibility("When was Python released?", "Python is a clean language."), 0.0)
        self.assertEqual(answer_type_compatibility("Who invented radio?", "Guglielmo Marconi pioneered radio."), 1.0)
        self.assertEqual(answer_type_compatibility("How many moons does Mars have?", "Mars has 2 moons."), 1.0)
        self.assertGreater(
            proximity_score(["solar", "power"], "Solar power converts sunlight"),
            proximity_score(["solar", "power"], "Solar systems across planets rely on vast distances before mentioning power."),
        )

        ltr = get_ltr_reranker()
        self.assertAlmostEqual(float(ltr.weights.sum()), 1.0, places=5)
        self.assertTrue(all(w > 0.0 for w in ltr.weights))

        rows = [
            {"title": "Python", "heading": "Style", "body": "Python emphasizes readability and indentation.", "section_idx": 0},
            {"title": "Python", "heading": "History", "body": "Python was first released in 1991.", "section_idx": 1},
        ]
        order = rank_rows_ltr(
            "When was Python released?",
            "Python",
            rows,
            bm25f_map={"Python#0": 0.6, "Python#1": 0.6},
            char_map={"Python#0": 0.5, "Python#1": 0.5},
            rm3_map={"Python#0": 0.5, "Python#1": 0.5},
            ppr_map={"Python#0": 0.5, "Python#1": 0.5},
            svd_map={"Python#0": 0.4, "Python#1": 0.4},
            matched_headings=[],
        )
        self.assertEqual(order[0], "Python#1")


if __name__ == "__main__":
    unittest.main()
