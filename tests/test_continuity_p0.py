"""Unit & integration tests for Continuity P0 (TurnIR, memory_items, source_detect, wait mode, chips)."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from assistant.config import Config
from assistant.pipeline.engine import PipelineEngine
from assistant.pipeline.source_detect import detect_aspect, detect_input_topology, parse_memory_ops
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest, Attachment, Citation, DiscourseState, TopicFrame


def _make_engine(tmp_dir: str) -> tuple[PipelineEngine, SessionStore]:
    cfg = Config(data_dir=Path(tmp_dir))
    store = SessionStore(cfg.session_db_path)
    store.open()
    engine = PipelineEngine(cfg, store, sources=None, cache=None)
    return engine, store


class TestContinuityP0(unittest.TestCase):
    def test_legacy_session_migration_adds_discourse_and_memory_items(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "sessions.sqlite3"
            conn = sqlite3.connect(str(db))
            conn.execute(
                """
                CREATE TABLE sessions (
                  session_id TEXT PRIMARY KEY,
                  last_entities TEXT NOT NULL DEFAULT '[]',
                  last_intent TEXT NOT NULL DEFAULT '',
                  topic TEXT NOT NULL DEFAULT '[]',
                  profile TEXT NOT NULL DEFAULT '{}',
                  turn_count INTEGER NOT NULL DEFAULT 0,
                  updated_at INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                "INSERT INTO sessions VALUES ('old1', '[]', '', '[]', '{\"name\":\"Riya\"}', 1, 100)"
            )
            conn.commit()
            conn.close()

            store = SessionStore(db)
            store.open()
            try:
                mems = store.list_memories("old1")
                self.assertEqual(len(mems), 1)
                self.assertEqual(mems[0].key, "name")
                self.assertEqual(mems[0].value, "Riya")
                self.assertTrue(mems[0].pinned)
                disc = store.get_discourse("old1")
                self.assertIsNone(disc.pending)
            finally:
                store.close()

    def test_memory_supersede_forget_clear_except_and_turn_scope(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            engine, store = _make_engine(td)
            try:
                sid = "s-mem"

                async def run() -> None:
                    r1 = await engine.run(AnswerRequest(session_id=sid, text="My favorite color is blue"))
                    self.assertIn("blue", r1.answer.casefold())

                    r2 = await engine.run(AnswerRequest(session_id=sid, text="Actually, my favorite color is green"))
                    self.assertIn("blue", r2.answer.casefold())
                    self.assertIn("green", r2.answer.casefold())
                    all_rows = store.list_memories(sid, active_only=False)
                    self.assertEqual(len([m for m in all_rows if m.key == "favorite color"]), 2)
                    active_color = [m for m in all_rows if m.key == "favorite color" and m.active]
                    self.assertEqual(active_color[0].value, "green")
                    self.assertIsNotNone(active_color[0].supersedes)

                    r3 = await engine.run(AnswerRequest(session_id=sid, text="My name is Riya"))
                    self.assertIn("Riya", r3.answer)
                    r4 = await engine.run(AnswerRequest(session_id=sid, text="My hobby is chess"))
                    self.assertIn("chess", r4.answer.casefold())

                    r5 = await engine.run(AnswerRequest(session_id=sid, text="Forget my hobby"))
                    self.assertIn("forgot", r5.answer.casefold())
                    self.assertNotIn("hobby", store.load(sid).profile)

                    r6 = await engine.run(AnswerRequest(session_id=sid, text="Forget everything except my name"))
                    self.assertIn("name", r6.answer.casefold())
                    self.assertEqual(store.load(sid).profile.get("name"), "Riya")
                    self.assertNotIn("favorite color", store.load(sid).profile)

                    r7 = await engine.run(AnswerRequest(session_id=sid, text="For this question assume x = 5, what is x + 7?"))
                    self.assertIn("12", r7.answer)
                    self.assertNotIn("x", store.load(sid).vars)

                asyncio.run(run())
            finally:
                store.close()

    def test_wait_mode_cancel_and_unrelated_override(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            engine, store = _make_engine(td)
            try:
                async def run() -> None:
                    r1 = await engine.run(
                        AnswerRequest(session_id="w1", text="Wait, I'll paste the text in the next message")
                    )
                    self.assertIn("wait", r1.answer.casefold())
                    self.assertTrue(store.get_discourse("w1").pending.waiting_mode)  # type: ignore[union-attr]

                    # Unrelated question does NOT get hijacked into pending slot.
                    r_math = await engine.run(AnswerRequest(session_id="w1", text="what is 12 * 8?"))
                    self.assertIn("96", r_math.answer)
                    self.assertIsNotNone(store.get_discourse("w1").pending)
                    self.assertEqual(store.get_discourse("w1").pending.ttl_turns, 2)  # type: ignore[union-attr]

                    r_cancel = await engine.run(AnswerRequest(session_id="w1", text="cancel"))
                    self.assertIn("cancel", r_cancel.answer.casefold())
                    self.assertIsNone(store.get_discourse("w1").pending)

                    # Standalone hourglass enters wait mode.
                    r_emoji = await engine.run(AnswerRequest(session_id="w2", text="⏳"))
                    self.assertTrue(store.get_discourse("w2").pending.waiting_mode)  # type: ignore[union-attr]
                    self.assertIn("wait", r_emoji.answer.casefold())

                    # Stop symbol cancels.
                    r_stop = await engine.run(AnswerRequest(session_id="w2", text="🛑"))
                    self.assertIsNone(store.get_discourse("w2").pending)
                    self.assertIn("cancel", r_stop.answer.casefold())

                asyncio.run(run())
            finally:
                store.close()

    def test_ask_first_supply_later_and_file_first_ask_later(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            engine, store = _make_engine(td)
            try:
                async def run() -> None:
                    r1 = await engine.run(
                        AnswerRequest(session_id="af1", text="Summarize the text I'm about to send")
                    )
                    self.assertIn("wait", r1.answer.casefold())
                    r2 = await engine.run(
                        AnswerRequest(
                            session_id="af1",
                            text=(
                                "Rain nourishes crops, replenishes groundwater aquifers, and cools hot summer air. "
                                "Intense rainfall can also cause flooding and soil erosion on bare hills."
                            ),
                        )
                    )
                    self.assertIn("rain", r2.answer.casefold())
                    self.assertIsNone(store.get_discourse("af1").pending)
                    self.assertTrue(any(ev.decision == "pending_fulfilled" for ev in r2.trace))

                    # File first with empty prompt, then ask on turn 2.
                    f1 = await engine.run(
                        AnswerRequest(
                            session_id="ff1",
                            text="",
                            attachments=[
                                Attachment(
                                    name="notes.txt",
                                    text="Quantum bits exist in superposition. Entanglement links qubits across distance. Error correction remains difficult.",
                                )
                            ],
                        )
                    )
                    self.assertIn("notes.txt", f1.answer)
                    self.assertIsNotNone(store.get_discourse("ff1").pending)

                    f2 = await engine.run(AnswerRequest(session_id="ff1", text="summarize it"))
                    self.assertIn("notes.txt", f2.answer.casefold())
                    self.assertIn("qubit", f2.answer.casefold())
                    self.assertIsNone(store.get_discourse("ff1").pending)

                asyncio.run(run())
            finally:
                store.close()

    def test_inline_split_and_aspect_extraction(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            engine, store = _make_engine(td)
            try:
                async def run() -> None:
                    r1 = await engine.run(
                        AnswerRequest(
                            session_id="in1",
                            text=(
                                "Find the pros and cons from this:\n"
                                "Remote work saves commuting time and helps employees balance family life. "
                                "However, it can weaken team communication and slow onboarding for new hires."
                            ),
                        )
                    )
                    self.assertIn("pros", r1.answer.casefold())
                    self.assertIn("risks", r1.answer.casefold())
                    self.assertIn("commuting", r1.answer.casefold())

                    r2 = await engine.run(
                        AnswerRequest(
                            session_id="in2",
                            text=(
                                "The printing press spread literacy quickly across Europe in the fifteenth century. "
                                "Books became cheaper and scientific ideas traveled far faster than hand-copied manuscripts.\n\n"
                                "Summarize this"
                            ),
                        )
                    )
                    self.assertIn("printing press", r2.answer.casefold())

                asyncio.run(run())
            finally:
                store.close()

    def test_four_chip_handlers_and_persisted_creative_keys(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            engine, store = _make_engine(td)
            try:
                async def run() -> None:
                    disc = DiscourseState(
                        active_topic=TopicFrame(
                            topic="Solar Bridge",
                            source_title="Solar Bridge",
                            source_url="https://example.org/solar",
                            last_citations=[
                                Citation(
                                    source="wikipedia_extract",
                                    title="Solar Bridge",
                                    url="https://example.org/solar",
                                    snippet="The bridge spans 1200 meters and opened in 1998.",
                                ).to_dict()
                            ],
                            last_artifact={
                                "kind": "factoid",
                                "title": "Solar Bridge",
                                "text_preview": (
                                    "Modern solar bridges utilize numerous panels to generate clean power. "
                                    "This bridge spans 1200 meters and opened in 1998 at a cost of $45 million."
                                ),
                                "turn_id": "t-seed",
                            },
                        )
                    )
                    store.save_discourse("chip1", disc)

                    c1 = await engine.run(AnswerRequest(session_id="chip1", text="Where did you read that?"))
                    self.assertIn("https://example.org/solar", c1.answer)
                    self.assertIn("Solar Bridge", c1.answer)

                    c2 = await engine.run(AnswerRequest(session_id="chip1", text="Explain that more simply"))
                    self.assertIn("In simpler words", c2.answer)
                    self.assertIn("use", c2.answer.casefold())

                    c3 = await engine.run(AnswerRequest(session_id="chip1", text="Explain the numbers"))
                    self.assertIn("1200", c3.answer)
                    self.assertIn("1998", c3.answer)
                    self.assertIn("$45 million", c3.answer)

                    c4 = await engine.run(AnswerRequest(session_id="chip1", text="Walk me through the steps"))
                    self.assertIn("1.", c4.answer)
                    self.assertIn("2.", c4.answer)

                    # Creative keys persist across store reopen.
                    await engine.run(AnswerRequest(session_id="cr1", text="write a short story about rain"))
                    keys_before = store.get_discourse("cr1").recent_creative_keys
                    self.assertTrue(keys_before)
                    store.close()
                    store.open()
                    keys_after = store.get_discourse("cr1").recent_creative_keys
                    self.assertEqual(keys_before, keys_after)

                asyncio.run(run())
            finally:
                store.close()

    def test_continuity_eval_jsonl_schema_and_core_dialogues(self) -> None:
        eval_path = Path(__file__).resolve().parent.parent / "eval" / "continuity_dialogue.jsonl"
        rows = [json.loads(line) for line in eval_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertGreaterEqual(len(rows), 40)

        with tempfile.TemporaryDirectory() as td:
            engine, store = _make_engine(td)
            try:
                async def run() -> tuple[int, int, list[str]]:
                    passed = 0
                    total = 0
                    failures: list[str] = []
                    for row in rows:
                        sid = f"eval-{row['id']}"
                        for t_idx, turn in enumerate(row["turns"]):
                            if "expect_aspect" in turn:
                                asp = detect_aspect(turn["user"], store.get_discourse(sid))
                                total += 1
                                if asp.primary == turn["expect_aspect"]:
                                    passed += 1
                                else:
                                    failures.append(f"{row['id']}#{t_idx}: aspect {asp.primary} != {turn['expect_aspect']}")
                                continue
                            if "expect_topology" in turn:
                                persisted = {f["name"] for f in store.list_files(sid)}
                                sd = detect_input_topology(
                                    turn["user"],
                                    attachments=[],
                                    session=store.load(sid),
                                    discourse=store.get_discourse(sid),
                                    persisted_file_names=persisted,
                                )
                                total += 1
                                if sd.input_topology == turn["expect_topology"]:
                                    passed += 1
                                else:
                                    failures.append(f"{row['id']}#{t_idx}: topo {sd.input_topology} != {turn['expect_topology']}")
                                continue

                            atts = [
                                Attachment(name=a["name"], text=a["text"])
                                for a in (turn.get("attachments") or [])
                            ]
                            resp = await engine.run(
                                AnswerRequest(session_id=sid, text=turn["user"], attachments=atts)
                            )
                            total += 1
                            ok = True
                            low = resp.answer.casefold()
                            if "expect_decision" in turn:
                                ok = ok and any(ev.decision == turn["expect_decision"] for ev in resp.trace)
                            for needle in turn.get("expect_contains") or []:
                                ok = ok and (needle.casefold() in low)
                            for bad in turn.get("expect_not_contains") or []:
                                ok = ok and (bad.casefold() not in low)
                            for lbl in turn.get("expect_no_labels") or []:
                                ok = ok and (lbl.casefold() not in low)
                            if ok:
                                passed += 1
                            else:
                                failures.append(f"{row['id']}#{t_idx}: q={turn['user']!r} a={resp.answer[:160]!r}")
                    return passed, total, failures

                passed, total, failures = asyncio.run(run())
                ratio = passed / max(1, total)
                self.assertGreaterEqual(ratio, 0.90, f"Continuity eval {passed}/{total} failed:\n" + "\n".join(failures))
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
