"""Tests for generalized JSON collection QA (elements.json + modified/custom datasets),
Modrinth & expanded keyless APIs, custom counts/city weather, and multi-task pairing.
"""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from assistant.config import Config
from assistant.nlp.slots import split_multi_questions
from assistant.pipeline.engine import PipelineEngine
from assistant.pipeline.files import try_execute_file_task
from assistant.sources.base import SourceResult
from assistant.sources.keyless import KeylessClient, detect_category, extract_limit, extract_modrinth_options
from assistant.sources.reference import JokeClient
from assistant.sources.registry import SourceRegistry
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest, Attachment

ELEMENTS_PATH = Path("/storage/emulated/0/.code/ai/elements.json")


class _MockHttp:
    def __init__(self, handler) -> None:
        self._handler = handler
        self.calls: list[tuple[str, str, dict | None]] = []

    async def fetch_json(self, source: str, url: str, **kwargs):
        self.calls.append((source, url, kwargs.get("params")))
        return SourceResult(source=source, data=self._handler(url, kwargs.get("params")), from_cache=False, stale=False, elapsed_ms=1.0)


class GeneralizedJsonCollectionTests(unittest.TestCase):
    def _ask(self, filename: str, raw_text: str, query: str) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(data_dir=Path(tmp))
            store = SessionStore(cfg.session_db_path)
            att = Attachment(name=filename, mime="application/json", size=len(raw_text.encode("utf-8")), text=raw_text)
            res = try_execute_file_task("t1", query, "s1", store, [att], 0.0)
            self.assertIsNotNone(res)
            assert res is not None
            return str(res.value.get("matches", [{}])[0].get("excerpt") or res.value)

    @unittest.skipUnless(ELEMENTS_PATH.is_file(), "elements.json not present in parent dir")
    def test_real_elements_json_queries(self) -> None:
        raw = ELEMENTS_PATH.read_text(encoding="utf-8")

        ans_count_gas = self._ask("elements.json", raw, "@elements.json how many elements are Gas?")
        self.assertIn("11", ans_count_gas)

        ans_rad = self._ask("elements.json", raw, "@elements.json which elements are radioactive?")
        self.assertIn("Uranium", ans_rad)
        self.assertIn("is_radioactive", ans_rad)

        ans_noble = self._ask("elements.json", raw, "@elements.json list all noble gases")
        self.assertIn("Helium", ans_noble)
        self.assertIn("Neon", ans_noble)

        ans_heavy = self._ask("elements.json", raw, "@elements.json heaviest element")
        self.assertIn("Ununennium", ans_heavy)
        self.assertIn("315 u", ans_heavy)

        ans_avg = self._ask("elements.json", raw, "@elements.json average atomic mass")
        self.assertIn("u", ans_avg)

        ans_gt = self._ask("elements.json", raw, "@elements.json elements with number > 115")
        self.assertIn("Livermorium", ans_gt)
        self.assertIn("Oganesson", ans_gt)

        ans_cmp = self._ask("elements.json", raw, "@elements.json compare Iron and Gold")
        self.assertIn("| Field | Iron | Gold |", ans_cmp)
        self.assertIn("Fe", ans_cmp)
        self.assertIn("Au", ans_cmp)

        ans_boil_c = self._ask("elements.json", raw, "@elements.json boiling point of Hydrogen in celsius")
        self.assertIn("-252.88", ans_boil_c)
        self.assertIn("°C", ans_boil_c)

    @unittest.skipUnless(ELEMENTS_PATH.is_file(), "elements.json not present in parent dir")
    def test_modified_elements_and_totally_different_schema(self) -> None:
        # Modified copy of elements.json with a fictional element added.
        data = json.loads(ELEMENTS_PATH.read_text(encoding="utf-8"))
        data["elements"].append(
            {
                "name": "Vibranium",
                "symbol": "Vb",
                "number": 120,
                "atomic_mass": 350.5,
                "density": 4.2,
                "category": "fictional metal",
                "phase": "Solid",
                "is_radioactive": True,
            }
        )
        mod_raw = json.dumps(data)
        self.assertIn("Vibranium", self._ask("elements_mod.json", mod_raw, "@elements_mod.json heaviest element"))
        self.assertIn("Vibranium", self._ask("elements_mod.json", mod_raw, "@elements_mod.json elements with number > 119"))

        # Unrelated schema (planets.json) proves rules aren't chemistry-hardcoded.
        planets = json.dumps(
            {
                "metadata": {"units": {"radius": "km", "temp": "K"}},
                "data": {
                    "planets": [
                        {"name": "Mercury", "radius": 2440, "temp": 440, "has_rings": False, "type": "rocky"},
                        {"name": "Saturn", "radius": 58232, "temp": 134, "has_rings": True, "type": "gas giant"},
                        {"name": "Jupiter", "radius": 69911, "temp": 165, "has_rings": True, "type": "gas giant"},
                    ]
                },
            }
        )
        self.assertIn("Jupiter", self._ask("planets.json", planets, "@planets.json largest radius"))
        self.assertIn("Saturn", self._ask("planets.json", planets, "@planets.json which planets have rings?"))
        self.assertIn("2", self._ask("planets.json", planets, "@planets.json how many gas giant"))
        self.assertIn("| Field | Mercury | Saturn |", self._ask("planets.json", planets, "@planets.json compare Mercury and Saturn"))


class KeylessApisAndCustomizationTests(unittest.TestCase):
    def test_modrinth_options_and_limit_detection(self) -> None:
        self.assertEqual(detect_category("search modrint for 5 fabric sodium mods"), "mod")
        self.assertEqual(extract_limit("search modrint for 5 fabric sodium mods"), 5)
        q, extra = extract_modrinth_options("search modrint for 5 fabric sodium mods")
        self.assertEqual(q, "sodium")
        self.assertIn("project_type:mod", extra["facets"])
        self.assertIn("categories:fabric", extra["facets"])
        self.assertEqual(detect_category("top 3 hacker news stories about sqlite"), "tech_news")
        self.assertEqual(detect_category("find 4 github repos for python"), "repo")
        self.assertEqual(detect_category("give me 3 spaceflight news"), "space")
        self.assertEqual(detect_category("give me some advice"), "advice")
        self.assertEqual(detect_category("quiz me with 5 trivia questions"), "trivia")

    def test_keyless_client_modrinth_and_new_apis(self) -> None:
        def handler(url: str, params):
            if "modrinth" in url:
                return {
                    "hits": [
                        {"title": f"Mod {i}", "slug": f"mod-{i}", "description": "Fast", "downloads": i * 1000, "author": "dev", "project_type": "mod"}
                        for i in range(1, 7)
                    ]
                }
            if "hn.algolia.com" in url:
                return {"hits": [{"title": "SQLite Story", "url": "https://ex.com", "points": 99, "author": "alice", "objectID": "1"}]}
            if "api.github.com" in url:
                return {"items": [{"full_name": "org/repo", "description": "Cool", "stargazers_count": 42, "language": "Python", "html_url": "https://gh.example"}]}
            if "adviceslip" in url:
                return {"slip": {"id": 1, "advice": "Test your code."}}
            return {}

        mock_http = _MockHttp(handler)
        client = KeylessClient(mock_http)  # type: ignore[arg-type]
        mod_res = asyncio.run(client.lookup("mod", "sodium", limit=5, extra_params={"facets": '[["project_type:mod"]]'}))
        self.assertEqual(mod_res["source"], "modrinth")
        self.assertEqual(len(mod_res["items"]), 5)
        self.assertEqual(mod_res["items"][0]["extra"]["downloads"], 1000)
        self.assertEqual(asyncio.run(client.lookup("tech_news", "sqlite", limit=1))["items"][0]["title"], "SQLite Story")
        self.assertEqual(asyncio.run(client.lookup("repo", "sqlite", limit=1))["items"][0]["title"], "org/repo")
        self.assertEqual(asyncio.run(client.lookup("advice", "", limit=1))["items"][0]["text"], "Test your code.")

    def test_joke_client_batch_returns_7_unique_jokes(self) -> None:
        def handler(url: str, params):
            if "jokeapi.dev" in url:
                return {
                    "error": False,
                    "jokes": [
                        {"type": "single", "joke": f"Unique joke number {i}", "category": "Programming"}
                        for i in range(1, 10)
                    ],
                }
            return {}

        client = JokeClient(_MockHttp(handler), include_jokeapi=True)  # type: ignore[arg-type]
        jokes = asyncio.run(client.random_jokes(count=7, category="Programming"))
        self.assertEqual(len(jokes), 7)
        self.assertEqual(len({j["setup"] for j in jokes}), 7)


class MultiTaskCompoundTests(unittest.TestCase):
    def test_split_exact_user_prompt_and_guards(self) -> None:
        parts = split_multi_questions("tell me 7 joke and tell about some latest new and wheater in my city delhi")
        self.assertEqual(parts, ["tell me 7 joke", "tell about some latest new", "wheater in my city delhi"])
        # Guards must keep single-intent prompts intact!
        self.assertEqual(len(split_multi_questions("pros and cons of solar energy")), 1)
        self.assertEqual(len(split_multi_questions("compare python and java")), 1)
        self.assertEqual(len(split_multi_questions("write an email to Asha and Rohan")), 1)

    def test_pipeline_executes_7_jokes_news_and_delhi_weather_together(self) -> None:
        fake_joke = AsyncMock()
        fake_joke.random_jokes = AsyncMock(
            return_value=[{"setup": f"Joke #{i}", "punchline": "", "category": "dad", "source": "jokeapi"} for i in range(1, 8)]
        )
        fake_rss = AsyncMock()
        fake_rss.fetch_headlines = AsyncMock(
            return_value=[{"title": f"Headline {i}", "url": f"https://news.example/{i}", "stale": False} for i in range(1, 6)]
        )
        fake_meteo = AsyncMock()
        fake_meteo.forecast = AsyncMock(
            return_value={
                "place": "Delhi, India",
                "day_offset": 0,
                "current": {"temp_c": 24, "condition": "Clear", "humidity_pct": 40, "wind_kmh": 8},
                "daily": {"temp_min_c": 14, "temp_max_c": 26, "precip_prob_max": 5},
                "stale": False,
                "citation": {"source": "open_meteo", "title": "Weather:Delhi", "url": "https://open-meteo.com/"},
            }
        )
        # Provide real Citation object.
        from assistant.types import Citation

        fake_meteo.forecast.return_value["citation"] = Citation(
            source="open_meteo", title="Weather:Delhi", url="https://open-meteo.com/"
        )

        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(data_dir=Path(tmp))
            store = SessionStore(cfg.session_db_path)
            engine = PipelineEngine(
                cfg,
                store,
                sources=SourceRegistry(joke=fake_joke, rss=fake_rss, open_meteo=fake_meteo),
            )
            resp = asyncio.run(
                engine.run(
                    AnswerRequest(
                        text="tell me 7 joke and tell about some latest new and wheater in my city delhi",
                        session_id="combo1",
                    )
                )
            )
            self.assertEqual(resp.route_class, "multi")
            self.assertIn("### Jokes (7)", resp.answer)
            self.assertIn("Joke #7", resp.answer)
            self.assertIn("### Latest Top News (5)", resp.answer)
            self.assertIn("Headline 5", resp.answer)
            self.assertIn("Delhi", resp.answer)
            self.assertIn("24°C", resp.answer)
            fake_joke.random_jokes.assert_awaited_once_with(count=7, category="Any")
            fake_meteo.forecast.assert_awaited_once_with("delhi", day_offset=0)


if __name__ == "__main__":
    unittest.main()
