"""Tests for the operational layer: logging, error middleware, metrics, prune, backup."""

from __future__ import annotations

import json
import logging
import tempfile
import unittest
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import AioHTTPTestCase

from assistant.cli import backup_databases, main
from assistant.config import Config
from assistant.logging_setup import configure_logging
from assistant.server import AssistantApp
from assistant.storage.cache import CacheStore
from assistant.storage.session import SessionStore
from assistant.types import SessionState

REPO_ROOT = Path(__file__).resolve().parent.parent


async def _boom(_request: web.Request) -> web.Response:
    raise RuntimeError("intentional failure for the error middleware test")


class TestLoggingSetup(unittest.TestCase):
    def test_configure_logging_writes_a_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_file = Path(tmp) / "assistant.log"
            configure_logging(level="INFO", log_file=log_file)
            logging.getLogger("assistant.test").info("hello from the test")
            for handler in logging.getLogger().handlers:
                handler.flush()
            text = log_file.read_text(encoding="utf-8")
            self.assertIn("hello from the test", text)
            configure_logging(level="WARNING")


class TestCacheAndSessionsOps(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.cache = CacheStore(Path(self.tmp.name) / "cache.sqlite3")
        self.cache.open()

    def tearDown(self) -> None:
        self.cache.close()
        self.tmp.cleanup()

    def test_hit_and_miss_counters(self) -> None:
        self.cache.put("k1", "wikipedia_summary", {"a": 1}, ttl=3600, stale_ttl=600)
        self.assertIsNotNone(self.cache.get("k1"))
        self.assertIsNone(self.cache.get("missing"))
        self.assertEqual(self.cache.hits, 1)
        self.assertEqual(self.cache.misses, 1)
        self.assertEqual(self.cache.hit_rate(), 0.5)

    def test_renew_popular_entries_extends_freshness(self) -> None:
        self.cache.put("k2", "wikipedia_summary", {"a": 2}, ttl=60, stale_ttl=600)
        # Force the entry to be inside the refresh window.
        conn = self.cache._require_conn()
        conn.execute("UPDATE cache SET fetched_at = fetched_at - 30 WHERE key = 'k2'")
        conn.commit()
        renewed = self.cache.renew_popular_entries(within_seconds=600, limit=5)
        self.assertGreaterEqual(renewed, 1)
        entry = self.cache.get("k2")
        self.assertIsNotNone(entry)
        self.assertFalse(entry.stale)

    def test_session_prune_keeps_newest(self) -> None:
        store = SessionStore(Path(self.tmp.name) / "sessions.sqlite3")
        store.open()
        try:
            for i in range(5):
                state = SessionState(session_id=f"s{i}")
                store.append_turn(state, "user", f"message {i}", "greeting", "en")
            pruned = store.prune(max_sessions=2)
            self.assertEqual(pruned, 3)
            remaining = store.list_sessions()
            self.assertEqual(len(remaining), 2)
        finally:
            store.close()

    def test_cli_backup_copies_databases(self) -> None:
        cfg = Config(data_dir=Path(self.tmp.name))
        self.cache.put("k3", "wikidata", {"b": 3}, ttl=3600, stale_ttl=600)
        target = Path(self.tmp.name) / "backup"
        copied = backup_databases(cfg, target)
        self.assertIn("cache.sqlite3", copied)
        self.assertTrue(Path(copied["cache.sqlite3"]).exists())

    def test_cli_sessions_prune_flag_runs(self) -> None:
        import contextlib
        import io

        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            main(["--data-dir", self.tmp.name, "--sessions-prune", "5"])
        self.assertIn("pruned_sessions", buffer.getvalue())


class TestErrorMiddleware(AioHTTPTestCase):
    async def get_application(self):
        self._tmp = tempfile.TemporaryDirectory()
        cfg = Config(
            host="127.0.0.1",
            port=8080,
            data_dir=Path(self._tmp.name),
            web_dir=REPO_ROOT / "web",
        )
        self._assistant_app = AssistantApp(cfg)
        self._assistant_app.web_app.router.add_get("/boom", _boom)
        return self._assistant_app.web_app

    async def tearDownAsync(self) -> None:
        await super().tearDownAsync()
        self._tmp.cleanup()

    async def test_unhandled_error_becomes_json_with_request_id(self) -> None:
        resp = await self.client.get("/boom")
        self.assertEqual(resp.status, 500)
        body = await resp.json()
        self.assertEqual(body["error"], "internal_error")
        self.assertTrue(body["request_id"])
        self.assertEqual(resp.headers.get("X-Request-Id"), body["request_id"])

    async def test_health_reports_metrics(self) -> None:
        await self.client.get("/boom")
        resp = await self.client.get("/health")
        data = await resp.json()
        metrics = data["metrics"]
        self.assertGreaterEqual(metrics["requests_total"], 2)
        self.assertGreaterEqual(metrics["request_errors"], 1)
        self.assertIn("cache_hit_rate", metrics)
        self.assertEqual(resp.headers.get("X-Request-Id") is not None, True)


if __name__ == "__main__":
    unittest.main()


class TestStaticCachingAndPwa(AioHTTPTestCase):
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

    async def test_pwa_files_are_served(self) -> None:
        for path in ("/manifest.webmanifest", "/sw.js", "/icons/icon-192.png"):
            resp = await self.client.get(path)
            self.assertEqual(resp.status, 200, path)

    async def test_static_etag_returns_304(self) -> None:
        first = await self.client.get("/static/app.js")
        self.assertEqual(first.status, 200)
        etag = first.headers.get("ETag")
        self.assertTrue(etag)
        second = await self.client.get("/static/app.js", headers={"If-None-Match": etag})
        self.assertEqual(second.status, 304)

    async def test_json_is_gzipped_when_accepted(self) -> None:
        resp = await self.client.get("/health", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.headers.get("Content-Encoding"), "gzip")
