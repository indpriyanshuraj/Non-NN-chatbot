"""Tests for Sarvam Phase 2: compositional frames, specialised reasoning engines, RRF, and intent expansion."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from assistant.config import Config
from assistant.nlp.frames import extract_compositional_frame
from assistant.nlp.intent_classifier import MaxEntIntentClassifier
from assistant.pipeline.rag import rrf_fuse, retrieve_aspect_answer, split_wikipedia_sections
from assistant.pipeline.reasoning import deep_reason
from assistant.storage.cache import CacheStore
from assistant.storage.session import SessionStore
from assistant.tools.reasoning_engines import (
    CausalEngine,
    DecisionEngine,
    SpatialEngine,
    TemporalEngine,
)
from assistant.types import AspectSpec, SessionState


class SarvamPhase2Tests(unittest.IsolatedAsyncioTestCase):
    def test_compositional_frame_minecraft_counterfactual(self) -> None:
        f = extract_compositional_frame(
            "If Minecraft stopped receiving updates, would its modding community survive?"
        )
        self.assertEqual(f.entity, "Minecraft")
        self.assertEqual(f.condition, "updates = stopped")
        self.assertEqual(f.subject, "modding community")
        self.assertEqual(f.question, "community_survive")
        self.assertIn("counterfactual", f.required_reasoning)

    def test_compositional_frame_decision_importance_temporal_spatial(self) -> None:
        fd = extract_compositional_frame("Is Python preferable to Java for fast prototyping?")
        self.assertEqual(fd.question, "decision_tradeoff")
        self.assertEqual(fd.options, ["Python", "Java"])
        self.assertIn("performance", fd.constraints)

        fi = extract_compositional_frame("What made the telephone important for society?")
        self.assertEqual(fi.entity, "telephone")
        self.assertEqual(fi.subject, "society")
        self.assertEqual(fi.question, "importance")

        ft = extract_compositional_frame("Did the Wright brothers fly before the telephone was patented?")
        self.assertEqual(ft.question, "temporal_order")
        self.assertIn("temporal", ft.required_reasoning)

        fs = extract_compositional_frame("Is Surat in India?")
        self.assertEqual(fs.entity, "Surat")
        self.assertEqual(fs.secondary_entity, "India")
        self.assertEqual(fs.question, "spatial_containment")

    def test_temporal_spatial_decision_causal_engines(self) -> None:
        t_out = TemporalEngine.compare_events("Telephone patent", 1876, "Wright flight", 1903)
        self.assertIsNotNone(t_out)
        assert t_out is not None
        self.assertIn("27 years before", t_out.summary)
        self.assertEqual(t_out.status, "derived")
        self.assertIsNone(TemporalEngine.compare_events("A", None, "B", 1903))

        s_out = SpatialEngine.check_containment(
            "Surat",
            "India",
            [("Surat", "Gujarat"), ("Gujarat", "India")],
        )
        self.assertIsNotNone(s_out)
        assert s_out is not None
        self.assertIn("Gujarat", s_out.summary)
        self.assertEqual(s_out.status, "derived")
        self.assertIsNone(SpatialEngine.check_containment("Surat", "Japan", [("Surat", "Gujarat")]))

        d_unscored = DecisionEngine.evaluate("SQLite", "PostgreSQL", ["cost", "scale"])
        self.assertEqual(d_unscored.status, "unverified")
        self.assertIn("won't invent ratings", d_unscored.summary)

        d_scored = DecisionEngine.evaluate(
            "SQLite",
            "PostgreSQL",
            ["cost", "scale"],
            evidence_a={"cost": 9, "scale": 4},
            evidence_b={"cost": 6, "scale": 9},
        )
        self.assertEqual(d_scored.status, "derived")
        self.assertIn("PostgreSQL", d_scored.summary)

        chains = CausalEngine.chain_indirect(
            [
                ("pesticide exposure", "colony decline", 0.8),
                ("colony decline", "lower pollination", 0.8),
            ],
            max_hops=3,
        )
        self.assertEqual(len(chains), 1)
        src, dst, conf, path = chains[0]
        self.assertEqual(src, "pesticide exposure")
        self.assertEqual(dst, "lower pollination")
        self.assertLess(conf, 0.8)
        self.assertEqual(len(path), 3)

    def test_rrf_fuse_rewards_consensus(self) -> None:
        fused = rrf_fuse(
            [
                ["doc_a", "doc_b", "doc_c"],
                ["doc_b", "doc_c", "doc_a"],
                ["doc_b", "doc_a", "doc_d"],
            ],
            k=60,
        )
        self.assertEqual(fused[0][0], "doc_b")
        self.assertGreater(fused[0][1], fused[1][1])

    async def test_rag_and_deep_reason_with_expanded_fixture(self) -> None:
        fixture_path = Path(__file__).resolve().parent.parent / "eval" / "retrieval_fixture.json"
        fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(fixture), 30)

        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config.from_env(data_dir=Path(tmp))
            cache = CacheStore(cfg.cache_db_path, max_bytes=cfg.cache_max_bytes)
            cache.open()
            sessions = SessionStore(cfg.session_db_path)
            sessions.open()
            try:
                for title, item in fixture.items():
                    body = str(item["extract"])
                    cache.index_article(title, body)
                    cache.index_article_sections(title, split_wikipedia_sections(body), url=str(item["url"]))

                # Aspect RAG with RRF ranking
                asp_res = await retrieve_aspect_answer(
                    "advantages of solar power",
                    AspectSpec(primary="pros"),
                    cache=cache,
                )
                self.assertIsNotNone(asp_res)
                assert asp_res is not None
                self.assertEqual(asp_res.topic, "Solar power")
                self.assertIn("renewable", asp_res.answer.casefold())

                sess = SessionState(session_id="s-phase2")

                # Minecraft counterfactual uses frame entity & modding subject
                mc = await deep_reason(
                    "If Minecraft stopped receiving updates, would its modding community survive?",
                    session=sess,
                    session_store=sessions,
                    cache=cache,
                )
                self.assertEqual(mc.mode, "counterfactual")
                self.assertEqual(mc.frame.get("entity"), "Minecraft")
                self.assertIn("Minecraft", mc.concepts)
                self.assertIn("modding", mc.answer.casefold())

                # Grounded SpatialEngine transitive containment: Surat -> Gujarat -> India
                sp = await deep_reason(
                    "Is Surat in India?",
                    session=sess,
                    session_store=sessions,
                    cache=cache,
                )
                self.assertEqual(sp.mode, "spatial")
                self.assertIn("spatial_engine", sp.rules_fired)
                self.assertEqual(sp.answer_status, "derived")
                self.assertIn("Gujarat", sp.answer)

                # Grounded TemporalEngine comparison
                tm = await deep_reason(
                    "Did the Wright brothers fly before the telephone was patented?",
                    session=sess,
                    session_store=sessions,
                    cache=cache,
                )
                self.assertEqual(tm.mode, "temporal")
                self.assertIn("temporal_engine", tm.rules_fired)
                self.assertIn("1903", tm.answer)
                self.assertIn("1876", tm.answer)

                # Causal multi-hop chain with correlation caveat
                cz = await deep_reason(
                    "Why does pesticide exposure affect honey bees?",
                    session=sess,
                    session_store=sessions,
                    cache=cache,
                )
                self.assertEqual(cz.mode, "causal")
                self.assertIn("pollination", cz.answer.casefold())
                self.assertIn("correlation", cz.answer.casefold())

                # DecisionEngine never invents scores
                dc = await deep_reason(
                    "Should I choose SQLite or PostgreSQL for scale?",
                    session=sess,
                    session_store=sessions,
                    cache=cache,
                )
                self.assertEqual(dc.mode, "decision")
                self.assertIn("decision_engine", dc.rules_fired)
                self.assertEqual(dc.answer_status, "unverified")
            finally:
                cache.close()
                sessions.close()

    def test_expanded_intent_classifier_unseen_comparisons(self) -> None:
        clf = MaxEntIntentClassifier()
        for q in (
            "Is Ruby preferable to Perl?",
            "What advantages does Linux have over macOS?",
            "Between bikes and scooters, which is better?",
        ):
            intent, _, _ = clf.predict(q)
            self.assertEqual(intent, "comparison", f"Unexpected intent {intent!r} for {q!r}")


if __name__ == "__main__":
    unittest.main()
