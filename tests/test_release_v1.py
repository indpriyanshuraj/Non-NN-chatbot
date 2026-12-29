"""Release v1.0.0 smoke & regression tests: version, --doctor, /health, and stale suggestion guard."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from aiohttp.test_utils import TestClient, TestServer

import assistant
from assistant.cli import run_doctor
from assistant.config import Config
from assistant.pipeline.engine import PipelineEngine
from assistant.server import AssistantApp
from assistant.sources.registry import SourceRegistry
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest, Citation, DiscourseState, TopicFrame


class ReleaseV1Tests(unittest.TestCase):
    def test_version_and_doctor_health(self) -> None:
        self.assertEqual(assistant.__version__, "1.0.0")
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(data_dir=Path(tmp))
            rep = run_doctor(cfg)
            self.assertEqual(rep["status"], "ok", msg=f"Doctor degraded: {rep}")
            self.assertEqual(rep["version"], "1.0.0")
            self.assertTrue(rep["sqlite_fts5"])
            for art in ("ppm_model", "kneser_ney", "dictionary_mini", "pos_lexicon", "wordnet_graph"):
                self.assertTrue(rep["artifacts"][art]["exists"], msg=f"Missing artifact {art}")

    def test_health_endpoint_reports_ready_and_lexicon_flags(self) -> None:
        async def _check() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                cfg = Config(data_dir=Path(tmp))
                app = AssistantApp(cfg)
                async with TestServer(app.web_app) as server:
                    async with TestClient(server) as client:
                        resp = await client.get("/health")
                        self.assertEqual(resp.status, 200)
                        self.assertIn("X-Request-Id", resp.headers)
                        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
                        data = await resp.json()
                        self.assertEqual(data["status"], "ok")
                        self.assertTrue(data["ready"])
                        self.assertEqual(data["version"], "1.0.0")
                        self.assertTrue(data["tiers_loaded"]["dictionary_mini"])
                        self.assertTrue(data["tiers_loaded"]["wordnet_graph"])
                        self.assertTrue(data["tiers_loaded"]["pos_lexicon"])

        asyncio.run(_check())

    def test_no_stale_suggestion_chips_after_topic_switch(self) -> None:
        fake_wiki = AsyncMock()
        fake_wiki.summary = AsyncMock(
            return_value={
                "title": "Mahatma Gandhi",
                "extract": "Mohandas Karamchand Gandhi (1869–1948) was an Indian lawyer and independence leader.",
                "description": "Indian lawyer",
                "type": "standard",
                "url": "https://en.wikipedia.org/wiki/Mahatma_Gandhi",
                "stale": False,
                "from_cache": False,
                "citation": Citation(
                    source="wikipedia_summary",
                    title="Mahatma Gandhi",
                    url="https://en.wikipedia.org/wiki/Mahatma_Gandhi",
                    snippet="Mohandas Karamchand Gandhi was an Indian lawyer.",
                ),
            }
        )
        fake_wiki.search = AsyncMock(return_value=[])
        fake_wiki.extract = AsyncMock(return_value=None)
        fake_wiki.sections = AsyncMock(return_value=[])

        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(data_dir=Path(tmp))
            store = SessionStore(cfg.session_db_path)
            store.save_discourse(
                "stale_s",
                DiscourseState(
                    active_topic=TopicFrame(
                        topic="Remember the Titans",
                        available_headings=["Plot", "Cast", "Reception"],
                    )
                ),
            )
            engine = PipelineEngine(cfg, store, sources=SourceRegistry(wikipedia=fake_wiki))
            resp = asyncio.run(engine.run(AnswerRequest(text="Who was Mahatma Gandhi", session_id="stale_s")))
            joined_sugs = " ".join(resp.suggestions).casefold()
            self.assertNotIn("titans", joined_sugs)
            self.assertNotIn("plot", joined_sugs)
            self.assertIn("mahatma gandhi", resp.answer.casefold())


if __name__ == "__main__":
    unittest.main()
