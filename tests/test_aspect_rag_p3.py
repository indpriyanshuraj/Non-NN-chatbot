"""Unit & integration tests for P3 section-aware aspect RAG & unified chunk retrieval."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from assistant.config import Config
from assistant.pipeline.engine import PipelineEngine
from assistant.pipeline.rag import (
    match_aspect_headings,
    retrieve_aspect_answer,
    select_mmr_sentences,
    split_wikipedia_sections,
)
from assistant.pipeline.source_detect import detect_aspect
from assistant.storage.cache import CacheStore, make_cache_key
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest, DiscourseState, TopicFrame

_RAIN_EXTRACT = """
Rain is liquid water in the form of droplets that have condensed from atmospheric water vapor.

== Ecological benefits ==
Rain provides essential freshwater for rivers, lakes, and groundwater aquifers across ecosystems. It nourishes crops and forests while naturally cooling hot urban air during summer months.

== Hazards and flooding ==
Intense rainfall can trigger flash floods that damage roads, homes, and farmland. Prolonged heavy rain causes soil erosion on deforested hillsides and increases landslide risk.

== Formation mechanism ==
Moisture evaporates from oceans and rises into cooler air where it condenses around microscopic dust particles. When water droplets coalesce and grow too heavy for updrafts, they fall as rain.

== References ==
Smith, J. 2020. Atmospheric Water.
"""


class _FakeWiki:
    def __init__(self, cache: CacheStore) -> None:
        self.cache = cache
        self.section_calls = 0

    async def sections(self, title: str) -> list[dict[str, object]]:
        return [
            {"index": 1, "line": "History", "level": "2"},
            {"index": 2, "line": "Advantages and disadvantages", "level": "2"},
        ]

    async def fetch_section(self, title: str, section_index: int, *, heading: str = "") -> dict[str, object] | None:
        self.section_calls += 1
        body = (
            "Solar panels cut electricity bills and emit zero direct carbon while operating. "
            "However, upfront installation cost is high and output drops at night."
        )
        self.cache.index_article_sections(title, [(section_index, heading, body)], url=f"https://en.wikipedia.org/wiki/{title}")
        return {"title": title, "section_idx": section_index, "heading": heading, "body": body, "url": f"https://en.wikipedia.org/wiki/{title}"}


class _FakeSources:
    def __init__(self, wiki: _FakeWiki) -> None:
        self.wikipedia = wiki


class TestAspectRAGP3(unittest.TestCase):
    def test_split_sections_filters_noise_headings(self) -> None:
        secs = split_wikipedia_sections(_RAIN_EXTRACT)
        heads = [h for _, h, _ in secs]
        self.assertIn("Overview", heads)
        self.assertIn("Ecological benefits", heads)
        self.assertIn("Hazards and flooding", heads)
        self.assertIn("Formation mechanism", heads)
        self.assertNotIn("References", heads)

    def test_mmr_diversity_and_unread_sentence_cursor(self) -> None:
        blocks = [
            "Rain nourishes crops and fills reservoirs with freshwater. "
            "Rain nourishes crops and fills lakes with freshwater. "
            "Heavy storms trigger flash floods on steep urban roads. "
            "Cooler air makes water vapor condense around dust particles."
        ]
        s1, h1 = select_mmr_sentences(blocks, "rain benefits", top_k=2)
        self.assertEqual(len(s1), 2)
        s2, h2 = select_mmr_sentences(blocks, "rain", top_k=2, seen_hashes=set(h1))
        self.assertTrue(s2)
        self.assertTrue(set(h1).isdisjoint(set(h2)))

    def test_engine_pros_cons_mechanism_and_elliptical_rain_not_hijacked_by_weather(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = Config(data_dir=Path(td))
            cache = CacheStore(cfg.cache_db_path)
            cache.open()
            store = SessionStore(cfg.session_db_path)
            store.open()
            try:
                secs = split_wikipedia_sections(_RAIN_EXTRACT)
                cache.index_article_sections("Rain", secs, url="https://en.wikipedia.org/wiki/Rain")
                engine = PipelineEngine(cfg, store, sources=None, cache=cache)

                async def run() -> None:
                    r_pros = await engine.run(AnswerRequest(session_id="r1", text="What are the pros of rain?"))
                    self.assertEqual(r_pros.route_class, "factoid")
                    self.assertIn("freshwater", r_pros.answer.casefold())
                    self.assertTrue(r_pros.citations)

                    # Elliptical follow-up against persisted Rain topic frame.
                    r_cons = await engine.run(AnswerRequest(session_id="r1", text="and its disadvantages?"))
                    self.assertEqual(r_cons.route_class, "factoid")
                    self.assertIn("flood", r_cons.answer.casefold())

                    r_mech = await engine.run(AnswerRequest(session_id="r1", text="how does it work?"))
                    self.assertEqual(r_mech.route_class, "factoid")
                    self.assertIn("condense", r_mech.answer.casefold())

                    # Unread cursor records shown hashes and covered sections.
                    disc = store.get_discourse("r1")
                    self.assertIsNotNone(disc.active_topic)
                    self.assertTrue(disc.active_topic.unread_sentence_hashes)  # type: ignore[union-attr]
                    self.assertTrue(disc.active_topic.covered_sections)  # type: ignore[union-attr]

                asyncio.run(run())
            finally:
                store.close()
                cache.close()

    def test_on_demand_wikipedia_parse_section_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cache = CacheStore(Path(td) / "cache.sqlite3")
            cache.open()
            try:
                wiki = _FakeWiki(cache)
                sources = _FakeSources(wiki)
                aspect = detect_aspect("pros and cons of Solar energy", DiscourseState())

                async def run() -> None:
                    res = await retrieve_aspect_answer(
                        "pros and cons of Solar energy",
                        aspect,
                        cache=cache,
                        sources=sources,
                    )
                    self.assertIsNotNone(res)
                    assert res is not None
                    self.assertEqual(wiki.section_calls, 1)
                    self.assertIn("electricity", res.answer.casefold())
                    self.assertIn("upfront", res.answer.casefold())
                    # Verify section was cached for future offline queries.
                    self.assertIn("Advantages and disadvantages", cache.list_article_headings("Solar energy"))

                asyncio.run(run())
            finally:
                cache.close()

    def test_eviction_drops_sections_before_lead_cache(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cache = CacheStore(Path(td) / "cache.sqlite3", max_bytes=300)
            cache.open()
            try:
                key = make_cache_key("wikipedia_summary", "Rain")
                cache.put(key, "wikipedia_summary", {"title": "Rain"}, ttl=3600, stale_ttl=3600)
                cache.index_article_sections(
                    "Rain",
                    [(1, "Long section", "word " * 120)],
                    url="https://en.wikipedia.org/wiki/Rain",
                )
                evicted = cache.evict_if_needed()
                self.assertGreaterEqual(evicted, 1)
                self.assertEqual(cache.list_article_headings("Rain"), [])
                # Lead summary entry survived because sections were evicted first!
                self.assertIsNotNone(cache.get(key))
            finally:
                cache.close()


if __name__ == "__main__":
    unittest.main()
