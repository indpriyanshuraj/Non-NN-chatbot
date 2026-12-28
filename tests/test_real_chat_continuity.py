"""Regression tests reproducing real live chat failures from data/runtime/sessions.sqlite3."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from assistant.config import Config
from assistant.nonfact.creative import generate_poem, generate_story
from assistant.nonfact.story_library import format_topic_phrase
from assistant.pipeline.engine import PipelineEngine
from assistant.sources.registry import SourceRegistry
from assistant.storage.cache import CacheStore
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest, Citation


class _ChatStubWiki:
    _PAGES = {
        "Maya Angelou": (
            "https://en.wikipedia.org/wiki/Maya_Angelou",
            "Maya Angelou was an American memoirist, essayist, poet, and civil rights activist. "
            "She published seven autobiographies, three books of essays, and several books of poetry. "
            "She received dozens of awards and more than 50 honorary degrees.",
        ),
        "Java": (
            "https://en.wikipedia.org/wiki/Java",
            "Java is a high-level class-based object-oriented programming language developed at Sun Microsystems in 1995.",
        ),
        "Another One": (
            "https://en.wikipedia.org/wiki/Another_One",
            "Another One may refer to: Another One (Mac DeMarco album), 2015.",
        ),
        "Her": (
            "https://en.wikipedia.org/wiki/Her",
            "Her is the objective and possessive form of the English-language feminine pronoun she.",
        ),
    }

    async def summary(self, title: str):
        for k, (url, body) in self._PAGES.items():
            if k.casefold() == title.strip().casefold():
                return {
                    "title": k,
                    "extract": body,
                    "description": "",
                    "type": "standard",
                    "url": url,
                    "stale": False,
                    "from_cache": True,
                    "citation": Citation(source="wikipedia_summary", title=k, url=url, snippet=body[:180]),
                }
        return None

    async def search(self, query: str, *, limit: int = 5):
        ql = query.casefold()
        out = []
        for k, (url, body) in self._PAGES.items():
            if k.casefold() in ql or ql in k.casefold() or any(t in body.casefold() for t in ql.split() if len(t) >= 4):
                out.append(
                    {
                        "title": k,
                        "snippet": body[:180],
                        "url": url,
                        "stale": False,
                        "from_cache": True,
                        "citation": Citation(source="wikipedia_search", title=k, url=url, snippet=body[:180]),
                    }
                )
        return out[:limit]

    async def extract(self, title: str, *, chars: int = 2000):
        return await self.summary(title)


class TestRealChatContinuityFixes(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        cfg = Config.from_env(data_dir=tmp)
        self.sessions = SessionStore(cfg.session_db_path)
        self.sessions.open()
        self.cache = CacheStore(cfg.cache_db_path, max_bytes=cfg.cache_max_bytes)
        self.cache.open()
        self.engine = PipelineEngine(
            cfg,
            self.sessions,
            sources=SourceRegistry(wikipedia=_ChatStubWiki()),  # type: ignore[arg-type]
            cache=self.cache,
        )

    async def asyncTearDown(self) -> None:
        self.cache.close()
        self.sessions.close()
        self._tmp.cleanup()

    def test_proper_noun_article_and_biographical_story_and_poem_note(self) -> None:
        self.assertEqual(format_topic_phrase("Maya Angelou"), "Maya Angelou")
        self.assertEqual(format_topic_phrase("lighthouse"), "a lighthouse")

        st = generate_story(
            "Write a story on Maya Angelou",
            topic_override="Maya Angelou",
            facts=[
                "Maya Angelou was an American memoirist, essayist, poet, and civil rights activist.",
                "She published seven autobiographies and received more than 50 honorary degrees.",
            ],
            use_lm=False,
        )
        txt = "\n\n".join(st["steps"])  # type: ignore[arg-type]
        self.assertEqual(st["archetype"], "biographical_narrative")
        self.assertNotIn("a maya angelou", txt.casefold())
        self.assertNotIn("wax-sealed tin", txt.casefold())
        self.assertIn("Maya Angelou", txt)

        pm = generate_poem(
            "write a poem about monsoon rain",
            facts=["A monsoon () is traditionally a seasonal reversing wind accompanied by corresponding changes in precipitation across tropical regions."],
            use_lm=False,
        )
        self.assertNotIn("()", str(pm["grounded_note"]))
        self.assertTrue(str(pm["grounded_note"]).endswith("…") or len(str(pm["grounded_note"])) <= 155)

    async def test_maya_angelou_pronoun_followup_and_counterfactual(self) -> None:
        sid = "real-maya"
        r1 = await self.engine.run(AnswerRequest(session_id=sid, text="Write a story on Maya Angelou"))
        self.assertIn("Maya Angelou", r1.answer)
        self.assertNotIn("a maya angelou", r1.answer.casefold())

        # "Tell more about her" MUST resolve to Maya Angelou — NOT Wiktionary "Her"!
        r2 = await self.engine.run(AnswerRequest(session_id=sid, text="Tell more about her"))
        self.assertNotIn("objective and possessive form", r2.answer.casefold())
        self.assertIn("Maya Angelou", r2.answer)

        # "What if she would alive" MUST resolve "she" -> "Maya Angelou"!
        r3 = await self.engine.run(AnswerRequest(session_id=sid, text="What if she would alive"))
        self.assertNotIn("about **she alive**", r3.answer.casefold())
        self.assertIn("Maya Angelou", r3.answer)

    async def test_another_one_email_reminder_missing_file_and_java_route(self) -> None:
        sid = "real-email"
        r_em = await self.engine.run(
            AnswerRequest(
                session_id=sid,
                text="Write an email to myname.@outlook.in for reminding for pending verification for KYC",
            )
        )
        self.assertIn("Dear Myname,", r_em.answer)
        self.assertNotIn("Dear Myname ,", r_em.answer)
        self.assertIn("Reminder:", r_em.answer)
        self.assertNotIn("Update on Reminding for", r_em.answer)

        # "Another one" MUST replay email/creative instead of Wikipedia's Mac DeMarco album!
        r_an = await self.engine.run(AnswerRequest(session_id=sid, text="Another one"))
        self.assertNotIn("Mac DeMarco", r_an.answer)
        self.assertIn("KYC", r_an.answer)

        # Missing @elements.json MUST NOT fall through to Wikipedia JSONP!
        r_mf = await self.engine.run(AnswerRequest(session_id=sid, text="Find mass number of hydrogen @elements.json"))
        self.assertEqual(r_mf.route_class, "files")
        self.assertIn("@elements.json", r_mf.answer)
        self.assertNotIn("JSONP", r_mf.answer)

        # "i want to know about java" routes to factoid, not Minecraft reasoning.
        r_jv = await self.engine.run(AnswerRequest(session_id="real-java", text="i want to know about java"))
        self.assertEqual(r_jv.route_class, "factoid")
        self.assertIn("Sun Microsystems", r_jv.answer)


if __name__ == "__main__":
    unittest.main()
