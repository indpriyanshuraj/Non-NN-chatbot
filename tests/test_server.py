"""Integration tests for the aiohttp daemon endpoints, streaming, and security checks."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from aiohttp.test_utils import AioHTTPTestCase

from assistant.config import Config
from assistant.server import AssistantApp, THEME_SCRIPT_CSP_HASH
from assistant.types import PIPELINE_STAGES

REPO_ROOT = Path(__file__).resolve().parent.parent


def _parse_sse(raw: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in raw.strip().split("\n\n"):
        if not block.strip():
            continue
        name = "message"
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if data_lines:
            events.append((name, json.loads("\n".join(data_lines))))
    return events


class TestConfigValidation(unittest.TestCase):
    def test_rejects_privileged_ports(self) -> None:
        with self.assertRaises(ValueError):
            Config(port=80)
        with self.assertRaises(ValueError):
            Config(port=1023)


class TestDaemonServer(AioHTTPTestCase):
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

    async def test_health_and_frontend_csp_hash(self) -> None:
        resp = await self.client.get("/health")
        self.assertEqual(resp.status, 200)
        data = await resp.json()
        self.assertEqual(data["status"], "ok")
        self.assertFalse(data["tiers_loaded"]["fts5_index"])
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")

        idx = await self.client.get("/")
        self.assertEqual(idx.status, 200)
        html = await idx.text()
        self.assertIn(THEME_SCRIPT_CSP_HASH, idx.headers.get("Content-Security-Policy", ""))
        self.assertIn("Non-NN Assistant", html)

        # Static path traversal check
        bad = await self.client.get("/static/../build-plan.md")
        self.assertIn(bad.status, (403, 404))

    async def test_answer_and_session_lifecycle(self) -> None:
        r1 = await self.client.post(
            "/answer",
            json={"session_id": "test-s1", "text": "My name is Alex"},
        )
        self.assertEqual(r1.status, 200)
        d1 = await r1.json()
        self.assertEqual(len(d1["trace"]), len(PIPELINE_STAGES))

        sess = await self.client.get("/api/session/test-s1")
        self.assertEqual(sess.status, 200)
        sdata = await sess.json()
        self.assertEqual(sdata["profile"].get("name"), "Alex")

        cleared = await self.client.delete("/api/session/test-s1")
        self.assertEqual(cleared.status, 200)
        sess2 = await self.client.get("/api/session/test-s1")
        self.assertEqual((await sess2.json())["profile"], {})

    async def test_fetch_post_stream_and_eventsource_get_stream(self) -> None:
        # Path 1: POST /stream
        sresp = await self.client.post(
            "/stream",
            json={"session_id": "stream-1", "text": "What is today's date?"},
        )
        self.assertEqual(sresp.status, 200)
        self.assertIn("text/event-stream", sresp.headers.get("Content-Type", ""))
        events = _parse_sse(await sresp.text())
        trace_stages = [data["stage"] for name, data in events if name == "trace"]
        self.assertEqual(tuple(trace_stages), PIPELINE_STAGES)
        self.assertTrue(any(name == "token" for name, _ in events))
        self.assertEqual(events[-1][0], "done")

        # Path 2: POST /tasks + GET /events/{task_id} (EventSource compatible)
        tresp = await self.client.post(
            "/tasks",
            json={"session_id": "stream-2", "text": "Hello!"},
        )
        self.assertEqual(tresp.status, 202)
        tdata = await tresp.json()
        eresp = await self.client.get(tdata["events_url"])
        self.assertEqual(eresp.status, 200)
        eevents = _parse_sse(await eresp.text())
        self.assertEqual(
            tuple(data["stage"] for name, data in eevents if name == "trace"),
            PIPELINE_STAGES,
        )
        self.assertEqual(eevents[-1][0], "done")

        missing = await self.client.get("/events/does-not-exist")
        self.assertEqual(missing.status, 404)

    async def test_validation_errors(self) -> None:
        bad_json = await self.client.post(
            "/answer",
            data="{broken",
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(bad_json.status, 400)

        bad_sid = await self.client.post(
            "/answer",
            json={"session_id": "../evil", "text": "hi"},
        )
        self.assertEqual(bad_sid.status, 400)

        too_big = await self.client.post(
            "/answer",
            json={"session_id": "ok", "text": "x" * 25_000},
        )
        self.assertEqual(too_big.status, 413)


if __name__ == "__main__":
    unittest.main()
