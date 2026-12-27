"""Tests for TokenBucket, Retry-After parsing, backoff, and stale fallback."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import TestServer

from assistant.config import SourcePolicy
from assistant.sources.base import HttpSourceClient, SourceError, TokenBucket, parse_retry_after
from assistant.storage.cache import CacheStore, make_cache_key


class TestRateHelpers(unittest.IsolatedAsyncioTestCase):
    def test_parse_retry_after_seconds(self) -> None:
        self.assertEqual(parse_retry_after("7"), 7.0)
        self.assertIsNone(parse_retry_after(None))
        self.assertIsNone(parse_retry_after("not-a-date"))

    async def test_token_bucket_queues_when_empty(self) -> None:
        slept: list[float] = []
        now = 0.0

        def clock() -> float:
            return now

        async def sleep(sec: float) -> None:
            nonlocal now
            slept.append(round(sec, 3))
            now += sec

        bucket = TokenBucket(rate_per_sec=2.0, burst=1, clock=clock, sleep=sleep)
        await bucket.acquire()
        await bucket.acquire()
        self.assertEqual(slept, [0.5])


class TestHttpSourceClient(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.now = 10_000.0
        self.cache = CacheStore(
            Path(self.tmp.name) / "cache.sqlite3",
            clock=lambda: self.now,
        )
        self.cache.open()
        self.sleeps: list[float] = []

        async def fake_sleep(sec: float) -> None:
            self.sleeps.append(sec)

        self.fake_sleep = fake_sleep

    async def asyncTearDown(self) -> None:
        self.cache.close()
        self.tmp.cleanup()

    async def test_retry_after_and_wikimedia_min_wait_and_stale_fallback(self) -> None:
        hits = 0

        async def handler(request: web.Request) -> web.Response:
            nonlocal hits
            hits += 1
            mode = request.query.get("mode", "429")
            if mode == "badjson":
                return web.Response(text="{not json")
            if mode == "retry_after":
                if hits == 1:
                    return web.Response(status=429, headers={"Retry-After": "3"})
                return web.json_response({"ok": True})
            return web.Response(status=503)

        app = web.Application()
        app.router.add_get("/test", handler)
        server = TestServer(app)
        await server.start_server()
        try:
            policies = {
                "wikipedia_summary": SourcePolicy(
                    name="wikipedia_summary",
                    rate_per_sec=100.0,
                    burst=10,
                    max_concurrent=3,
                    ttl_seconds=60,
                    stale_ttl_seconds=300,
                    requires_user_agent=True,
                ),
            }
            client = HttpSourceClient(
                self.cache, policies, "TestBot/1.0", sleep=self.fake_sleep
            )
            await client.start()
            try:
                # Retry-After=3 honored on first retry.
                res = await client.fetch_json(
                    "wikipedia_summary",
                    str(server.make_url("/test")),
                    cache_query="retry case",
                    params={"mode": "retry_after"},
                )
                self.assertEqual(res.data, {"ok": True})
                self.assertIn(3.0, self.sleeps)

                # Seed stale cache, then trigger 503 with no Retry-After -> waits >= 5s & falls back to stale.
                stale_key = make_cache_key("wikipedia_summary", "stale item", locale="en")
                self.cache.put(stale_key, "wikipedia_summary", {"cached": "yes"}, ttl=10, stale_ttl=100)
                self.now += 20
                self.sleeps.clear()
                fallback = await client.fetch_json(
                    "wikipedia_summary",
                    str(server.make_url("/test")),
                    cache_query="stale item",
                    params={"mode": "503"},
                )
                self.assertTrue(fallback.stale)
                self.assertEqual(fallback.data, {"cached": "yes"})
                self.assertTrue(all(w >= 5.0 for w in self.sleeps))

                # Malformed JSON raises SourceError when no stale entry exists.
                with self.assertRaises(SourceError):
                    await client.fetch_json(
                        "wikipedia_summary",
                        str(server.make_url("/test")),
                        cache_query="badjson",
                        params={"mode": "badjson"},
                    )
            finally:
                await client.close()
        finally:
            await server.close()


if __name__ == "__main__":
    unittest.main()
