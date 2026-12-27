"""Tests for safe AST evaluator, ICSE Class 3 maths, multi-turn vars, custom methods & memory."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from assistant.config import Config
from assistant.pipeline.engine import PipelineEngine
from assistant.storage.cache import CacheStore
from assistant.storage.session import SessionStore
from assistant.tools.icse_math import parse_method_prefs, render_math_response
from assistant.tools.maths import solve_maths
from assistant.tools.safe_expr import safe_eval
from assistant.types import AnswerRequest

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestSafeExprEvaluator(unittest.TestCase):
    def test_unary_binary_ternary_comparisons_and_bool(self) -> None:
        self.assertEqual(safe_eval("-(-5) + +3").value, 8)
        self.assertEqual(safe_eval("~5").value, -6)
        self.assertEqual(safe_eval("17 // 5").value, 3)
        self.assertEqual(safe_eval("17 % 5").value, 2)
        self.assertEqual(safe_eval("2 ^ 5").value, 32)
        self.assertEqual(safe_eval("5!").value, 120)
        self.assertEqual(safe_eval("10 if 5 > 3 else 20").value, 10)
        self.assertEqual(safe_eval("5 < 3 ? 10 : 20").value, 20)
        self.assertEqual(safe_eval("3 < 5 < 10").value, True)
        self.assertEqual(safe_eval("3 < 10 < 5").value, False)
        self.assertEqual(safe_eval("not False and (4 > 2)").value, True)
        self.assertEqual(safe_eval("2a + 5", variables={"a": "10"}).value, 25)
        self.assertEqual(safe_eval("a == 10", variables={"a": "10"}).value, True)
        self.assertEqual(safe_eval("a != 5", variables={"a": "10"}).value, True)

    def test_short_circuit_and_security_rejections(self) -> None:
        self.assertEqual(safe_eval("5 > 3 ? 10 : 1/0").value, 10)
        self.assertEqual(safe_eval("False and (1/0 > 0)").value, False)
        self.assertEqual(safe_eval("True or (1/0 > 0)").value, True)
        self.assertFalse(safe_eval("1 / 0").ok)
        self.assertFalse(safe_eval("__import__('os').system('echo hi')").ok)
        self.assertFalse(safe_eval("(1).__class__.__bases__").ok)
        self.assertFalse(safe_eval("2 ^ 999999").ok)
        self.assertFalse(safe_eval("1 << 1000").ok)
        self.assertFalse(safe_eval("factorial(200) ^ 200").ok)
        self.assertFalse(safe_eval("open('/etc/passwd')").ok)


class TestCustomMethods(unittest.TestCase):
    def test_method_prefs_and_rendering(self) -> None:
        p_none = parse_method_prefs("add 245 and 378 only answer")
        self.assertEqual(p_none.show_steps, "none")
        self.assertEqual(render_math_response("623", ["step 1"], p_none), "623")

        p_col = parse_method_prefs("add 245 and 378 using column method")
        self.assertEqual(p_col.method, "column")
        self.assertEqual(p_col.show_steps, "full")

        p_opt = parse_method_prefs("245 + 378", {"show_steps": True, "method": "check"})
        self.assertEqual(p_opt.method, "check")
        self.assertEqual(p_opt.show_steps, "full")

        res = solve_maths("add 245 and 378 with check")
        self.assertTrue(res.ok)
        self.assertIn("623", res.formatted)
        self.assertIn("Check", res.formatted)

        res_opt = solve_maths("multiply 14 by 6", options={"show_steps": False})
        self.assertIn("84", res_opt.formatted)
        self.assertNotIn("Method", res_opt.formatted)

        res_mental = solve_maths("subtract 15 from 42 using mental method")
        self.assertIn("27", res_mental.formatted)
        self.assertIn("Round", res_mental.formatted)


class TestSessionVarsMigrationAndPersistence(unittest.TestCase):
    def test_vars_persist_across_reopen_and_legacy_migration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "legacy.db"
            # Create a legacy sessions table lacking the `vars` column.
            conn = sqlite3.connect(str(db_path))
            conn.execute(
                """
                CREATE TABLE sessions (
                    session_id    TEXT PRIMARY KEY,
                    last_entities TEXT NOT NULL DEFAULT '[]',
                    last_intent   TEXT NOT NULL DEFAULT '',
                    topic         TEXT NOT NULL DEFAULT '[]',
                    profile       TEXT NOT NULL DEFAULT '{}',
                    turn_count    INTEGER NOT NULL DEFAULT 0,
                    updated_at    INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                "INSERT INTO sessions (session_id, updated_at) VALUES (?, ?)",
                ("leg1", 1),
            )
            conn.commit()
            conn.close()

            store = SessionStore(db_path)
            store.open()
            s = store.load("leg1")
            self.assertEqual(s.vars, {})
            store.set_var("leg1", "a", "190")
            store.set_var("leg1", "b", "380")
            store.close()

            store2 = SessionStore(db_path)
            store2.open()
            s2 = store2.load("leg1")
            self.assertEqual(s2.vars, {"a": "190", "b": "380"})
            store2.delete_var("leg1", "a")
            self.assertEqual(store2.load("leg1").vars, {"b": "380"})
            store2.clear_vars("leg1")
            self.assertEqual(store2.load("leg1").vars, {})
            store2.close()


class TestICSEClass3BenchmarkAndPipeline(unittest.TestCase):
    def _run_batch(self, pairs: list[tuple[str, str]]) -> list[tuple[str, str]]:
        async def _go() -> list[tuple[str, str]]:
            with tempfile.TemporaryDirectory() as tmp:
                cfg = Config.from_env()
                cache = CacheStore(Path(tmp) / "cache.db")
                cache.open()
                sessions = SessionStore(Path(tmp) / "sessions.db")
                sessions.open()
                engine = PipelineEngine(cfg, sessions, None, cache)
                out: list[tuple[str, str]] = []
                for sid, q in pairs:
                    resp = await engine.run(AnswerRequest(text=q, session_id=sid))
                    out.append((resp.route_class, resp.answer))
                sessions.close()
                cache.close()
                return out

        return asyncio.run(_go())

    def test_full_icse_class3_benchmark_100_percent(self) -> None:
        rows = [
            json.loads(line)
            for line in (REPO_ROOT / "eval" / "icse_class3_maths.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        results = self._run_batch([(r["session"], r["q"]) for r in rows])
        failures: list[str] = []
        for row, (route_cls, ans) in zip(rows, results):
            ok = row["expect"].lower() in ans.lower()
            if row.get("expect_extra") and row["expect_extra"].lower() not in ans.lower():
                ok = False
            if row.get("forbid") and row["forbid"].lower() in ans.lower():
                ok = False
            if not ok:
                failures.append(f"{row['topic']} | {row['q']!r} [{route_cls}] -> {ans[:160]!r}")
        self.assertEqual(failures, [], f"ICSE benchmark failures ({len(failures)}/{len(rows)}):\n" + "\n".join(failures))

    def test_harder_word_problems_units_money_and_followups(self) -> None:
        cases = [
            ("h1", "How many minutes are there in 3 hours?", "180"),
            ("h1", "How many days are there in 5 weeks?", "35"),
            ("h1", "Riya has 35 stickers. She gives 12 to Sam and gets 8 more. How many stickers does she have now?", "31"),
            ("h1", "There are 8 rows with 6 chairs in each row. How many chairs are there?", "48"),
            ("h1", "A shopkeeper had 250 mangoes. He sold 135 mangoes. How many mangoes are left?", "115"),
            ("h1", "4 m 25 cm in cm", "425"),
            ("h1", "3 km to m", "3000"),
            ("h1", "2 rupees 50 paise to paise", "250"),
            ("h1", "Add ₹12.50 and ₹7.75", "20.25"),
            ("h1", "Subtract ₹15.25 from ₹50", "34.75"),
            ("h1", "Half of 18", "9"),
            ("h1", "Quarter of 20", "5"),
            ("h1", "Double of 14", "28"),
            ("h1", "standard form of 3000 + 400 + 5", "3405"),
            ("h1", "duration between 9:30 AM and 12:15 PM", "2"),
            ("h1", "table of 7", "70"),
            ("h1", "perimeter of a rectangle 8 by 5", "26"),
            ("h1", "area of a square with side 6", "36"),
            ("h1", "add 1/4 and 2/4", "3/4"),
            ("h1", "subtract 1/3 from 5/6", "1/2"),
            ("h1", "48 pencils shared equally among 6 students", "8"),
            ("h1", "I have 12 books, my friend gave me 5 more, how many do I have now?", "17"),
            ("h1", "difference between 42 and 15", "27"),
            ("h1", "20, 17, 14, ?", "11"),
            ("h2", "if a = 10", "10"),
            ("h2", "what is a?", "10"),
            ("h2", "a == 10", "True"),
            ("h2", "a != 5", "True"),
            ("h2", "2a + 5", "25"),
            ("h2", "add 7 to it", "32"),
            ("h2", "subtract 2 from it", "30"),
            ("h2", "multiply it by 3", "90"),
            ("h2", "divide it by 4", "22.5"),
            ("h2", "forget a", "Removed variable"),
            ("h2", "clear variables", "Cleared"),
            ("h3", "my favorite color is blue", "blue"),
            ("h3", "what is my favorite color?", "blue"),
            ("h3", "remember that exam date is Monday", "Monday"),
        ]
        results = self._run_batch([(sid, q) for sid, q, _ in cases])
        for (_, q, exp), (route_cls, ans) in zip(cases, results):
            self.assertIn(exp.lower(), ans.lower(), f"{q!r} [{route_cls}] -> {ans!r}")

    def test_non_math_queries_not_hijacked(self) -> None:
        cases = [
            ("n1", "Who is the president?", "factoid"),
            ("n1", "What is the capital of Gujarat?", "factoid"),
            ("n1", "difference between Python and Java", "comparison"),
            ("n1", "__import__('os').system('echo hi')", "unknown"),
        ]
        results = self._run_batch([(sid, q) for sid, q, _ in cases])
        for (_, q, exp_route), (route_cls, _ans) in zip(cases, results):
            self.assertEqual(route_cls, exp_route, f"{q!r} routed to {route_cls}")


if __name__ == "__main__":
    unittest.main()
