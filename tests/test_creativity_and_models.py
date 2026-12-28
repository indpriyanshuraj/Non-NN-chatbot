"""Tests for grok-inspired creativity upgrades, natural Markdown prose & server model selection."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path

from aiohttp.test_utils import AioHTTPTestCase

from assistant.config import Config
from assistant.models import list_model_profiles, resolve_model_profile
from assistant.nonfact.compositions import build_composition
from assistant.nonfact.creative import generate_poem, generate_story
from assistant.nonfact.story_library import measure_creative_quality
from assistant.pipeline.engine import PipelineEngine
from assistant.server import AssistantApp
from assistant.storage.cache import CacheStore
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest


class TestCreativeQualityAndDiversity(unittest.TestCase):
    def test_story_has_no_beat_labels_no_repeats_and_rotates_archetypes(self) -> None:
        s1 = generate_story("write a story about a lighthouse", seed=1, target_words=240)
        avoid = set(s1["used_keys"])  # type: ignore[arg-type]
        s2 = generate_story("write another story about a lighthouse", seed=2, target_words=240, avoid_keys=avoid)

        self.assertNotEqual(s1["archetype"], s2["archetype"])
        self.assertNotEqual(s1["setting"], s2["setting"])

        t1 = "\n\n".join(s1["steps"])  # type: ignore[arg-type]
        q1 = measure_creative_quality(t1)
        self.assertFalse(q1["has_beat_labels"])
        self.assertEqual(q1["repeated_sentences"], 0)
        self.assertGreaterEqual(q1["unique_bigram_ratio"], 0.80)
        # Markdown emphasis present (**bold**, *italic* or __underline__).
        self.assertIn("**", t1)

    def test_poem_monsoon_rain_and_multi_stanza_rhyme_verified(self) -> None:
        p = generate_poem("write a poem about a quiet library in 2 stanzas", stanzas=2, seed=5)
        self.assertEqual(p["stanzas"], 2)
        self.assertTrue(p["rhyme_verified"])
        rendered = "\n".join(p["lines"])  # type: ignore[arg-type]
        self.assertNotIn("clyatt", rendered.casefold())
        self.assertIn("**", rendered)

    def test_compositions_natural_paragraphs_no_repeats_and_capitalized_to(self) -> None:
        async def _go() -> None:
            for prompt in (
                "write a descriptive essay about solar energy",
                "write an argumentative essay about homework",
                "write a narrative essay about my first bicycle",
                "write a formal letter to the principal about library hours",
                "write a diary entry about a rainy Sunday",
            ):
                comp, _ = await build_composition(prompt, kind=self._kind(prompt))
                txt = str(comp["text"])
                q = measure_creative_quality(txt)
                self.assertFalse(q["has_beat_labels"], f"beat label leaked in {prompt}")
                self.assertEqual(q["repeated_sentences"], 0, f"repeated sentence in {prompt}")
                if "principal" in prompt:
                    self.assertIn("The Principal", txt)
                if "first bicycle" in prompt:
                    self.assertIn("my first bicycle", txt.casefold())

        asyncio.run(_go())

    @staticmethod
    def _kind(prompt: str) -> str:
        low = prompt.casefold()
        for k in ("descriptive_essay", "argumentative_essay", "narrative_essay", "formal_letter", "diary_entry"):
            if k.replace("_", " ") in low:
                return k
        return "essay"

    def test_monsoon_rain_poem_routes_to_creative_not_weather(self) -> None:
        async def _go() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                cfg = Config.from_env()
                cache = CacheStore(Path(tmp) / "c.db")
                cache.open()
                sess = SessionStore(Path(tmp) / "s.db")
                sess.open()
                eng = PipelineEngine(cfg, sess, None, cache)
                r = await eng.run(AnswerRequest(session_id="cr1", text="write a poem about monsoon rain"))
                self.assertEqual(r.route_class, "creative")
                self.assertIn("**", r.answer)
                # Maths-tutor model profile forces steps even without "show steps".
                rm = await eng.run(
                    AnswerRequest(session_id="cr2", text="245 + 378", options={"model": "maths-tutor"})
                )
                self.assertEqual(rm.model, "maths-tutor")
                self.assertIn("623", rm.answer)
                self.assertIn("carry", rm.answer.casefold())
                sess.close()
                cache.close()

        asyncio.run(_go())


class TestModelRegistryAndServerAPI(AioHTTPTestCase):
    async def get_application(self):
        self._tmp = tempfile.TemporaryDirectory()
        cfg = Config.from_env(data_dir=Path(self._tmp.name), web_dir=Path("web"))
        self.app_obj = AssistantApp(cfg)
        return self.app_obj.web_app

    async def asyncTearDown(self) -> None:
        await super().asyncTearDown()
        self._tmp.cleanup()

    async def test_models_endpoint_and_model_option_roundtrip(self) -> None:
        self.assertEqual(resolve_model_profile("unknown-id").id, "auto")
        self.assertGreaterEqual(len(list_model_profiles()["models"]), 5)

        r = await self.client.get("/api/models")
        self.assertEqual(r.status, 200)
        data = await r.json()
        ids = {m["id"] for m in data["models"]}
        self.assertTrue({"auto", "creative-lm", "maths-tutor", "strict-verified", "fast-classical", "offline-only"}.issubset(ids))

        r2 = await self.client.post(
            "/answer",
            json={"session_id": "m1", "text": "12 + 34", "options": {"model": "maths-tutor"}},
        )
        self.assertEqual(r2.status, 200)
        d2 = await r2.json()
        self.assertEqual(d2["model"], "maths-tutor")
        self.assertIn("46", d2["answer"])


if __name__ == "__main__":
    unittest.main()
