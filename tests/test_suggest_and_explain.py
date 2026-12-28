"""Tests for the open-ended 'suggest' intent and explain-style factoids."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from assistant.config import Config
from assistant.nonfact.ideas import detect_domain, extract_topic, ideas_for
from assistant.pipeline.engine import PipelineEngine
from assistant.sources.registry import SourceRegistry
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest, Citation

LONG_EXTRACT = (
    "Quantum computing is a type of computation that harnesses quantum mechanical phenomena. "
    "A quantum computer uses qubits which can be in superposition. "
    "Entanglement links qubits so measuring one tells you about another. "
    "Interference lets algorithms cancel wrong paths and amplify right ones. "
    "Shor's algorithm factors integers faster than the best known classical method. "
    "Grover's algorithm searches an unsorted database in square-root time. "
    "Decoherence and error correction are the main engineering obstacles. "
    "Superconducting circuits and trapped ions are two leading hardware approaches."
)


class _FakeWiki:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def _cite(self, title: str) -> Citation:
        return Citation(source="wikipedia", title=title, url="https://en.wikipedia.org/wiki/" + title.replace(" ", "_"))

    async def summary(self, title: str):
        self.calls.append("summary")
        return {
            "title": "Quantum computing",
            "extract": LONG_EXTRACT[:240],
            "description": "Use of quantum-mechanical phenomena for computation",
            "type": "standard",
            "stale": False,
            "citation": self._cite("Quantum computing"),
        }

    async def search(self, query: str, *, limit: int = 5):
        self.calls.append("search")
        return [
            {
                "title": "Quantum computing",
                "snippet": "Quantum computing is a type of computation.",
                "url": "https://en.wikipedia.org/wiki/Quantum_computing",
                "citation": self._cite("Quantum computing"),
                "stale": False,
            },
            {
                "title": "Qubit",
                "snippet": "The qubit is the basic unit of quantum information.",
                "url": "https://en.wikipedia.org/wiki/Qubit",
                "citation": self._cite("Qubit"),
                "stale": False,
            },
        ]

    async def extract(self, title: str, *, chars: int = 2000):
        self.calls.append("extract")
        return {"title": title, "extract": LONG_EXTRACT, "citation": self._cite(title)}


class TestIdeasBank(unittest.TestCase):
    def test_domains(self) -> None:
        self.assertEqual(detect_domain("give me ideas for a school project"), "school project")
        self.assertEqual(detect_domain("recommend me a book"), "reading")
        self.assertEqual(detect_domain("what should I do this weekend"), "trip")
        self.assertEqual(detect_domain("suggest me some things"), "general")

    def test_ideas_are_concrete(self) -> None:
        domain, items = ideas_for("ideas for a school project")
        self.assertEqual(domain, "school project")
        self.assertGreaterEqual(len(items), 4)
        self.assertTrue(all(len(i) > 20 for i in items))

    def test_topic_extraction(self) -> None:
        self.assertEqual(extract_topic("suggest ideas about quantum computing"), "quantum computing")
        self.assertEqual(extract_topic("suggest me some things"), "")


class TestSuggestInPipeline(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Config(data_dir=Path(self.tmp.name), web_dir=Path(self.tmp.name))
        self.store = SessionStore(self.cfg.session_db_path)
        self.store.open()
        self.engine = PipelineEngine(self.cfg, self.store)

    async def asyncTearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    async def test_offline_suggestions_answer(self) -> None:
        for text in (
            "suggest me some things",
            "give me some ideas for a school project",
            "recommend me a book",
        ):
            resp = await self.engine.run(AnswerRequest(session_id="sg", text=text))
            self.assertEqual(resp.route_class, "suggest", text)
            self.assertIn("- ", resp.answer, text)
            self.assertGreaterEqual(len(resp.suggestions), 1)

    async def test_school_project_ideas_are_domain_specific(self) -> None:
        resp = await self.engine.run(AnswerRequest(session_id="sg2", text="ideas for a school project"))
        self.assertIn("solar cooker", resp.answer)


class TestExplainGoesDeep(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Config(data_dir=Path(self.tmp.name), web_dir=Path(self.tmp.name))
        self.store = SessionStore(self.cfg.session_db_path)
        self.store.open()
        self.wiki = _FakeWiki()
        self.sources = SourceRegistry(wikipedia=self.wiki)
        self.engine = PipelineEngine(self.cfg, self.store, sources=self.sources)

    async def asyncTearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    async def test_explain_routes_to_factoid(self) -> None:
        resp = await self.engine.run(AnswerRequest(session_id="ex", text="explain quantum computers in detail"))
        self.assertEqual(resp.route_class, "factoid")

    async def test_detail_uses_the_longer_extract(self) -> None:
        resp = await self.engine.run(AnswerRequest(session_id="ex2", text="explain quantum computing in detail"))
        self.assertIn("extract", self.wiki.calls)
        self.assertGreater(len(resp.answer), 300)

    async def test_short_question_uses_the_summary(self) -> None:
        await self.engine.run(AnswerRequest(session_id="ex3", text="what is quantum computing"))
        self.assertIn("summary", self.wiki.calls)


if __name__ == "__main__":
    unittest.main()
