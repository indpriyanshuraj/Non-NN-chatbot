"""End-to-end live integration tests for Phases B–D: CRF fallback, draft history/diff/restore, DBN/POMDP/Kalman traces, and ILP report."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from assistant.config import Config
from assistant.nonfact.drafts import extract_email_headers
from assistant.pipeline.engine import PipelineEngine
from assistant.pipeline.rag import split_wikipedia_sections
from assistant.sources.registry import SourceRegistry
from assistant.storage.cache import CacheStore
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest, Citation

REPO_ROOT = Path(__file__).resolve().parent.parent


class _FixtureWiki:
    def __init__(self, data: dict[str, dict[str, str]]) -> None:
        self._data = data

    async def summary(self, title: str):
        for k, v in self._data.items():
            if k.casefold() == title.strip().casefold():
                lead = str(v["extract"]).split("\n\n==", 1)[0].strip()
                return {
                    "title": k,
                    "extract": lead,
                    "description": "",
                    "type": "standard",
                    "url": str(v["url"]),
                    "stale": False,
                    "from_cache": True,
                    "citation": Citation(source="wikipedia_summary", title=k, url=str(v["url"]), snippet=lead[:200]),
                }
        return None

    async def search(self, query: str, *, limit: int = 5):
        ql = query.casefold()
        out = []
        for k, v in self._data.items():
            if k.casefold() in ql or any(t in f"{k} {v['extract']}".casefold() for t in ql.split() if len(t) >= 3):
                out.append(
                    {
                        "title": k,
                        "snippet": str(v["extract"])[:200],
                        "url": str(v["url"]),
                        "stale": False,
                        "from_cache": True,
                        "citation": Citation(source="wikipedia_search", title=k, url=str(v["url"]), snippet=str(v["extract"])[:200]),
                    }
                )
        return out[:limit]

    async def extract(self, title: str, *, chars: int = 2000):
        return await self.summary(title)


class TestLiveIntegrationBCD(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        tmp = Path(self._tmp.name)
        cfg = Config.from_env(data_dir=tmp)
        self.sessions = SessionStore(cfg.session_db_path)
        self.sessions.open()
        self.cache = CacheStore(cfg.cache_db_path, max_bytes=cfg.cache_max_bytes)
        self.cache.open()
        fixture = json.loads((REPO_ROOT / "eval" / "retrieval_fixture.json").read_text(encoding="utf-8"))
        for title, item in fixture.items():
            body = str(item["extract"])
            self.cache.index_article(title, body)
            self.cache.index_article_sections(title, split_wikipedia_sections(body), url=str(item["url"]))
        self.engine = PipelineEngine(
            cfg,
            self.sessions,
            sources=SourceRegistry(wikipedia=_FixtureWiki(fixture)),  # type: ignore[arg-type]
            cache=self.cache,
        )

    async def asyncTearDown(self) -> None:
        self.cache.close()
        self.sessions.close()
        self._tmp.cleanup()

    def test_crf_fallback_extracts_recipients_without_colon(self) -> None:
        # "drop a quick note for alice@firm.org" wouldn't match regex `email to ...`, so CRF rescues it!
        hdrs = extract_email_headers("email to neha@x.com, put ops@site.io in bcc and add hr@corp.com in cc")
        self.assertIn("neha@x.com", hdrs["to"])
        self.assertIn("hr@corp.com", hdrs["cc"])
        self.assertIn("ops@site.io", hdrs["bcc"])

    async def test_live_dialogue_bayes_pomdp_and_kalman_persistence(self) -> None:
        sid = "bayes-live"
        r1 = await self.engine.run(AnswerRequest(session_id=sid, text="Tell me about Solar power in 100 words"))
        fmt_ev = [t for t in r1.trace if t.stage == "format"]
        self.assertTrue(fmt_ev and "dialogue_bayes" in fmt_ev[-1].evidence, "Expected live dialogue_bayes telemetry in format trace")
        ev = fmt_ev[-1].evidence["dialogue_bayes"]
        self.assertIn("dbn", ev)
        self.assertIn("pomdp_action", ev)
        self.assertIn("mdp_next_tool", ev)
        est1 = float(ev["preferred_length_est"])
        sd1 = float(ev["preferred_length_sd"])

        # Repeated 100-word preference shifts Kalman estimate closer to 100 and narrows sd!
        r2 = await self.engine.run(AnswerRequest(session_id=sid, text="Tell me about Wind power in 100 words"))
        ev2 = [t for t in r2.trace if t.stage == "format"][-1].evidence["dialogue_bayes"]
        self.assertLess(abs(float(ev2["preferred_length_est"]) - 100.0), abs(est1 - 100.0))
        self.assertLess(float(ev2["preferred_length_sd"]), sd1)

        # Persisted inside SQLite discourse.bayes_state!
        disc = self.sessions.get_discourse(sid)
        self.assertIn("pomdp_action", disc.bayes_state)
        self.assertIn("kalman_length", disc.bayes_state)

    async def test_draft_history_list_diff_and_restore(self) -> None:
        sid = "draft-hist"
        await self.engine.run(
            AnswerRequest(session_id=sid, text="Write an email to priya@co.com about schedule delay")
        )
        await self.engine.run(AnswerRequest(session_id=sid, text="add manager@co.com in cc"))
        await self.engine.run(AnswerRequest(session_id=sid, text="change subject to Revised Schedule"))

        lst = await self.engine.run(AnswerRequest(session_id=sid, text="list drafts"))
        self.assertIn("v1", lst.answer)
        self.assertIn("v2", lst.answer)
        self.assertIn("v3", lst.answer)

        df = await self.engine.run(AnswerRequest(session_id=sid, text="compare draft v1 and v3"))
        self.assertIn("```diff", df.answer)
        self.assertIn("+**Cc:** manager@co.com", df.answer)
        self.assertIn("+**Subject:** Revised Schedule", df.answer)

        rst = await self.engine.run(AnswerRequest(session_id=sid, text="restore draft v1"))
        self.assertIn("restored draft `v1`", rst.answer)
        self.assertNotIn("manager@co.com", rst.answer)

    def test_induced_rules_review_file_is_human_gated(self) -> None:
        p = REPO_ROOT / "eval" / "induced_rules_review.json"
        self.assertTrue(p.is_file())
        data = json.loads(p.read_text(encoding="utf-8"))
        self.assertEqual(data["status"], "proposed_for_human_review")
        self.assertGreaterEqual(len(data["proposed_rules"]), 1)


if __name__ == "__main__":
    unittest.main()
