"""Tests for stateful DraftArtifact (To/Cc/Bcc, revision/continuation), Speech-Act NLG, anti-repetition names, and adaptive mixed Markdown."""

from __future__ import annotations

import random
import tempfile
import unittest
from pathlib import Path

from assistant.config import Config
from assistant.nonfact.creative import generate_story
from assistant.nonfact.drafts import (
    detect_speech_act,
    extract_email_headers,
    parse_recipient_list,
)
from assistant.nonfact.story_library import CHARACTER_NAME_POOL, pick_fresh_name
from assistant.pipeline.engine import PipelineEngine
from assistant.pipeline.format import polish_markdown
from assistant.sources.registry import SourceRegistry
from assistant.storage.cache import CacheStore
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest, Citation


class _RainWikiStub:
    """Deliberately returns encyclopedic rain text to prove emails do NOT paste it."""

    async def summary(self, title: str):
        return {
            "title": "Rain",
            "extract": "Rain is liquid water precipitation falling from atmospheric clouds as droplets under gravity.",
            "description": "",
            "type": "standard",
            "url": "https://en.wikipedia.org/wiki/Rain",
            "stale": False,
            "from_cache": True,
            "citation": Citation(source="wikipedia_summary", title="Rain", url="https://en.wikipedia.org/wiki/Rain", snippet="Rain is liquid water precipitation..."),
        }

    async def search(self, query: str, *, limit: int = 5):
        return [await self.summary("Rain")]

    async def extract(self, title: str, *, chars: int = 2000):
        return await self.summary("Rain")


class TestDraftsAndNLG(unittest.IsolatedAsyncioTestCase):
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
            sources=SourceRegistry(wikipedia=_RainWikiStub()),  # type: ignore[arg-type]
            cache=self.cache,
        )

    async def asyncTearDown(self) -> None:
        self.cache.close()
        self.sessions.close()
        self._tmp.cleanup()

    def test_headers_and_speech_acts(self) -> None:
        hdrs = extract_email_headers(
            "Write an email to alice@co.com, bob@co.com cc hr@co.com bcc audit@co.com subject: Rain Delay about heavy rain delay"
        )
        self.assertEqual(hdrs["to"], ["alice@co.com", "bob@co.com"])
        self.assertEqual(hdrs["cc"], ["hr@co.com"])
        self.assertEqual(hdrs["bcc"], ["audit@co.com"])
        self.assertEqual(hdrs["subject"], "Rain Delay")
        self.assertEqual(parse_recipient_list("Priya, Arjun and r@co.com"), ["Priya", "Arjun", "r@co.com"])
        self.assertEqual(detect_speech_act("email about leave due to rain", "email", "rain"), "leave")
        self.assertEqual(detect_speech_act("sms about schedule delay", "message_sms", "rain"), "delay_update")

    def test_name_pool_diversity_across_stories(self) -> None:
        self.assertGreaterEqual(len(CHARACTER_NAME_POOL), 36)
        rng = random.Random(42)
        seen: list[str] = []
        for i in range(15):
            n = pick_fresh_name(rng, avoid=seen)
            self.assertNotIn(n, seen)
            seen.append(n)

        avoid: set[str] = set()
        leads: list[str] = []
        for i in range(8):
            st = generate_story("write a story about a brass compass", seed=i, avoid_keys=avoid, use_lm=False)
            avoid.update(st["used_keys"])  # type: ignore[arg-type]
            leads.extend(st["characters"])  # type: ignore[arg-type]
        # Zero repeated lead character names across 8 consecutive stories!
        self.assertEqual(len(leads), len(set(leads)))

    def test_adaptive_mixed_markdown_formatting(self) -> None:
        raw = (
            "Solar power covers several practical features including clean electricity, low operating costs, "
            "modular rooftop panels, and silent operation.\n\n"
            "However the system in Gujarat produces 450 MW and connects with Grid API.\n\n"
            "```python\nx = 'Gujarat API 450 MW'\n```"
        )
        out = polish_markdown(raw, keywords=("Solar power", "Gujarat"))
        # Converts explicit 4-item enumeration into bullet list with lead-in.
        self.assertIn("\n- clean electricity", out)
        # Bolds salient number/proper noun/keyword & italicizes qualifier.
        self.assertIn("**Solar power**", out)
        self.assertIn("*However*", out)
        self.assertIn("**Gujarat**", out)
        # Code block remains completely untouched.
        self.assertIn("x = 'Gujarat API 450 MW'", out)

    async def test_email_no_wiki_dump_plus_cc_bcc_continue_and_regenerate(self) -> None:
        sid = "draft-email"
        r1 = await self.engine.run(
            AnswerRequest(
                session_id=sid,
                text="Write an email to priya@co.com cc lead@co.com bcc hr@co.com about leave due to heavy rain",
            )
        )
        self.assertIn("**To:** priya@co.com", r1.answer)
        self.assertIn("**Cc:** lead@co.com", r1.answer)
        self.assertIn("**Bcc:** hr@co.com", r1.answer)
        self.assertIn("leave", r1.answer.casefold())
        # MUST NOT paste encyclopedic rain definition inside an email!
        self.assertNotIn("liquid water precipitation", r1.answer.casefold())

        # Follow-up revision mutates persisted DraftArtifact instead of chatting normally.
        r2 = await self.engine.run(AnswerRequest(session_id=sid, text="add manager@co.com in cc"))
        self.assertIn("manager@co.com", r2.answer)
        self.assertIn("lead@co.com", r2.answer)
        self.assertIn("draft v2", r2.answer)

        r3 = await self.engine.run(AnswerRequest(session_id=sid, text="change subject to Monsoon Leave Request"))
        self.assertIn("Monsoon Leave Request", r3.answer)

        r4 = await self.engine.run(AnswerRequest(session_id=sid, text="add a paragraph saying I will check urgent messages online"))
        self.assertIn("urgent messages online", r4.answer.casefold())

        r5 = await self.engine.run(AnswerRequest(session_id=sid, text="continue the email"))
        self.assertIn("draft v5", r5.answer)

        r6 = await self.engine.run(AnswerRequest(session_id=sid, text="write a new one"))
        self.assertIn("fresh draft", r6.answer.casefold())

    async def test_essay_still_uses_wikipedia_grounding(self) -> None:
        r = await self.engine.run(AnswerRequest(session_id="draft-essay", text="Write an essay about rain"))
        self.assertIn("precipitation", r.answer.casefold())


if __name__ == "__main__":
    unittest.main()
