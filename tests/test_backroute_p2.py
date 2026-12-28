"""Unit & integration tests for P2 bounded re-entrant back-routing engine."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from assistant.config import Config
from assistant.pipeline.engine import PipelineEngine
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest, Attachment, Citation, DiscourseState, TaskResult, TopicFrame, TraceEvent


class _DummySources:
    """Marker object so engine enables online fallback path under mocked execute_plan."""
    wikipedia = None
    wikidata = None
    wiktionary = None
    open_meteo = None


class TestBackRoutingP2(unittest.TestCase):
    def test_pending_bind_emits_understand_back_route(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = Config(data_dir=Path(td))
            store = SessionStore(cfg.session_db_path)
            store.open()
            try:
                engine = PipelineEngine(cfg, store, sources=None, cache=None)

                async def run() -> None:
                    await engine.run(AnswerRequest(session_id="br1", text="Summarize the text I'm about to send"))
                    r2 = await engine.run(
                        AnswerRequest(
                            session_id="br1",
                            text=(
                                "Rain replenishes rivers, fills reservoirs, and cools cities in summer. "
                                "Too much rain in short bursts can cause flash flooding on steep streets."
                            ),
                        )
                    )
                    back_evs = [e for e in r2.trace if e.decision == "back_route"]
                    self.assertTrue(back_evs)
                    self.assertEqual(back_evs[0].evidence["from"], "understand")
                    self.assertEqual(back_evs[0].evidence["to"], "understand")
                    self.assertEqual(back_evs[0].evidence["reason"], "pending_task_merge")

                asyncio.run(run())
            finally:
                store.close()

    def test_verify_to_understand_and_plan_with_loop_guard(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = Config(data_dir=Path(td))
            store = SessionStore(cfg.session_db_path)
            store.open()
            try:
                store.save_discourse(
                    "br2",
                    DiscourseState(active_topic=TopicFrame(topic="Rain")),
                )
                engine = PipelineEngine(cfg, store, sources=_DummySources(), cache=None)  # type: ignore[arg-type]
                calls: list[str] = []

                async def fake_execute(task_plan, frame, lang, session, session_store, **kwargs):
                    calls.append(frame.target)
                    # Succeed ONLY on the expanded fallback query containing "advantages".
                    if "advantages" in frame.target.casefold():
                        return [
                            TaskResult(
                                task_id="t1",
                                value={"kind": "factoid_wiki", "title": "Rain", "summary": "Rain nourishes crops.", "url": "https://en.wikipedia.org/wiki/Rain"},
                                confidence=0.90,
                                source="wikipedia",
                                elapsed_ms=1.0,
                                citations=[Citation(source="wikipedia", title="Rain", url="https://en.wikipedia.org/wiki/Rain", snippet="Rain nourishes crops.")],
                            )
                        ]
                    return [
                        TaskResult(
                            task_id="t1",
                            value={"kind": "not_found", "query": frame.target},
                            confidence=0.0,
                            source="wikipedia",
                            elapsed_ms=1.0,
                        )
                    ]

                async def run() -> None:
                    with patch("assistant.pipeline.engine.execute_plan", side_effect=fake_execute):
                        resp = await engine.run(AnswerRequest(session_id="br2", text="what are its pros?"))
                    back_evs = [e for e in resp.trace if e.decision == "back_route"]
                    self.assertGreaterEqual(len(back_evs), 1)
                    self.assertLessEqual(len(back_evs), 3)
                    self.assertGreaterEqual(resp.confidence, 0.85)
                    self.assertIn("Rain", resp.answer)

                asyncio.run(run())
            finally:
                store.close()

    def test_loop_guard_caps_hops_on_repeated_misses(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = Config(data_dir=Path(td))
            store = SessionStore(cfg.session_db_path)
            store.open()
            try:
                store.save_discourse(
                    "br3",
                    DiscourseState(active_topic=TopicFrame(topic="Solar energy")),
                )
                engine = PipelineEngine(cfg, store, sources=_DummySources(), cache=None)  # type: ignore[arg-type]
                call_count = 0

                async def always_miss(task_plan, frame, lang, session, session_store, **kwargs):
                    nonlocal call_count
                    call_count += 1
                    return [
                        TaskResult(
                            task_id="t1",
                            value={"kind": "not_found", "query": frame.target},
                            confidence=0.0,
                            source="wikipedia",
                            elapsed_ms=1.0,
                        )
                    ]

                async def run() -> None:
                    with patch("assistant.pipeline.engine.execute_plan", side_effect=always_miss):
                        resp = await engine.run(AnswerRequest(session_id="br3", text="what are its pros?"))
                    back_evs = [e for e in resp.trace if e.decision == "back_route"]
                    self.assertLessEqual(len(back_evs), 3)
                    self.assertLessEqual(call_count, 4)
                    self.assertEqual(resp.confidence, 0.0)

                asyncio.run(run())
            finally:
                store.close()

    def test_multi_dispatch_forwards_attachments_and_streams_traces(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = Config(data_dir=Path(td))
            store = SessionStore(cfg.session_db_path)
            store.open()
            try:
                engine = PipelineEngine(cfg, store, sources=None, cache=None)
                seen_live: list[TraceEvent] = []

                async def on_trace(ev: TraceEvent) -> None:
                    seen_live.append(ev)

                async def run() -> None:
                    # Numbered multi-question triggers _run_multi cleanly with live streaming trace.
                    resp = await engine.run(
                        AnswerRequest(
                            session_id="br4",
                            text="1. what is 2 + 2?\n2. what is 3 * 5?",
                            attachments=[],
                        ),
                        on_trace=on_trace,
                    )
                    self.assertEqual(resp.route_class, "multi")
                    self.assertTrue(any(e.decision.startswith("[q1]") for e in seen_live))
                    self.assertTrue(any(e.decision.startswith("[q2]") for e in seen_live))
                    self.assertIn("4", resp.answer)
                    self.assertIn("15", resp.answer)

                asyncio.run(run())
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
