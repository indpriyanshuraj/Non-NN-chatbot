"""Tests for chat forking, truncation, export and session search."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from aiohttp.test_utils import AioHTTPTestCase

from assistant.config import Config
from assistant.server import AssistantApp
from assistant.storage.session import SessionStore
from assistant.types import SessionState

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestTurnIdsAndFork(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = SessionStore(Path(self.tmp.name) / "s.sqlite3")
        self.store.open()
        self.state = SessionState(session_id="abc")
        self.store.append_turn(self.state, "user", "hello there", "greeting", "en")
        self.store.append_turn(self.state, "assistant", "hi", "greeting", "en")
        self.store.append_turn(self.state, "user", "what time is it", "local_time", "en")
        self.store.append_turn(self.state, "assistant", "now", "local_time", "en")

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def test_turns_have_ids_and_parent_chain(self) -> None:
        turns = self.store.load("abc").turns
        self.assertEqual(len(turns), 4)
        self.assertTrue(all(t.turn_id for t in turns))
        self.assertEqual(turns[0].parent_id, "")
        self.assertEqual(turns[1].parent_id, turns[0].turn_id)
        self.assertEqual(turns[2].parent_id, turns[1].turn_id)

    def test_fork_copies_prefix_only(self) -> None:
        turns = self.store.load("abc").turns
        fork = self.store.fork_session("abc", turns[1].turn_id)
        self.assertNotEqual(fork["session_id"], "abc")
        self.assertEqual(fork["turn_count"], 1)
        copied = self.store.load(fork["session_id"]).turns
        self.assertEqual(len(copied), 2)
        self.assertEqual(copied[0].text, "hello there")
        self.assertEqual(copied[1].text, "hi")

    def test_fork_without_turn_id_copies_everything(self) -> None:
        fork = self.store.fork_session("abc")
        self.assertEqual(len(self.store.load(fork["session_id"]).turns), 4)

    def test_truncate_after_turn(self) -> None:
        turns = self.store.load("abc").turns
        removed = self.store.truncate_after("abc", turns[1].turn_id)
        self.assertEqual(removed, 3)  # the turn itself and everything after it
        remaining = self.store.load("abc").turns
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0].text, "hello there")

    def test_search_sessions(self) -> None:
        found = self.store.list_sessions(query="time")
        self.assertTrue(any(s["session_id"] == "abc" for s in found))
        self.assertEqual(self.store.list_sessions(query="zzz-nothing"), [])


class TestForkEndpoints(AioHTTPTestCase):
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

    async def test_fork_truncate_and_export(self) -> None:
        sid = "fork1"
        await self.client.post("/answer", json={"session_id": sid, "text": "What time is it?"})
        state = await (await self.client.get(f"/api/session/{sid}")).json()
        turns = state["turns"]
        self.assertGreaterEqual(len(turns), 2)
        first_id = turns[0]["turn_id"]

        fork = await self.client.post(f"/api/session/{sid}/fork", json={"turn_id": first_id})
        self.assertEqual(fork.status, 200)
        fork_data = await fork.json()
        self.assertEqual(fork_data["turn_count"], 1)
        self.assertTrue(fork_data["title"].endswith("(fork)"))

        export = await self.client.get(f"/api/session/{sid}/export?format=md")
        self.assertEqual(export.status, 200)
        self.assertIn("**You:**", await export.text())

        trunc = await self.client.post(f"/api/session/{sid}/truncate", json={"turn_id": first_id})
        self.assertEqual(trunc.status, 200)
        self.assertEqual((await trunc.json())["turns"], [])

    async def test_fork_rejects_unknown_turn(self) -> None:
        resp = await self.client.post("/api/session/x1/fork", json={"turn_id": "nope"})
        self.assertEqual(resp.status, 400)

    async def test_sessions_search_query(self) -> None:
        sid = "search1"
        await self.client.post("/answer", json={"session_id": sid, "text": "What time is it?"})
        listing = await self.client.get("/api/sessions?q=time")
        sessions = (await listing.json())["sessions"]
        self.assertTrue(any(s["session_id"] == sid for s in sessions))


if __name__ == "__main__":
    unittest.main()
