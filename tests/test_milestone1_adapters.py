"""Offline mock-server tests for Milestone 1 adapters, fallbacks, templates, and memory."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import TestServer

from assistant.config import Config
from assistant.pipeline.engine import PipelineEngine
from assistant.sources.base import HttpSourceClient
from assistant.sources.open_meteo import OpenMeteoClient, describe_wmo_code
from assistant.sources.registry import SourceRegistry
from assistant.sources.wikidata import WikidataClient
from assistant.sources.wikipedia import WikipediaClient
from assistant.storage.cache import CacheStore
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest


class TestMilestone1Adapters(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Config(data_dir=Path(self.tmp.name), web_dir=Path(self.tmp.name))
        self.cache = CacheStore(self.cfg.cache_db_path, max_bytes=self.cfg.cache_max_bytes)
        self.cache.open()
        self.sessions = SessionStore(self.cfg.session_db_path)
        self.sessions.open()

        self.app = web.Application()
        self.app.router.add_get("/wiki/rest/page/summary/{title}", self._wiki_summary)
        self.app.router.add_get("/wiki/w/api.php", self._wiki_action)
        self.app.router.add_get("/wikidata/w/api.php", self._wikidata_api)
        self.app.router.add_get("/meteo/geo", self._meteo_geo)
        self.app.router.add_get("/meteo/forecast", self._meteo_forecast)
        self.server = TestServer(self.app)
        await self.server.start_server()

        async def fast_sleep(_s: float) -> None:
            return None

        self.http = HttpSourceClient(
            self.cache, self.cfg.source_policies, "TestBot/1.0", sleep=fast_sleep
        )
        await self.http.start()

        self.sources = SourceRegistry(
            wikipedia=WikipediaClient(
                self.http,
                self.cache,
                rest_base=str(self.server.make_url("/wiki/rest")),
                action_url=str(self.server.make_url("/wiki/w/api.php")),
            ),
            wikidata=WikidataClient(
                self.http,
                api_url=str(self.server.make_url("/wikidata/w/api.php")),
            ),
            open_meteo=OpenMeteoClient(
                self.http,
                geocoding_url=str(self.server.make_url("/meteo/geo")),
                forecast_url=str(self.server.make_url("/meteo/forecast")),
            ),
        )
        self.engine = PipelineEngine(self.cfg, self.sessions, sources=self.sources)

    async def asyncTearDown(self) -> None:
        await self.http.close()
        await self.server.close()
        self.sessions.close()
        self.cache.close()
        self.tmp.cleanup()

    async def _wiki_summary(self, request: web.Request) -> web.Response:
        title = request.match_info["title"]
        if title == "Telephone":
            return web.json_response(
                {
                    "title": "Telephone",
                    "type": "standard",
                    "description": "telecommunications device",
                    "extract": "A telephone converts sound into electrical signals. Alexander Graham Bell received the first US patent in 1876.",
                    "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Telephone"}},
                }
            )
        if title == "Gir_National_Park":
            return web.json_response(
                {
                    "title": "Gir National Park",
                    "type": "standard",
                    "description": "national park in Gujarat",
                    "extract": "Gir National Park is home to the Asiatic lion. It is located in Gujarat, India.",
                    "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Gir_National_Park"}},
                }
            )
        if title == "Zorgonland":
            # Irrelevant hit test
            return web.json_response(
                {
                    "title": "Unrelated cheese",
                    "type": "standard",
                    "extract": "A fictional dairy article with zero overlap.",
                    "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Unrelated_cheese"}},
                }
            )
        return web.Response(status=404)

    async def _wiki_action(self, request: web.Request) -> web.Response:
        action = request.query.get("list") or request.query.get("prop")
        if action == "search":
            q = request.query.get("srsearch", "")
            if "gir" in q.casefold():
                return web.json_response(
                    {
                        "query": {
                            "search": [
                                {
                                    "title": "Gir National Park",
                                    "snippet": 'Famous for <span class="searchmatch">Asiatic lions</span> in Gujarat.',
                                }
                            ]
                        }
                    }
                )
            return web.json_response({"query": {"search": []}})
        if action == "extracts":
            return web.json_response(
                {
                    "query": {
                        "pages": {
                            "123": {
                                "title": "Telephone",
                                "extract": "Plain text extract about the telephone.",
                            }
                        }
                    }
                }
            )
        return web.json_response({})

    async def _wikidata_api(self, request: web.Request) -> web.Response:
        action = request.query.get("action")
        if action == "wbsearchentities":
            q = request.query.get("search", "").casefold()
            if "gujarat" in q:
                return web.json_response(
                    {"search": [{"id": "Q1061", "label": "Gujarat", "description": "state in western India"}]}
                )
            return web.json_response({"search": []})
        if action == "wbgetentities":
            ids = request.query.get("ids", "")
            if "Q1061" in ids:
                return web.json_response(
                    {
                        "entities": {
                            "Q1061": {
                                "claims": {
                                    "P36": [
                                        {
                                            "rank": "preferred",
                                            "mainsnak": {
                                                "datavalue": {
                                                    "type": "wikibase-entityid",
                                                    "value": {"id": "Q11910"},
                                                }
                                            },
                                        }
                                    ]
                                }
                            }
                        }
                    }
                )
            if "Q11910" in ids:
                return web.json_response(
                    {
                        "entities": {
                            "Q11910": {
                                "labels": {"en": {"value": "Gandhinagar"}},
                            }
                        }
                    }
                )
        return web.json_response({"entities": {}})

    async def _meteo_geo(self, request: web.Request) -> web.Response:
        name = request.query.get("name", "").casefold()
        if "junagadh" in name:
            return web.json_response(
                {
                    "results": [
                        {
                            "name": "Junagadh",
                            "admin1": "Gujarat",
                            "country": "India",
                            "latitude": 21.5222,
                            "longitude": 70.4579,
                            "timezone": "Asia/Kolkata",
                        }
                    ]
                }
            )
        return web.json_response({"results": []})

    async def _meteo_forecast(self, _request: web.Request) -> web.Response:
        return web.json_response(
            {
                "current": {
                    "temperature_2m": 24.5,
                    "relative_humidity_2m": 58,
                    "precipitation": 0.0,
                    "weather_code": 1,
                    "wind_speed_10m": 11.2,
                },
                "daily": {
                    "time": ["2026-12-27", "2026-12-28"],
                    "weather_code": [1, 2],
                    "temperature_2m_max": [29.0, 28.4],
                    "temperature_2m_min": [16.5, 17.0],
                    "precipitation_probability_max": [10, 20],
                },
            }
        )

    async def test_wikidata_capital_and_wiki_fallback_and_fts(self) -> None:
        r_wd = await self.engine.run(
            AnswerRequest(session_id="m1", text="What is the capital of Gujarat?")
        )
        self.assertIn("Gandhinagar", r_wd.answer)
        self.assertEqual(r_wd.citations[0].source, "wikidata")
        self.assertEqual(r_wd.citations[0].title, "Gujarat")

        # Fallback: Wikidata misses "telephone" -> Wikipedia REST summary hits + indexes FTS5
        self.assertFalse(self.cache.fts_loaded)
        r_wiki = await self.engine.run(
            AnswerRequest(session_id="m1", text="Who invented the telephone?")
        )
        self.assertIn("Alexander Graham Bell", r_wiki.answer)
        self.assertEqual(r_wiki.citations[0].title, "Telephone")
        self.assertTrue(self.cache.fts_loaded)

        # Direct search fallback + HTML tag stripping + summary fetch
        r_search = await self.engine.run(
            AnswerRequest(session_id="m1", text="Which wild cat is Gir National Park famous for?")
        )
        self.assertIn("Asiatic lion", r_search.answer)
        self.assertEqual(r_search.citations[0].title, "Gir National Park")

        # Fictional query rejected by relevance guard instead of returning unrelated hit
        r_miss = await self.engine.run(
            AnswerRequest(session_id="m1", text="What is the capital of Zorgonland?")
        )
        self.assertLess(r_miss.confidence, 0.4)
        self.assertIn("Zorgonland", r_miss.answer)

    async def test_open_meteo_weather_and_profile_city_fallback(self) -> None:
        self.assertEqual(describe_wmo_code(63), "moderate rain")
        r_tmr = await self.engine.run(
            AnswerRequest(session_id="w1", text="Weather in Junagadh tomorrow")
        )
        self.assertIn("Junagadh", r_tmr.answer)
        self.assertIn("partly cloudy", r_tmr.answer)
        self.assertEqual(r_tmr.citations[0].source, "open_meteo")

        # Without place and without profile city -> ask user
        r_ask = await self.engine.run(AnswerRequest(session_id="w2", text="Weather today"))
        self.assertIn("Which city", r_ask.answer)

        # Save explicit city then query without repeating place
        await self.engine.run(AnswerRequest(session_id="w2", text="I live in Junagadh"))
        r_city = await self.engine.run(AnswerRequest(session_id="w2", text="Weather today"))
        self.assertIn("24.5°C", r_city.answer)

    async def test_rotation_memory_and_repair(self) -> None:
        g1 = await self.engine.run(AnswerRequest(session_id="rot", text="Hello!"))
        g2 = await self.engine.run(AnswerRequest(session_id="rot", text="Hey there"))
        self.assertNotEqual(g1.answer, g2.answer)

        you_said = await self.engine.run(
            AnswerRequest(session_id="rot", text="What did you say earlier?")
        )
        self.assertIn("assistant", you_said.answer)

        repaired = await self.engine.run(
            AnswerRequest(session_id="rot", text="No, I meant Python")
        )
        self.assertIn("cleared the previous intent", repaired.answer)


if __name__ == "__main__":
    unittest.main()
