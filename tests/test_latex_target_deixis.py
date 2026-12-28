"""Tests for near-target word selection, deixis/pointing resolution, LaTeX format protection & launcher."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from assistant.config import Config
from assistant.nlp.deixis import extract_artifact_items, resolve_deixis
from assistant.nlp.length_control import select_to_word_target
from assistant.pipeline.engine import PipelineEngine
from assistant.pipeline.format import polish_markdown
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest, DiscourseState, SessionState, TopicFrame


_LONG_PARAGRAPH = (
    "Solar energy converts sunlight into clean electrical power using semiconductor photovoltaic cells across rooftops and utility arrays. "
    "Modern silicon panels convert roughly twenty percent of incoming sunlight while requiring very little routine maintenance after installation. "
    "Distributed solar generation reduces transmission losses because electricity is consumed near where it is captured during daylight hours. "
    "Grid operators pair solar farms with lithium batteries and pumped hydro storage to supply reliable power after sunset. "
    "Upfront hardware and inverter costs have fallen sharply over the past decade thanks to global manufacturing scale. "
    "Recycling programs are expanding to recover silver, glass, and silicon cleanly when older panels retire."
)


class TestTargetLengthDeixisAndFormatting(unittest.TestCase):
    def test_select_to_word_target_hits_near_100_not_15(self) -> None:
        body, meta = select_to_word_target(_LONG_PARAGRAPH, 95, hard_cap=105, mode="approx")
        wc = len(body.split())
        self.assertGreaterEqual(wc, 75, f"Expected near 95 words, got {wc}: {body}")
        self.assertLessEqual(wc, 105)
        self.assertEqual(meta["shortfall_note"], "")

        # Short source reports shortfall honestly without fabricating padding.
        short_src = "Rain nourishes crops and fills rivers cleanly."
        s_body, s_meta = select_to_word_target(short_src, 100, hard_cap=100, mode="approx")
        self.assertEqual(s_body, short_src)
        self.assertIn("below the requested", str(s_meta["shortfall_note"]))

    def test_deixis_ordinals_numbers_demonstratives_and_ambiguity(self) -> None:
        prev = "### Steps\n\n1. Wash the rice gently.\n2. Soak it for 20 minutes.\n3. Cook covered for 15 minutes."
        disc = DiscourseState(
            active_topic=TopicFrame(
                topic="Cooking rice",
                last_artifact={"kind": "steps", "title": "Cooking rice", "text_preview": prev},
            )
        )
        sess = SessionState(session_id="d1")
        self.assertEqual(len(extract_artifact_items(prev)), 3)

        r_ord = resolve_deixis("explain the second point", disc, sess)
        self.assertTrue(r_ord.has_pointer)
        self.assertFalse(r_ord.ambiguous)
        self.assertIn("Soak", r_ord.resolved_text)

        r_last = resolve_deixis("tell me about the last item", disc, sess)
        self.assertIn("15 minutes", r_last.resolved_text)

        r_num = resolve_deixis("explain those numbers", disc, sess)
        self.assertEqual(r_num.pointer_kind, "number")
        self.assertIn("20", r_num.resolved_text)

        r_oob = resolve_deixis("explain point 9", disc, sess)
        self.assertTrue(r_oob.ambiguous)
        self.assertIn("3", r_oob.clarification)

        r_empty = resolve_deixis("explain that", DiscourseState(), SessionState(session_id="empty"))
        self.assertTrue(r_empty.ambiguous)

    def test_engine_ordinal_pointing_and_latex_mermaid_protection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = Config(data_dir=Path(td))
            store = SessionStore(cfg.session_db_path)
            store.open()
            try:
                store.save_discourse(
                    "ptr1",
                    DiscourseState(
                        active_topic=TopicFrame(
                            topic="Solar",
                            last_artifact={
                                "kind": "factoid",
                                "title": "Solar",
                                "text_preview": "- Cuts carbon emissions.\n- Requires battery storage at night.\n- Low upkeep cost.",
                            },
                        )
                    ),
                )
                engine = PipelineEngine(cfg, store, sources=None, cache=None)

                async def run() -> None:
                    r1 = await engine.run(AnswerRequest(session_id="ptr1", text="explain the second point"))
                    self.assertIn("battery storage", r1.answer.casefold())
                    self.assertTrue(any(e.decision == "deixis_resolved" for e in r1.trace))

                    r2 = await engine.run(AnswerRequest(session_id="ptr2", text="explain that"))
                    self.assertEqual(r2.route_class, "ambiguous")
                    self.assertIn("pointing to", r2.answer.casefold())

                    r_sum = await engine.run(
                        AnswerRequest(session_id="ptr3", text=f"Summarize in 80 words:\n{_LONG_PARAGRAPH}")
                    )
                    self.assertGreaterEqual(len(r_sum.answer.split()), 60)

                asyncio.run(run())
            finally:
                store.close()

        # LaTeX math and Mermaid blocks must NEVER have numbers bolded inside them!
        sample = "Formula $$E = mc^2 + 2025$$ and inline $x^2 + 1999$.\n\n```mermaid\nflowchart TD\nA[Step 2025] --> B[Done]\n```"
        out = polish_markdown(sample)
        self.assertIn("$$E = mc^2 + 2025$$", out)
        self.assertIn("$x^2 + 1999$", out)
        self.assertIn("A[Step 2025] --> B[Done]", out)
        self.assertNotIn("**2025**", out)
        self.assertNotIn("**1999**", out)


if __name__ == "__main__":
    unittest.main()
