"""Unit & integration tests for P1 emoji, emoticon, irony, Unicode math, and feedback layer."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from assistant.config import Config
from assistant.nlp.symbols import extract_symbols, normalize_math_symbols
from assistant.nonfact.pragmatics import analyze_pragmatics
from assistant.pipeline.engine import PipelineEngine
from assistant.storage.session import SessionStore
from assistant.tools.safe_expr import safe_eval
from assistant.tools.texttools import count_emojis, strip_emojis
from assistant.types import AnswerRequest


def _make_engine(tmp_dir: str) -> tuple[PipelineEngine, SessionStore]:
    cfg = Config(data_dir=Path(tmp_dir))
    store = SessionStore(cfg.session_db_path)
    store.open()
    return PipelineEngine(cfg, store, sources=None, cache=None), store


class TestSymbolsP1(unittest.TestCase):
    def test_extract_symbols_categories_operators_and_markers(self) -> None:
        s1 = extract_symbols("Thanks a lot 🙏❤️")
        self.assertEqual(s1.reaction, "thanks")
        self.assertGreater(s1.sentiment_hint, 0.7)
        self.assertFalse(s1.is_symbol_only)

        s2 = extract_symbols("5 stars 🙄")
        self.assertEqual(s2.reaction, "sarcasm")
        self.assertLess(s2.sentiment_hint, 0.0)

        s3 = extract_symbols("12 × 8 → 96, ₹500 @notes.md #math 25°C")
        self.assertIn("×", s3.operators)
        self.assertIn("→", s3.operators)
        self.assertIn("₹", s3.currencies)
        self.assertIn("°C", s3.units)
        self.assertIn("@notes.md", s3.markers)
        self.assertIn("#math", s3.markers)

        s4 = extract_symbols(":)")
        self.assertEqual(s4.reaction, "thanks")
        self.assertTrue(s4.is_symbol_only)

        self.assertEqual(extract_symbols("??").reaction, "question")
        self.assertTrue(extract_symbols("??").is_symbol_only)

    def test_math_symbol_normalization_and_safe_eval(self) -> None:
        self.assertEqual(normalize_math_symbols("5² + 3²"), "5**2 + 3**2")
        self.assertEqual(normalize_math_symbols("√16 × 2"), "sqrt(16) * 2")
        self.assertEqual(safe_eval("12 × 8").value, 96)
        self.assertEqual(safe_eval("20 ÷ 4").value, 5)
        self.assertEqual(safe_eval("5² + 3²").value, 34)
        self.assertEqual(safe_eval("√16 + 2").value, 6)
        self.assertTrue(safe_eval("10 ≥ 5").value)
        self.assertTrue(safe_eval("4 ≠ 5").value)

    def test_emoji_irony_in_pragmatics(self) -> None:
        r1 = analyze_pragmatics("Great 😡")
        self.assertEqual(r1.cue, "sarcasm_emoji")
        self.assertGreaterEqual(r1.confidence, 0.85)

        r2 = analyze_pragmatics("5 stars 🙄")
        self.assertEqual(r2.cue, "sarcasm_emoji")

    def test_pipeline_standalone_emojis_feedback_and_unicode_math(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            engine, store = _make_engine(td)
            try:
                async def run() -> None:
                    r_ok = await engine.run(AnswerRequest(session_id="sym1", text="👍"))
                    self.assertEqual(r_ok.route_class, "social")
                    self.assertEqual(store.get_discourse("sym1").last_user_feedback, "positive")

                    r_bad = await engine.run(AnswerRequest(session_id="sym1", text="👎"))
                    self.assertEqual(r_bad.route_class, "pragmatic")
                    self.assertEqual(store.get_discourse("sym1").last_user_feedback, "negative")

                    r_q = await engine.run(AnswerRequest(session_id="sym2", text="??"))
                    self.assertIn(r_q.route_class, {"social", "ambiguous"})

                    r_irony = await engine.run(AnswerRequest(session_id="sym3", text="Great 😡"))
                    self.assertEqual(r_irony.route_class, "pragmatic")
                    self.assertIn("irony", r_irony.answer.casefold())

                    r_mul = await engine.run(AnswerRequest(session_id="sym4", text="12 × 8"))
                    self.assertEqual(r_mul.route_class, "computation")
                    self.assertIn("96", r_mul.answer)

                    r_sq = await engine.run(AnswerRequest(session_id="sym4", text="5² + 3²"))
                    self.assertEqual(r_sq.route_class, "computation")
                    self.assertIn("34", r_sq.answer)

                    # Preserve existing texttools helpers intact.
                    self.assertEqual(count_emojis("hi 😊🔥"), 2)
                    self.assertEqual(strip_emojis("hi 😊🔥"), "hi")

                asyncio.run(run())
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
