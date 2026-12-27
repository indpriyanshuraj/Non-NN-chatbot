"""Regression tests grounded in real chat sessions s-6097d6ac and s-a70e9f7f."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from assistant.config import Config
from assistant.nlp.slots import extract_comparison_pair, split_multi_questions
from assistant.pipeline.engine import PipelineEngine
from assistant.pipeline.files import clean_text_for_summary
from assistant.sources.registry import SourceRegistry
from assistant.storage.cache import CacheStore
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest, Attachment, Citation


class _MockRichWiki:
    def __init__(self) -> None:
        self.extract_chars: list[int] = []
        self.search_queries: list[str] = []

    async def summary(self, title: str) -> dict | None:
        t = title.casefold()
        if t == "java":
            return {
                "type": "standard",
                "title": "Java",
                "description": "Island in Indonesia",
                "extract": "Java is an island of Indonesia. Jakarta sits on its northwest coast.",
                "stale": False,
                "citation": Citation(source="wikipedia_summary", title="Java", url="https://en.wikipedia.org/wiki/Java"),
            }
        if "programming language" in t:
            return None
        if t == "history":
            return {
                "type": "standard",
                "title": "History",
                "description": "Study of past events",
                "extract": "History is the systematic study of the past. Historians examine primary sources.",
                "stale": False,
                "citation": Citation(source="wikipedia_summary", title="History", url="https://en.wikipedia.org/wiki/History"),
            }
        return None

    async def search(self, query: str, limit: int = 5) -> list[dict]:
        self.search_queries.append(query)
        if "java programming language" in query.casefold():
            return [
                {"title": "Java syntax", "snippet": "Syntax rules for Java.", "stale": False, "citation": Citation(source="wikipedia_search", title="Java syntax")},
                {"title": "Java (programming language)", "snippet": "High-level class-based programming language.", "stale": False, "citation": Citation(source="wikipedia_search", title="Java (programming language)")},
            ]
        return []

    async def extract(self, title: str, chars: int = 5000) -> dict | None:
        self.extract_chars.append(chars)
        if title == "Java":
            return {
                "title": "Java",
                "extract": (
                    "Java is an island of Indonesia, bordered by the Java Sea to the north and the Indian Ocean to the south. "
                    "With a population of over 150 million people, Java is the world's most populous island. "
                    "Indonesia's capital city, Jakarta, is located on Java's northwestern coast. "
                    "Many historic Indonesian events took place on Java, including major Hindu-Buddhist empires. "
                    "Java was also the center of the Indonesian struggle for independence during the 1930s and 1940s. "
                    "Volcanic mountains run along the center of the island and create fertile agricultural soil."
                ),
                "stale": False,
            }
        if title == "History":
            return {
                "title": "History",
                "extract": (
                    "History is the systematic study and documentation of the human past. "
                    "The period of events before the invention of writing systems is considered prehistory. "
                    "Historians use primary and secondary sources to examine causes and consequences of past events. "
                    "Major branches include political history, social history, economic history, and cultural history. "
                    "Debates in historiography explore how perspective shapes historical narratives."
                ),
                "stale": False,
            }
        return None


class TestChatFluencyAndAccuracy(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.cfg = Config.from_env(data_dir=Path(self._tmp.name))
        self.cache = CacheStore(self.cfg.cache_db_path, max_bytes=self.cfg.cache_max_bytes)
        self.sessions = SessionStore(self.cfg.session_db_path, max_turns=20)
        self.cache.open()
        self.sessions.open()

    def tearDown(self) -> None:
        self.sessions.close()
        self.cache.close()
        self._tmp.cleanup()

    def test_bare_topic_and_tell_me_more_followup(self) -> None:
        wiki = _MockRichWiki()
        engine = PipelineEngine(self.cfg, self.sessions, sources=SourceRegistry(wikipedia=wiki), cache=self.cache)

        r1 = asyncio.run(engine.run(AnswerRequest(session_id="fl1", text="History")))
        self.assertEqual(r1.route_class, "factoid")
        self.assertIn("History", r1.answer)
        self.assertIn("historiography", r1.answer)  # richer 5-sentence default!
        self.assertEqual(wiki.extract_chars[-1], 5000)

        r2 = asyncio.run(engine.run(AnswerRequest(session_id="fl1", text="Java")))
        self.assertEqual(r2.route_class, "factoid")
        self.assertIn("most populous island", r2.answer)

        # Follow-up "tell me more" expands last entity ("Java") with larger extract!
        r3 = asyncio.run(engine.run(AnswerRequest(session_id="fl1", text="tell me more")))
        self.assertEqual(r3.route_class, "factoid")
        self.assertEqual(wiki.extract_chars[-1], 8000)
        self.assertIn("Volcanic mountains", r3.answer)

    def test_comparison_difference_and_title_matching(self) -> None:
        q = "What is java, what is java programming language,tell difference."
        self.assertEqual(split_multi_questions(q), [q])
        self.assertEqual(extract_comparison_pair(q), ("java", "java programming language"))

        wiki = _MockRichWiki()
        engine = PipelineEngine(self.cfg, self.sessions, sources=SourceRegistry(wikipedia=wiki), cache=self.cache)
        resp = asyncio.run(engine.run(AnswerRequest(session_id="fl2", text=q)))
        self.assertEqual(resp.route_class, "comparison")
        self.assertIn("island of Indonesia", resp.answer)
        # Should pick "Java (programming language)" over "Java syntax" via title-match scoring!
        self.assertIn("Java (programming language)", resp.answer)

    def test_natural_smalltalk_and_summarize_both(self) -> None:
        engine = PipelineEngine(self.cfg, self.sessions, sources=SourceRegistry(), cache=self.cache)

        r_ack = asyncio.run(engine.run(AnswerRequest(session_id="fl3", text="You are not wrong")))
        self.assertEqual(r_ack.route_class, "social")
        self.assertNotIn("Hi again", r_ack.answer)

        r_hi = asyncio.run(engine.run(AnswerRequest(session_id="fl3", text="What you mean by hi")))
        self.assertEqual(r_hi.route_class, "social")
        self.assertIn("greeting", r_hi.answer.casefold())

        # Summarize both previous replies cleanly
        self.sessions.append_turn(self.sessions.load("fl3"), "assistant", "Python is a high-level programming language used widely for scripting and data science.", "factoid", "en")
        self.sessions.append_turn(self.sessions.load("fl3"), "assistant", "SQLite is an embedded relational database engine with zero server setup and FTS5 support.", "factoid", "en")
        r_both = asyncio.run(engine.run(AnswerRequest(session_id="fl3", text="Summarize both in 1000 words")))
        self.assertEqual(r_both.route_class, "memory")
        self.assertIn("Python", r_both.answer)
        self.assertIn("SQLite", r_both.answer)

    def test_html_js_stripping_large_summary_and_route_class_files(self) -> None:
        prose_paras = [
            f"<p>Section {i}: GitHub Issue Form Studio lets maintainers author, validate, and preview structured YAML templates directly inside the browser with offline support.</p>"
            for i in range(1, 22)
        ]
        html_doc = (
            "<html><head><style>:root { --accent-bg: #123456; }</style></head><body>"
            + "\n".join(prose_paras)
            + "\n// GITHUB ISSUE FORM STUDIO\n"
            + "description: 'A clear and concise description of what the bug is.',\n"
            + "const leaked = true;\n"
            + "<script>console.log('hidden');</script></body></html>"
        )
        cleaned = clean_text_for_summary(html_doc, "github-issue-form-studio.html")
        self.assertNotIn("// GITHUB ISSUE FORM STUDIO", cleaned)
        self.assertNotIn("description: 'A clear", cleaned)
        self.assertNotIn("const leaked", cleaned)

        engine = PipelineEngine(self.cfg, self.sessions, sources=SourceRegistry(), cache=self.cache)
        resp = asyncio.run(
            engine.run(
                AnswerRequest(
                    session_id="fl4",
                    text="@github-issue-form-studio.html summarize in 1000 words",
                    attachments=[Attachment(name="github-issue-form-studio.html", mime="text/html", size=len(html_doc), text=html_doc)],
                )
            )
        )
        self.assertEqual(resp.route_class, "files")
        # Delivers a genuinely large summary (not clipped to 8 tiny lines)!
        self.assertGreater(len(resp.answer.split()), 200)
        self.assertNotIn("// GITHUB ISSUE FORM STUDIO", resp.answer)

    def test_json_record_qa_helium_no_iridium_noise(self) -> None:
        elements = [
            {
                "name": "Hydrogen",
                "symbol": "H",
                "number": 1,
                "atomic_mass": 1.008,
                "category": "diatomic nonmetal",
                "summary": "Hydrogen is a chemical element with symbol H and atomic number 1.",
            },
            {
                "name": "Helium",
                "symbol": "He",
                "number": 2,
                "atomic_mass": 4.0026022,
                "category": "noble gas",
                "summary": "Helium is a chemical element with symbol He and atomic number 2.",
            },
            {
                "name": "Iridium",
                "symbol": "Ir",
                "number": 77,
                "atomic_mass": 192.217,
                "category": "transition metal",
                "summary": "Iridium is a chemical element with symbol Ir and atomic number 77.",
            },
        ]
        raw_json = json.dumps({"elements": elements}, indent=2)
        engine = PipelineEngine(self.cfg, self.sessions, sources=SourceRegistry(), cache=self.cache)
        resp = asyncio.run(
            engine.run(
                AnswerRequest(
                    session_id="fl5",
                    text="What is helium atomic number,tell based on @elements.json",
                    attachments=[Attachment(name="elements.json", mime="application/json", size=len(raw_json), text=raw_json)],
                )
            )
        )
        self.assertEqual(resp.route_class, "files")
        self.assertIn("Helium", resp.answer)
        self.assertIn("`2`", resp.answer)
        self.assertNotIn("Iridium", resp.answer)
        self.assertEqual(resp.citations[0].source, "session_file_json")


if __name__ == "__main__":
    unittest.main()
