"""Tests for SQLite CacheStore, canonical keys, LRU, stale serving, single-flight, and FTS5."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from assistant.storage.cache import CacheStore, SingleFlight, canonicalize_query, make_cache_key


class TestCanonicalKeys(unittest.TestCase):
    def test_preserves_negation_numbers_dates_units_locale(self) -> None:
        self.assertNotEqual(
            make_cache_key("wiki", "is python safe", locale="en"),
            make_cache_key("wiki", "is python not safe", locale="en"),
        )
        self.assertNotEqual(
            make_cache_key("open_meteo", "temp 20°C", locale="en"),
            make_cache_key("open_meteo", "temp 20°F", locale="en"),
        )
        self.assertNotEqual(
            make_cache_key("open_meteo", "weather 2026-12-27", locale="en"),
            make_cache_key("open_meteo", "weather 2026-12-28", locale="en"),
        )
        self.assertNotEqual(
            make_cache_key("wiki", "capital of france", locale="en"),
            make_cache_key("wiki", "capital of france", locale="fr"),
        )
        self.assertEqual(
            make_cache_key("wiki", "Who invented the telephone?!", locale="en"),
            make_cache_key("wiki", "who invented the telephone", locale="en"),
        )
        self.assertIn("without", canonicalize_query("Tea without sugar?"))


class TestCacheStore(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.now = 1_000_000.0
        self.store = CacheStore(
            Path(self.tmp.name) / "cache.sqlite3",
            max_bytes=120,
            clock=lambda: self.now,
        )
        self.store.open()

    def tearDown(self) -> None:
        self.store.close()
        self.tmp.cleanup()

    def test_ttl_and_per_source_stale_window(self) -> None:
        self.store.put("k_stale", "wiki", {"v": 1}, ttl=60, stale_ttl=120)
        self.store.put("k_nostale", "live", {"v": 2}, ttl=60, stale_ttl=0)

        entry = self.store.get("k_stale")
        self.assertIsNotNone(entry)
        assert entry is not None
        self.assertFalse(entry.stale)

        self.now += 90  # Past ttl, inside stale_ttl
        self.assertIsNone(self.store.get("k_stale", allow_stale=False))
        stale_entry = self.store.get("k_stale", allow_stale=True)
        self.assertIsNotNone(stale_entry)
        assert stale_entry is not None
        self.assertTrue(stale_entry.stale)
        self.assertIsNone(self.store.get("k_nostale", allow_stale=True))

        self.now += 100  # Past ttl + stale_ttl
        self.assertIsNone(self.store.get("k_stale", allow_stale=True))

    def test_lru_uses_last_access_and_evicts_expired_first(self) -> None:
        self.store.put("old_popular", "wiki", {"p": "a" * 30}, ttl=500, stale_ttl=0)
        self.now += 10
        self.store.put("expired_one", "wiki", {"p": "b" * 30}, ttl=5, stale_ttl=0)
        self.now += 10
        # Access old_popular so its last_access is newer than expired_one and fresh_unused.
        self.assertIsNotNone(self.store.get("old_popular"))
        self.now += 10
        # Trigger eviction with a large fresh entry; expired_one must go before old_popular.
        self.store.put("new_entry", "wiki", {"p": "c" * 35}, ttl=500, stale_ttl=0)

        self.assertIsNone(self.store.get("expired_one", allow_stale=True))
        self.assertIsNotNone(self.store.get("old_popular"))
        self.assertLessEqual(self.store.total_payload_bytes(), 120)

    def test_fts_is_lazy_and_searchable(self) -> None:
        self.assertFalse(self.store.fts_loaded)
        self.store.index_article("Telephone", "Alexander Graham Bell patented the telephone in 1876.")
        self.assertTrue(self.store.fts_loaded)
        hits = self.store.search_articles("Alexander telephone")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["title"], "Telephone")


class TestSingleFlight(unittest.IsolatedAsyncioTestCase):
    async def test_coalesces_concurrent_calls(self) -> None:
        sf = SingleFlight()
        calls = 0

        async def factory() -> int:
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.02)
            return 42

        results = await asyncio.gather(*(sf.run("same", factory) for _ in range(5)))
        self.assertEqual(results, [42, 42, 42, 42, 42])
        self.assertEqual(calls, 1)

    async def test_clears_inflight_after_error(self) -> None:
        sf = SingleFlight()
        attempt = 0

        async def flaky() -> str:
            nonlocal attempt
            attempt += 1
            if attempt == 1:
                raise RuntimeError("boom")
            return "ok"

        with self.assertRaises(RuntimeError):
            await sf.run("k", flaky)
        self.assertEqual(await sf.run("k", flaky), "ok")

    async def test_propagates_error_to_concurrent_waiters(self) -> None:
        sf = SingleFlight()
        calls = 0

        async def fail_slow() -> str:
            nonlocal calls
            calls += 1
            await asyncio.sleep(0.02)
            raise RuntimeError("shared boom")

        results = await asyncio.gather(
            *(sf.run("errkey", fail_slow) for _ in range(3)),
            return_exceptions=True,
        )
        self.assertEqual(calls, 1)
        self.assertTrue(all(isinstance(r, RuntimeError) for r in results))


if __name__ == "__main__":
    unittest.main()
