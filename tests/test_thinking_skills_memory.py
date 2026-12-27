"""Tests for thinking statements, the skills catalogue and the memory endpoints."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from aiohttp.test_utils import AioHTTPTestCase

from assistant.config import Config
from assistant.pipeline.engine import PipelineEngine
from assistant.pipeline.thinking import build_thinking
from assistant.server import AssistantApp
from assistant.skills import SKILLS
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest, TraceEvent

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestThinkingStatements(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Config(data_dir=Path(self.tmp.name), web_dir=Path(self.tmp.name))
        self.sessions = SessionStore(self.cfg.session_db_path)
        self.sessions.open()
        self.engine = PipelineEngine(self.cfg, self.sessions)

    async def asyncTearDown(self) -> None:
        self.sessions.close()
        self.tmp.cleanup()

    async def test_answer_carries_thinking_statements(self) -> None:
        resp = await self.engine.run(AnswerRequest(session_id="t1", text="What time is it?"))
        self.assertTrue(resp.thinking, "thinking statements were not produced")
        joined = " ".join(resp.thinking).lower()
        self.assertIn("routed", joined)
        self.assertIn("wrote the reply", joined)
        self.assertIn("thinking", resp.to_dict())

    async def test_thinking_matches_trace_and_is_ordered(self) -> None:
        resp = await self.engine.run(AnswerRequest(session_id="t2", text="Hello"))
        self.assertEqual(len(resp.thinking), len(resp.trace))
        stages = [e.stage for e in resp.trace]
        self.assertEqual(stages[0], "normalise")
        self.assertIn("Normalised", resp.thinking[0])

    def test_build_thinking_handles_verify_and_execute(self) -> None:
        trace = [
            TraceEvent(stage="execute", decision="wikipedia", score=0.8,
                       evidence={"results": [{"source": "wikipedia", "confidence": 0.8}]}),
            TraceEvent(stage="verify", decision="pass", score=0.9,
                       evidence={"reasons": ["claim_support_verified"]}),
        ]
        lines = build_thinking(trace)
        self.assertEqual(len(lines), 2)
        self.assertIn("wikipedia", lines[0])
        self.assertIn("passed", lines[1].lower())


class TestSkillsAndMemoryEndpoints(AioHTTPTestCase):
    async def get_application(self):
        self._tmp = tempfile.TemporaryDirectory()
        cfg = Config(
            host="127.0.0.1",
            port=8080,
            data_dir=Path(self._tmp.name),
            web_dir=REPO_ROOT / "web",
        )
        self._assistant_app = AssistantApp(cfg)
        return self._assistant_app.web_app

    async def tearDownAsync(self) -> None:
        await super().tearDownAsync()
        self._tmp.cleanup()

    async def test_skills_endpoint_lists_capabilities(self) -> None:
        resp = await self.client.get("/api/skills")
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        names = [s["name"] for s in data["skills"]]
        self.assertEqual(len(data["skills"]), len(SKILLS))
        for expected in ("factoid", "memory", "computation", "creative"):
            self.assertIn(expected, names)

    async def test_memory_set_get_delete(self) -> None:
        sid = "memtest1"
        post = await self.client.post(
            f"/api/session/{sid}/memory", json={"key": "city", "value": "Junagadh"}
        )
        self.assertEqual(post.status, 200)
        self.assertEqual((await post.json())["profile"]["city"], "Junagadh")

        get = await self.client.get(f"/api/session/{sid}/memory")
        self.assertEqual((await get.json())["profile"]["city"], "Junagadh")

        delete = await self.client.delete(f"/api/session/{sid}/memory/city")
        self.assertEqual(delete.status, 200)
        self.assertNotIn("city", (await delete.json())["profile"])

    async def test_memory_rejects_bad_input(self) -> None:
        bad = await self.client.post("/api/session/s1/memory", json={"key": "", "value": ""})
        self.assertEqual(bad.status, 400)
        bad_session = await self.client.get("/api/session/../memory")
        self.assertIn(bad_session.status, (400, 404))


if __name__ == "__main__":
    unittest.main()


class TestSessionsListAndRename(AioHTTPTestCase):
    async def get_application(self):
        self._tmp = tempfile.TemporaryDirectory()
        cfg = Config(
            host="127.0.0.1",
            port=8080,
            data_dir=Path(self._tmp.name),
            web_dir=REPO_ROOT / "web",
        )
        self._assistant_app = AssistantApp(cfg)
        return self._assistant_app.web_app

    async def tearDownAsync(self) -> None:
        await super().tearDownAsync()
        self._tmp.cleanup()

    async def test_sessions_list_title_and_rename(self) -> None:
        sid = "chattest1"
        resp = await self.client.post(
            "/answer", json={"session_id": sid, "text": "What time is it?"}
        )
        self.assertEqual(resp.status, 200)

        listing = await self.client.get("/api/sessions")
        self.assertEqual(listing.status, 200)
        sessions = (await listing.json())["sessions"]
        found = next((s for s in sessions if s["session_id"] == sid), None)
        self.assertIsNotNone(found)
        self.assertEqual(found["title"], "What time is it?")

        rename = await self.client.patch(
            f"/api/sessions/{sid}", json={"title": "Clock questions"}
        )
        self.assertEqual(rename.status, 200)
        self.assertEqual((await rename.json())["title"], "Clock questions")

        state = await self.client.get(f"/api/session/{sid}")
        self.assertEqual((await state.json())["title"], "Clock questions")

    async def test_rename_rejects_empty_title(self) -> None:
        resp = await self.client.patch("/api/sessions/abc", json={"title": "  "})
        self.assertEqual(resp.status, 400)
