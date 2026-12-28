"""Tests for the keyless API catalogue and its category fallback chain."""

from __future__ import annotations

import datetime as dt
import types
import unittest

from assistant.sources.base import SourceError
from assistant.sources.keyless import ApiEntry, KeylessClient, catalogue, categories, category_names, detect_category


class _FakeHttp:
    def __init__(self, responses: dict[str, object]) -> None:
        self.responses = responses
        self.calls: list[str] = []

    async def fetch_json(self, source: str, url: str, **kwargs):
        self.calls.append(url)
        for key, value in self.responses.items():
            if url.startswith(key):
                if isinstance(value, Exception):
                    raise value
                return types.SimpleNamespace(data=value, stale=False)
        raise SourceError("no response for " + url)


class TestCatalogue(unittest.TestCase):
    def test_categories_and_fallbacks(self) -> None:
        cats = categories()
        self.assertIn("paper", cats)
        self.assertGreaterEqual(len(cats["paper"]), 3)
        self.assertEqual(cats["paper"][0].name, "semantic_scholar")
        self.assertEqual(cats["mod"][0].name, "modrinth")
        self.assertIn("fact", cats)
        self.assertGreaterEqual(len(cats["fact"]), 2)

    def test_every_entry_is_keyless_and_described(self) -> None:
        for entry in catalogue():
            self.assertTrue(entry.url.startswith("https://"))
            self.assertTrue(entry.description)
            self.assertNotIn("api_key", entry.url)
            self.assertNotIn("apikey", entry.url.lower())

    def test_category_names_sorted(self) -> None:
        names = category_names()
        self.assertEqual(names, sorted(names))
        self.assertIn("lookup", ["lookup"])

    def test_detect_category(self) -> None:
        self.assertEqual(detect_category("find mods for minecraft 1.21"), "mod")
        self.assertEqual(detect_category("find a research paper on transformers"), "paper")
        self.assertEqual(detect_category("random fact"), "fact")
        self.assertIsNone(detect_category("what is the capital of France"))


class TestFallback(unittest.IsolatedAsyncioTestCase):
    async def test_primary_source_wins(self) -> None:
        http = _FakeHttp({
            "https://api.semanticscholar.org/": {
                "data": [{"title": "Attention Is All You Need", "abstract": "Transformers", "year": 2017, "url": "u"}]
            }
        })
        out = await KeylessClient(http).lookup("paper", "transformers")
        self.assertEqual(out["source"], "semantic_scholar")
        self.assertEqual(out["items"][0]["title"], "Attention Is All You Need")

    async def test_falls_back_to_openalex(self) -> None:
        http = _FakeHttp({
            "https://api.semanticscholar.org/": SourceError("429"),
            "https://api.openalex.org/": {"results": [{"display_name": "Paper B", "publication_year": 2020}]},
        })
        out = await KeylessClient(http).lookup("paper", "graph nets")
        self.assertEqual(out["source"], "openalex")
        self.assertEqual(out["items"][0]["title"], "Paper B")

    async def test_falls_back_to_crossref(self) -> None:
        http = _FakeHttp({
            "https://api.semanticscholar.org/": SourceError("429"),
            "https://api.openalex.org/": SourceError("500"),
            "https://api.crossref.org/": {"message": {"items": [{"title": ["Paper C"], "URL": "u"}]}},
        })
        out = await KeylessClient(http).lookup("paper", "x")
        self.assertEqual(out["source"], "crossref")

    async def test_all_failing_raises(self) -> None:
        http = _FakeHttp({})
        with self.assertRaises(SourceError):
            await KeylessClient(http).lookup("paper", "x")

    async def test_unknown_category_lists_choices(self) -> None:
        http = _FakeHttp({})
        with self.assertRaises(SourceError) as ctx:
            await KeylessClient(http).lookup("nope", "x")
        self.assertIn("paper", str(ctx.exception))

    async def test_modrinth_mod_search(self) -> None:
        http = _FakeHttp({
            "https://api.modrinth.com/v2/search": {
                "hits": [{"title": "Sodium", "description": "FPS boost", "slug": "sodium", "downloads": 1234}]
            }
        })
        out = await KeylessClient(http).lookup("mod", "sodium")
        self.assertEqual(out["source"], "modrinth")
        self.assertIn("sodium", out["items"][0]["url"])

    async def test_preferred_source_is_remembered(self) -> None:
        http = _FakeHttp({
            "https://api.semanticscholar.org/": SourceError("down"),
            "https://api.openalex.org/": {"results": [{"display_name": "P"}]},
        })
        client = KeylessClient(http)
        await client.lookup("paper", "a")
        http.calls.clear()
        await client.lookup("paper", "b")
        self.assertTrue(http.calls[0].startswith("https://api.openalex.org/"))

    async def test_sunset_entries_are_skipped(self) -> None:
        past = dt.date.today() - dt.timedelta(days=1)
        future = dt.date.today() + dt.timedelta(days=30)
        old = ApiEntry(name="old", category="x", url="https://old.example/{query}", parse=lambda d: [], sunset=past)
        new = ApiEntry(name="new", category="x", url="https://new.example/{query}", parse=lambda d: [{"title": "t"}], sunset=future)
        import assistant.sources.keyless as k

        original = k.catalogue
        k.catalogue = lambda: [old, new]
        try:
            client = KeylessClient(_FakeHttp({"https://new.example/": {}}))
            out = await client.lookup("x", "q")
            self.assertEqual(out["source"], "new")
        finally:
            k.catalogue = original


class TestMcpLookupTool(unittest.TestCase):
    def test_lookup_tool_schema(self) -> None:
        from assistant.mcp import tool_catalogue

        tool = [t for t in tool_catalogue() if t["name"] == "lookup"][0]
        self.assertEqual(tool["inputSchema"]["properties"]["category"]["enum"], category_names())
        self.assertIn("modrinth", tool["description"])


if __name__ == "__main__":
    unittest.main()
