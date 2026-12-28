"""Regression tests grounded in real chat-history failures (my7ro3jnd9y2xrt & query_log)."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from assistant.config import Config
from assistant.pipeline.engine import PipelineEngine
from assistant.pipeline.suggestions import build_suggestions
from assistant.storage.cache import CacheStore
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest, Citation, DiscourseState, TaskResult, TopicFrame


class _DummySources:
    wikipedia = None
    wikidata = None
    wiktionary = None
    open_meteo = None


class TestChatHistoryOptimizations(unittest.TestCase):
    def test_suggestions_reject_garbage_subjects_and_repeated_bigrams(self) -> None:
        # Must NOT emit "you read", "more about more about he", email, emoji, or "[referring to".
        s1 = build_suggestions(
            question="Where did you read that?",
            answer="Source: JSON file format.",
            route_class="factoid",
            citations=[Citation(source="wiki", title="JSON — History", url="https://example.org", snippet="...")],
        )
        self.assertIn("Tell me more about JSON", s1)
        self.assertFalse(any("of you read" in s.casefold() for s in s1), s1)

        s2 = build_suggestions(
            question="tell me more about more about he",
            answer="Details.",
            route_class="factoid",
        )
        self.assertFalse(any("more about more about" in s.casefold() for s in s2), s2)
        self.assertFalse(any("about he" in s.casefold() for s in s2), s2)

        s3 = build_suggestions(
            question="hello alice@gmail.com 👋🏻",
            answer="Hello!",
            route_class="social",
        )
        self.assertFalse(any("alice@" in s.casefold() for s in s3), s3)
        self.assertFalse(any("👋" in s for s in s3), s3)

        s4 = build_suggestions(
            question="What is Atomic mass of hydrogen ?",
            answer="Atomic mass is measured by scientists and physicists using daltons.",
            route_class="factoid",
            citations=[Citation(source="wiki", title="Atomic mass", url="https://example.org", snippet="...")],
        )
        self.assertFalse(any("what else did atomic mass do" in s.casefold() for s in s4), s4)

    def test_real_chat_bugs_fixed_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = Config(data_dir=Path(td))
            cache = CacheStore(cfg.cache_db_path)
            cache.open()
            store = SessionStore(cfg.session_db_path)
            store.open()
            try:
                engine = PipelineEngine(cfg, store, sources=None, cache=cache)

                async def run() -> None:
                    # 1. Apple word problem must hit maths -> 1 (NEVER Apple Inc. Wikipedia!).
                    r_apple = await engine.run(
                        AnswerRequest(session_id="ch1", text="If there are 2 apple and I gave 1 to other, how much apple are left?")
                    )
                    self.assertEqual(r_apple.route_class, "computation")
                    self.assertIn("1", r_apple.answer)
                    self.assertNotIn("microsoft", r_apple.answer.casefold())

                    # 2. "Give ratio of 5 and 10" must simplify to 1 : 2.
                    r_ratio = await engine.run(
                        AnswerRequest(session_id="ch1", text="Give ratio of 5 and 10")
                    )
                    self.assertEqual(r_ratio.route_class, "computation")
                    self.assertIn("1 : 2", r_ratio.answer)

                    # 3. "hello alice@gmail.com" must greet, NEVER pull SMTP Wikipedia.
                    r_hi = await engine.run(
                        AnswerRequest(session_id="ch1", text="hello alice@gmail.com")
                    )
                    self.assertEqual(r_hi.route_class, "social")
                    self.assertNotIn("smtp", r_hi.answer.casefold())

                    # 4. Explain the numbers must NOT double-dash "- **2** — - ".
                    store.save_discourse(
                        "ch2",
                        DiscourseState(
                            active_topic=TopicFrame(
                                topic="Atomic mass",
                                last_artifact={
                                    "kind": "reasoning",
                                    "title": "Atomic mass",
                                    "text_preview": "- The atomic mass of carbon is 12 daltons.\n- Mass defect is 2 units.",
                                },
                            )
                        ),
                    )
                    r_nums = await engine.run(AnswerRequest(session_id="ch2", text="Explain the numbers"))
                    self.assertNotIn("— - ", r_nums.answer)

                asyncio.run(run())
            finally:
                store.close()
                cache.close()

    def test_backroute_does_not_overwrite_explicit_minecraft_with_active_topic(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = Config(data_dir=Path(td))
            store = SessionStore(cfg.session_db_path)
            store.open()
            try:
                store.save_discourse("mc", DiscourseState(active_topic=TopicFrame(topic="Data access object")))
                engine = PipelineEngine(cfg, store, sources=_DummySources(), cache=None)  # type: ignore[arg-type]
                seen_targets: list[str] = []

                async def fake_exec(tp, fr, *a, **kw):
                    seen_targets.append(fr.target)
                    return [
                        TaskResult(
                            task_id="t1",
                            value={"kind": "not_found", "query": fr.target},
                            confidence=0.0,
                            source="wikipedia",
                            elapsed_ms=1.0,
                        )
                    ]

                async def run() -> None:
                    with patch("assistant.pipeline.engine.execute_plan", side_effect=fake_exec):
                        await engine.run(AnswerRequest(session_id="mc", text="Tell advantage of Minecraft"))
                    self.assertFalse(
                        any("data access object" in t.casefold() for t in seen_targets),
                        f"Overwrote Minecraft with old topic: {seen_targets}",
                    )
                    self.assertTrue(any("minecraft" in t.casefold() for t in seen_targets), seen_targets)

                asyncio.run(run())
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
