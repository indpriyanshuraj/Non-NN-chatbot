"""Tests for the 9-stage pipeline skeleton, language ID baseline, and edge cases."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from assistant.config import Config
from assistant.pipeline.engine import PipelineEngine
from assistant.pipeline.language import identify_language_and_script
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest, PIPELINE_STAGES


class TestLanguageBaseline(unittest.TestCase):
    def test_spec_examples(self) -> None:
        en = identify_language_and_script("Hello, how are you?")
        self.assertEqual(en.language, "en")
        self.assertEqual(en.script, "Latin")
        self.assertFalse(en.romanized)

        hi_rom = identify_language_and_script("Aap kaise ho?")
        self.assertEqual(hi_rom.language, "hi")
        self.assertEqual(hi_rom.script, "Latin")
        self.assertTrue(hi_rom.romanized)

        gu_rom = identify_language_and_script("Kem cho?")
        self.assertEqual(gu_rom.language, "gu")
        self.assertEqual(gu_rom.script, "Latin")
        self.assertTrue(gu_rom.romanized)

        mixed = identify_language_and_script("Namaste, how are you?")
        self.assertTrue(mixed.mixed)

        hi_dev = identify_language_and_script("आप कैसे हो?")
        self.assertEqual(hi_dev.language, "hi")
        self.assertEqual(hi_dev.script, "Devanagari")
        self.assertFalse(hi_dev.romanized)

    def test_short_input_abstains(self) -> None:
        for word in ("hi", "ok"):
            res = identify_language_and_script(word)
            self.assertTrue(res.abstained)


class TestPipelineEngine(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Config(data_dir=Path(self.tmp.name), web_dir=Path(self.tmp.name))
        self.sessions = SessionStore(self.cfg.session_db_path)
        self.sessions.open()
        self.engine = PipelineEngine(self.cfg, self.sessions)

    async def asyncTearDown(self) -> None:
        self.sessions.close()
        self.tmp.cleanup()

    async def test_emits_all_nine_stages_in_order(self) -> None:
        resp = await self.engine.run(AnswerRequest(session_id="s1", text="Hello!"))
        self.assertEqual(tuple(e.stage for e in resp.trace), PIPELINE_STAGES)
        self.assertEqual(resp.route_class, "social")
        self.assertGreater(resp.confidence, 0.8)

    async def test_empty_and_too_long_edge_cases(self) -> None:
        empty = await self.engine.run(AnswerRequest(session_id="s2", text="   "))
        self.assertIn("empty", empty.answer.casefold())

        long_text = " ".join(["word"] * 520)
        too_long = await self.engine.run(AnswerRequest(session_id="s2", text=long_text))
        self.assertIn("520", too_long.answer)

    async def test_explicit_profile_memory_and_local_clock(self) -> None:
        save = await self.engine.run(AnswerRequest(session_id="mem1", text="My name is Priyanshu"))
        self.assertIn("Priyanshu", save.answer)

        who = await self.engine.run(AnswerRequest(session_id="mem1", text="Who am I?"))
        self.assertIn("Priyanshu", who.answer)

        now_resp = await self.engine.run(AnswerRequest(session_id="mem1", text="What time is it?"))
        self.assertEqual(now_resp.route_class, "live_data")
        self.assertEqual(now_resp.confidence, 1.0)

    async def test_unwired_factoid_abstains_honestly(self) -> None:
        resp = await self.engine.run(
            AnswerRequest(session_id="f1", text="Who invented the telephone?")
        )
        self.assertEqual(resp.route_class, "factoid")
        self.assertLess(resp.confidence, 0.4)
        self.assertIn("Milestone 1", resp.answer)


if __name__ == "__main__":
    unittest.main()
