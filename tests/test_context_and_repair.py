"""Tests for context awareness, user corrections, meaning-shift replay, sticky style & topic stack."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from assistant.config import Config
from assistant.pipeline.engine import PipelineEngine
from assistant.pipeline.rag import split_wikipedia_sections
from assistant.pipeline.repair import apply_sticky_style, detect_repair
from assistant.sources.registry import SourceRegistry
from assistant.storage.cache import CacheStore
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest, Citation, DiscourseState, TopicFrame

REPO_ROOT = Path(__file__).resolve().parent.parent


class _MiniWiki:
    def __init__(self, data: dict[str, dict[str, str]]) -> None:
        self._data = data

    async def summary(self, title: str):
        clean = title.strip().casefold()
        for k, v in self._data.items():
            if k.casefold() == clean:
                extract = str(v["extract"])
                lead = extract.split("\n\n==", 1)[0].strip()
                url = str(v["url"])
                return {
                    "title": k,
                    "extract": lead,
                    "description": "",
                    "type": "standard",
                    "url": url,
                    "stale": False,
                    "from_cache": True,
                    "citation": Citation(source="wikipedia_summary", title=k, url=url, snippet=lead[:200]),
                }
        return None

    async def search(self, query: str, *, limit: int = 5):
        ql = query.casefold()
        out = []
        for k, v in self._data.items():
            if k.casefold() in ql or any(t in f"{k} {v['extract']}".casefold() for t in ql.split() if len(t) >= 3):
                out.append(
                    {
                        "title": k,
                        "snippet": v["extract"][:200],
                        "url": v["url"],
                        "stale": False,
                        "from_cache": True,
                        "citation": Citation(source="wikipedia_search", title=k, url=v["url"], snippet=v["extract"][:200]),
                    }
                )
        return out[:limit]

    async def extract(self, title: str, *, chars: int = 2000):
        return await self.summary(title)


class TestContextAndRepair(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        cfg = Config.from_env(data_dir=tmp)
        self.sessions = SessionStore(cfg.session_db_path)
        self.sessions.open()
        self.cache = CacheStore(cfg.cache_db_path, max_bytes=cfg.cache_max_bytes)
        self.cache.open()
        fixture = json.loads((REPO_ROOT / "eval" / "retrieval_fixture.json").read_text(encoding="utf-8"))
        for title, item in fixture.items():
            body = str(item["extract"])
            self.cache.index_article(title, body)
            self.cache.index_article_sections(title, split_wikipedia_sections(body), url=str(item["url"]))
        self.engine = PipelineEngine(
            cfg,
            self.sessions,
            sources=SourceRegistry(wikipedia=_MiniWiki(fixture)),  # type: ignore[arg-type]
            cache=self.cache,
        )

    async def asyncTearDown(self) -> None:
        self.cache.close()
        self.sessions.close()
        self._tmp.cleanup()

    def test_detect_repair_variants(self) -> None:
        d = DiscourseState(
            active_topic=TopicFrame(topic="Java"),
            last_user_query="Who created Java?",
        )
        r_ms = detect_repair("No, I meant Python, not Java", d)
        assert r_ms is not None
        self.assertEqual(r_ms.kind, "meaning_shift")
        self.assertEqual(r_ms.replacement, "Python")
        self.assertEqual(r_ms.old_term, "Java")

        r_fc = detect_repair("You're wrong, the capital of Australia is Canberra, not Sydney", d)
        assert r_fc is not None
        self.assertEqual(r_fc.kind, "fact_correction")
        self.assertEqual(r_fc.corr_key, "capital of Australia")
        self.assertEqual(r_fc.corr_value, "Canberra")

        r_st = detect_repair("From now on be concise", d)
        assert r_st is not None
        self.assertEqual(r_st.kind, "action_override")
        self.assertEqual(r_st.style, "concise")
        self.assertTrue(r_st.sticky)

        r_nw = detect_repair("Don't search Wikipedia, use my notes", d)
        assert r_nw is not None
        self.assertEqual(r_nw.kind, "action_override")
        self.assertTrue(r_nw.no_web)

        # Memory attribute supersede must stay deferred to source_detect.py.
        self.assertIsNone(detect_repair("Actually my city is Surat", d))

    def test_apply_sticky_style_preserves_code_fence(self) -> None:
        src = "First sentence utilizes tools. Second sentence demonstrates speed. Third sentence finishes it.\n\n```python\nx = 'utilizes'\n```"
        simp = apply_sticky_style(src, "simple")
        self.assertIn("uses tools", simp)
        self.assertIn("x = 'utilizes'", simp)

    async def test_meaning_shift_replays_previous_question(self) -> None:
        sid = "ctx-shift"
        r1 = await self.engine.run(AnswerRequest(session_id=sid, text="Who created Java?"))
        self.assertIn("Sun Microsystems", r1.answer)

        r2 = await self.engine.run(AnswerRequest(session_id=sid, text="No, I meant Python, not Java"))
        self.assertIn("Guido van Rossum", r2.answer)
        self.assertIn("Python", r2.answer)
        self.assertIn("instead of", r2.answer)

    async def test_fact_correction_saved_recalled_and_listed(self) -> None:
        sid = "ctx-corr"
        r_fix = await self.engine.run(
            AnswerRequest(session_id=sid, text="You're wrong, the capital of Australia is Canberra, not Sydney")
        )
        self.assertIn("Canberra", r_fix.answer)

        r_reask = await self.engine.run(
            AnswerRequest(session_id=sid, text="What is the capital of Australia?")
        )
        self.assertIn("Canberra", r_reask.answer)
        self.assertIn("corrected", r_reask.answer.casefold())

        r_stat = await self.engine.run(AnswerRequest(session_id=sid, text="What did I correct?"))
        self.assertIn("capital of Australia", r_stat.answer)
        self.assertIn("Canberra", r_stat.answer)

    async def test_wrong_feedback_sticky_style_and_topic_switch_back(self) -> None:
        sid = "ctx-flow"
        await self.engine.run(AnswerRequest(session_id=sid, text="Solar power"))
        bad = await self.engine.run(AnswerRequest(session_id=sid, text="That's wrong"))
        self.assertEqual(bad.route_class, "pragmatic")
        self.assertIn("Solar power", bad.answer)
        self.assertIn("I meant", bad.answer)

        # Sticky style persists across turns and resets cleanly.
        st = await self.engine.run(AnswerRequest(session_id=sid, text="From now on be concise"))
        self.assertIn("concise", st.answer.casefold())
        ctx = await self.engine.run(AnswerRequest(session_id=sid, text="What context do you have?"))
        self.assertIn("concise", ctx.answer)

        # Switch to second topic, then go back to Solar power via topic_stack.
        await self.engine.run(AnswerRequest(session_id=sid, text="Tell me about Git"))
        back = await self.engine.run(AnswerRequest(session_id=sid, text="Go back to Solar power"))
        self.assertIn("Solar power", back.answer)
        disc = self.sessions.get_discourse(sid)
        assert disc.active_topic is not None
        self.assertEqual(disc.active_topic.topic, "Solar power")

        # One-turn "instead, show the steps" & clear style.
        steps = await self.engine.run(AnswerRequest(session_id=sid, text="Instead, show the steps"))
        self.assertIn("1.", steps.answer)
        clr = await self.engine.run(AnswerRequest(session_id=sid, text="Reset style"))
        self.assertIn("cleared", clr.answer.casefold())
        self.assertEqual(self.sessions.get_discourse(sid).active_style, "")

        # "Don't search Wikipedia, use my notes"
        nw = await self.engine.run(AnswerRequest(session_id=sid, text="Don't search Wikipedia, use my notes"))
        self.assertIn("won't search Wikipedia", nw.answer)


if __name__ == "__main__":
    unittest.main()
