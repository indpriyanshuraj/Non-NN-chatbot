"""Tests for the expanded social, memory and factoid pattern/template coverage."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from assistant.config import Config
from assistant.pipeline.engine import PipelineEngine
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest


def intent_of(resp) -> str:
    for event in resp.trace:
        if event.stage == "understand":
            return event.decision
    return ""


class TestExpandedSocialPatterns(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Config(data_dir=Path(self.tmp.name), web_dir=Path(self.tmp.name))
        self.sessions = SessionStore(self.cfg.session_db_path)
        self.sessions.open()
        self.engine = PipelineEngine(self.cfg, self.sessions)

    async def asyncTearDown(self) -> None:
        self.sessions.close()
        self.tmp.cleanup()

    async def test_social_smalltalk_intents(self) -> None:
        cases = {
            "How are you?": "how_are_you",
            "How's it going?": "how_are_you",
            "Are you human?": "identity",
            "Who made you?": "identity",
            "help": "help",
            "what can I ask you": "help",
            "ok": "ack",
            "got it": "ack",
            "sorry": "sorry",
            "my bad": "sorry",
        }
        for text, intent in cases.items():
            resp = await self.engine.run(AnswerRequest(session_id="s", text=text))
            self.assertEqual(resp.route_class, "social", f"{text!r} -> {resp.route_class}")
            self.assertEqual(intent_of(resp), intent, f"{text!r} -> {intent_of(resp)}")
            self.assertTrue(resp.answer.strip(), f"empty answer for {text!r}")

    async def test_repair_phrasings(self) -> None:
        for text in ("I meant the other one", "That's not what I asked", "No, I said weather"):
            resp = await self.engine.run(AnswerRequest(session_id="r", text=text))
            self.assertEqual(intent_of(resp), "repair", f"{text!r} -> {intent_of(resp)}")

    async def test_expanded_memory_phrasings(self) -> None:
        await self.engine.run(AnswerRequest(session_id="m", text="I live in Junagadh"))
        city = await self.engine.run(AnswerRequest(session_id="m", text="Where do I live?"))
        self.assertEqual(intent_of(city), "memory_city")
        self.assertIn("Junagadh", city.answer)

        name = await self.engine.run(AnswerRequest(session_id="m", text="What's my name?"))
        self.assertEqual(intent_of(name), "memory_who_am_i")

        remember = await self.engine.run(AnswerRequest(session_id="m", text="Do you remember me?"))
        self.assertEqual(intent_of(remember), "memory_remember")
        self.assertIn("remember", remember.answer.casefold())

    async def test_expanded_factoid_slot_patterns(self) -> None:
        born = await self.engine.run(AnswerRequest(session_id="f", text="When was Vikram Sarabhai born?"))
        self.assertEqual(intent_of(born), "factoid")

        founded = await self.engine.run(AnswerRequest(session_id="f", text="Who founded the Indian Space Research Organisation?"))
        self.assertEqual(intent_of(founded), "factoid")

    async def test_poem_topics_rhyme_verified(self) -> None:
        for topic in ("moon", "school", "friend", "river", "city"):
            resp = await self.engine.run(
                AnswerRequest(session_id="p", text=f"Write a poem about the {topic}")
            )
            self.assertIn("rhyme verified", resp.answer, f"topic {topic}")

    async def test_template_rotation_varies_by_turn(self) -> None:
        seen = set()
        for _ in range(4):
            resp = await self.engine.run(AnswerRequest(session_id="t", text="thanks"))
            seen.add(resp.answer)
        self.assertGreater(len(seen), 1, "thanks templates never rotated")


if __name__ == "__main__":
    unittest.main()
