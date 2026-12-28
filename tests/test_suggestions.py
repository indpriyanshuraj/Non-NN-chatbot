"""Tests for context-based follow-up suggestions."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from assistant.pipeline.suggestions import build_suggestions


class TestSuggestions(unittest.TestCase):
    def test_definition_uses_the_word(self) -> None:
        out = build_suggestions(
            question="define pernicious",
            answer="**pernicious** (adj): having a harmful effect, especially in a gradual or subtle way.",
            route_class="definition",
            citations=[],
        )
        self.assertEqual(len(out), 3)
        self.assertIn("pernicious", out[0])

    def test_definition_never_offers_advantages(self) -> None:
        out = build_suggestions(
            question="define pernicious",
            answer="**pernicious** (adj): having a harmful effect.",
            route_class="definition",
            citations=[],
        )
        joined = " ".join(out).casefold()
        self.assertNotIn("disadvantage", joined)
        self.assertNotIn("how does", joined)

    def test_technology_answer_gets_how_and_disadvantages(self) -> None:
        out = build_suggestions(
            question="what is AES encryption",
            answer="AES is a symmetric block cipher algorithm used in TLS, designed in 1998.",
            route_class="factoid",
            citations=[],
        )
        self.assertIn("How does AES work?", out)
        self.assertIn("What are the disadvantages of AES?", out)
        self.assertIn("When was AES created?", out)

    def test_person_answer_gets_birth_and_more(self) -> None:
        out = build_suggestions(
            question="who was Albert Einstein",
            answer="Albert Einstein was a German-born physicist, born on 14 March 1879.",
            route_class="factoid",
            citations=[],
        )
        self.assertIn("What else did Einstein do?", out)
        self.assertIn("When was Einstein born?", out)

    def test_plain_factoid_gets_no_invented_angles(self) -> None:
        out = build_suggestions(
            question="what is the capital of India",
            answer="The capital of India is New Delhi.",
            route_class="factoid",
            citations=[],
        )
        joined = " ".join(out).casefold()
        self.assertNotIn("disadvantage", joined)
        self.assertNotIn("how does", joined)
        self.assertIn("Tell me more about India", out)

    def test_leading_verb_is_not_the_subject(self) -> None:
        out = build_suggestions(
            question="who invented the telephone",
            answer="Alexander Graham Bell invented the telephone.",
            route_class="factoid",
            citations=[],
        )
        self.assertTrue(all("invented the" not in s for s in out))
        self.assertIn("Tell me more about telephone", out)

    def test_proper_noun_is_the_subject(self) -> None:
        out = build_suggestions(question="what is the capital of India", answer="New Delhi", route_class="factoid", citations=[])
        self.assertIn("India", out[0])

    def test_computation_offers_steps_and_another_number(self) -> None:
        out = build_suggestions(question="what is 15% of 80", answer="12", route_class="computation", citations=[])
        self.assertIn("Show the steps", out)
        self.assertIn("Try another number", out)

    def test_citations_add_a_source_question(self) -> None:
        out = build_suggestions(question="who invented the telephone", answer="Bell", route_class="factoid", citations=[object()])
        self.assertIn("Where did you read that?", out)

    def test_tools_suggest_another_input(self) -> None:
        out = build_suggestions(question="how many words in the cat sat on the mat", answer="6", route_class="tools", citations=[])
        self.assertIn("Try another input", out)

    def test_always_three_and_unique(self) -> None:
        out = build_suggestions(question="hello", answer="hi", route_class="social", citations=[])
        self.assertEqual(len(out), 3)
        self.assertEqual(len(set(out)), 3)


class TestSuggestionsInEngine(unittest.IsolatedAsyncioTestCase):
    async def test_response_carries_suggestions(self) -> None:
        from assistant.config import Config
        from assistant.pipeline.engine import PipelineEngine
        from assistant.storage.session import SessionStore
        from assistant.types import AnswerRequest

        with tempfile.TemporaryDirectory() as d:
            cfg = Config(data_dir=Path(d), web_dir=Path(d))
            store = SessionStore(cfg.session_db_path)
            store.open()
            try:
                engine = PipelineEngine(cfg, store)
                resp = await engine.run(AnswerRequest(session_id="sug", text="what is 15% of 80"))
                self.assertEqual(len(resp.suggestions), 3)
                self.assertIn("Show the steps", resp.suggestions)
                self.assertEqual(resp.to_dict()["suggestions"], resp.suggestions)
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
