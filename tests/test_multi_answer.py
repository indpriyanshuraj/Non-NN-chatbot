"""Tests for multi-question splitting and the merged multi-part answer."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from assistant.config import Config
from assistant.nlp.slots import split_multi_questions
from assistant.pipeline.engine import PipelineEngine
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest


class TestMultiQuestionSplitter(unittest.TestCase):
    def test_question_marks(self) -> None:
        self.assertEqual(
            split_multi_questions("What time is it? Who are you?"),
            ["What time is it?", "Who are you?"],
        )

    def test_semicolons(self) -> None:
        self.assertEqual(split_multi_questions("Tell me a joke; what is 2+2"), ["Tell me a joke", "what is 2+2"])

    def test_numbered_list(self) -> None:
        text = "1. What is 2+2?\n2. Capital of India?\n3. Tell me a joke"
        self.assertEqual(split_multi_questions(text), ["What is 2+2?", "Capital of India?", "Tell me a joke"])

    def test_bulleted_list(self) -> None:
        text = "- What time is it?\n- Tell me a joke"
        self.assertEqual(split_multi_questions(text), ["What time is it?", "Tell me a joke"])

    def test_and_also_join(self) -> None:
        self.assertEqual(split_multi_questions("what is gravity and also who found it"), ["what is gravity", "who found it"])

    def test_plain_multiline_prose_is_not_split(self) -> None:
        text = "line one\nline two\nline three"
        self.assertEqual(split_multi_questions(text), [text])

    def test_caps_at_five_parts(self) -> None:
        text = "? ".join(f"question number {i}" for i in range(1, 8)) + "?"
        self.assertLessEqual(len(split_multi_questions(text)), 5)


class TestMergedMultiAnswer(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Config(data_dir=Path(self.tmp.name), web_dir=Path(self.tmp.name))
        self.sessions = SessionStore(self.cfg.session_db_path)
        self.sessions.open()
        self.engine = PipelineEngine(self.cfg, self.sessions)

    async def asyncTearDown(self) -> None:
        self.sessions.close()
        self.tmp.cleanup()

    async def test_three_part_question_returns_three_answers(self) -> None:
        resp = await self.engine.run(
            AnswerRequest(session_id="m1", text="What is 2+2? What time is it? Tell me a joke")
        )
        self.assertEqual(resp.route_class, "multi")
        self.assertIn("1.", resp.answer)
        self.assertIn("2.", resp.answer)
        self.assertIn("3.", resp.answer)

    async def test_numbered_list_is_answered_in_order(self) -> None:
        resp = await self.engine.run(
            AnswerRequest(session_id="m2", text="1. What is 5 times 5?\n2. What is 10% of 200?")
        )
        self.assertEqual(resp.route_class, "multi")
        self.assertIn("25", resp.answer)
        self.assertIn("20", resp.answer)


if __name__ == "__main__":
    unittest.main()
