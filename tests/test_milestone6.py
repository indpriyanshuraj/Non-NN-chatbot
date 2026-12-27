"""Tests for Milestone 6 adaptation, length control, chat-history fixes, and sticky composer CSS."""

from __future__ import annotations

import asyncio
import io
import json
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from assistant.cli import main as cli_main
from assistant.config import Config
from assistant.nlp.length_control import cap_text_words, compute_length_spec
from assistant.nlp.slots import split_multi_questions
from assistant.pipeline.engine import PipelineEngine
from assistant.pipeline.language import identify_language_and_script
from assistant.pipeline.ranker import rank_multi_sentences
from assistant.sources.registry import SourceRegistry
from assistant.storage.cache import CacheStore, make_cache_key
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest, Attachment, Citation


class _FakeWiki:
    def __init__(self, summary_extract: str, full_extract: str, title: str = "Java (programming language)") -> None:
        self._summary = summary_extract
        self._extract = full_extract
        self._title = title
        self.extract_calls: list[int] = []
        self.summary_calls = 0
        self.summary_titles: list[str] = []

    async def summary(self, title: str) -> dict:
        self.summary_calls += 1
        self.summary_titles.append(title)
        return {
            "type": "standard",
            "title": self._title,
            "description": "Programming language",
            "extract": self._summary,
            "stale": False,
            "citation": Citation(
                source="wikipedia",
                title=self._title,
                url="https://en.wikipedia.org/wiki/Java_(programming_language)",
                snippet=self._summary[:180],
            ),
        }

    async def extract(self, title: str, chars: int = 4000) -> dict:
        self.extract_calls.append(chars)
        return {
            "title": self._title,
            "extract": self._extract,
            "stale": False,
        }

    async def search(self, query: str, limit: int = 3) -> list[dict]:
        return []


class TestLengthControl(unittest.TestCase):
    def test_compulsory_typo_and_strict_variants(self) -> None:
        s1 = compute_length_spec("Summarize this cunolosry 60 words")
        self.assertEqual(s1.mode, "compulsory")
        self.assertEqual(s1.whole_max_words, 60)

        s2 = compute_length_spec("Explain Java within 80 words")
        self.assertEqual(s2.mode, "compulsory")
        self.assertEqual(s2.whole_max_words, 80)

        s3 = compute_length_spec("Summarize @a.md @b.md max 100 words 40 words per file", num_sections=2)
        self.assertEqual(s3.mode, "compulsory")
        self.assertEqual(s3.whole_max_words, 100)
        self.assertEqual(s3.section_max_words, 40)

    def test_approx_and_auto_scaling(self) -> None:
        s_approx = compute_length_spec("Tell me about Python in about 100 words")
        self.assertEqual(s_approx.mode, "approx")
        self.assertEqual(s_approx.whole_max_words, 120)
        self.assertEqual(s_approx.approx_band_words, (80, 120))

        s_in = compute_length_spec("Summarize it in 50 words")
        self.assertEqual(s_in.mode, "approx")
        self.assertEqual(s_in.approx_band_words, (40, 60))

        s_small = compute_length_spec("Summarize", source_words=100)
        s_large = compute_length_spec("Summarize", source_words=2000)
        self.assertEqual(s_small.mode, "auto")
        self.assertEqual(s_large.mode, "auto")
        self.assertGreater(s_large.whole_max_words, s_small.whole_max_words)

    def test_options_override_and_cap_text_words(self) -> None:
        spec = compute_length_spec(
            "What is Java?",
            options={"max_words": 70, "section_words": 35, "length_mode": "compulsory"},
            num_sections=2,
        )
        self.assertEqual(spec.mode, "compulsory")
        self.assertEqual(spec.whole_max_words, 70)
        self.assertEqual(spec.section_max_words, 35)

        text = "One two three four five six seven eight nine ten. Eleven twelve thirteen fourteen fifteen."
        self.assertLessEqual(len(cap_text_words(text, 6, hard=True).split()), 6)
        snapped = cap_text_words(text, 12, hard=False)
        self.assertTrue(snapped.endswith("ten."))


class TestChatHistoryRegressions(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)
        self.cfg = Config.from_env(data_dir=self.data_dir)
        self.cache = CacheStore(self.cfg.cache_db_path, max_bytes=self.cfg.cache_max_bytes)
        self.sessions = SessionStore(self.cfg.session_db_path, max_turns=20)
        self.cache.open()
        self.sessions.open()

    def tearDown(self) -> None:
        self.sessions.close()
        self.cache.close()
        self._tmp.cleanup()

    def _run(self, engine: PipelineEngine, req: AnswerRequest):
        return asyncio.run(engine.run(req))

    def test_local_datetime_verified(self) -> None:
        engine = PipelineEngine(self.cfg, self.sessions, sources=SourceRegistry(), cache=self.cache)
        resp = self._run(engine, AnswerRequest(session_id="s1", text="What is today date and time"))
        self.assertEqual(resp.route_class, "live_data")
        self.assertIn("Today's local date is", resp.answer)
        verify_ev = next(ev for ev in resp.trace if ev.stage == "verify")
        self.assertEqual(verify_ev.decision, "pass")
        self.assertIn("local_clock_verified", verify_ev.evidence["reasons"])

    def test_git_main_not_hindi_and_inline_summary(self) -> None:
        msg = "echo '# Demo' >> README.md && git add README.md && git commit -m 'init' && git push -u origin main   summarize"
        lang = identify_language_and_script(msg)
        self.assertNotEqual(lang.language, "hi")

        engine = PipelineEngine(self.cfg, self.sessions, sources=SourceRegistry(), cache=self.cache)
        resp = self._run(engine, AnswerRequest(session_id="s2", text=msg))
        self.assertEqual(resp.route_class, "memory")
        self.assertIn("summary · auto", resp.answer)

    def test_multiline_pasted_prose_not_split_and_auto_summarized(self) -> None:
        pasted = (
            "Project notes for the upcoming release cycle.\n"
            "First, review the cache eviction rules; ensure expired rows leave first.\n"
            "Second, verify the HTTP rate limits; keep concurrency under three requests.\n"
            "Third, document the new length controls for approximate and compulsory caps across files.\n"
            "Finally, check startup memory usage on Android Termux before committing any binary model artifacts to the repository."
        )
        self.assertEqual(split_multi_questions(pasted), [pasted])
        engine = PipelineEngine(self.cfg, self.sessions, sources=SourceRegistry(), cache=self.cache)
        resp = self._run(engine, AnswerRequest(session_id="s3", text=pasted))
        self.assertEqual(resp.route_class, "memory")
        self.assertIn("auto-detected pasted text", resp.answer)

    def test_summarize_last_with_length_modifier(self) -> None:
        engine = PipelineEngine(self.cfg, self.sessions, sources=SourceRegistry(), cache=self.cache)
        long_text = (
            "Summarize: Classical natural language processing uses statistical models, dictionaries, and symbolic rules. "
            "It avoids neural networks entirely and stays lightweight on mobile hardware. "
            "Caching with SQLite FTS5 keeps repeated lookups fast and offline friendly. "
            "Every response passes through explicit verification gates before it is returned to the user."
        )
        r1 = self._run(engine, AnswerRequest(session_id="s4", text=long_text))
        self.assertIn("summary ·", r1.answer)
        r2 = self._run(engine, AnswerRequest(session_id="s4", text="Summarize what you summarized in 25 words"))
        self.assertEqual(r2.route_class, "memory")
        self.assertIn("summary · approx", r2.answer)
        self.assertNotIn("*(summary · auto", r2.answer.split("\n\n")[0])

    def test_html_attachment_strips_css_and_respects_compulsory_caps(self) -> None:
        html_doc = (
            "<html><head><style>:root { --accent-bg: #123456; color: white; }\n"
            "body { margin: 0; }</style><script>const x = 1;</script></head>"
            "<body><h1>Issue Form Studio</h1>"
            "<p>Issue Form Studio helps maintainers author structured GitHub issue templates quickly in the browser.</p>"
            "<p>It validates field types, labels, and dropdown options locally without needing any server roundtrip.</p>"
            "<p>Users can preview generated YAML output and export clean files ready for commit.</p></body></html>"
        )
        txt_doc = (
            "Second file describes deployment steps for static pages. "
            "Copy the generated assets into the docs folder and push to main branch. "
            "Verify keyboard navigation and dark mode contrast before announcing release."
        )
        atts = [
            Attachment(name="studio.html", mime="text/html", size=len(html_doc), text=html_doc),
            Attachment(name="deploy.txt", mime="text/plain", size=len(txt_doc), text=txt_doc),
        ]
        engine = PipelineEngine(self.cfg, self.sessions, sources=SourceRegistry(), cache=self.cache)
        resp = self._run(
            engine,
            AnswerRequest(
                session_id="s5",
                text="Summarize @studio.html @deploy.txt compulsory 36 words 18 words per file",
                attachments=atts,
            ),
        )
        self.assertNotIn("--accent-bg", resp.answer)
        self.assertNotIn("const x = 1", resp.answer)
        self.assertIn("limit: compulsory · whole ≤36w, per-section ≤18w", resp.answer)
        # Ensure footer wasn't chopped off by stage 9.
        self.assertTrue(resp.answer.endswith(")*"))

    def test_wiki_multi_sentence_extract_and_procedural(self) -> None:
        short_sum = "Java is a high-level programming language."
        full_ext = (
            "This article is about the programming language. "
            "Java is a high-level, class-based, object-oriented programming language designed to have as few implementation dependencies as possible. "
            "It lets developers write once and run anywhere on platforms supporting the Java Virtual Machine. "
            "Java was originally developed by James Gosling at Sun Microsystems and released in 1995. "
            "Its syntax is familiar to programmers experienced with C and C++."
        )
        wiki = _FakeWiki(short_sum, full_ext)
        engine = PipelineEngine(self.cfg, self.sessions, sources=SourceRegistry(wikipedia=wiki), cache=self.cache)

        r1 = self._run(engine, AnswerRequest(session_id="s6", text="What is Java?"))
        self.assertEqual(wiki.extract_calls, [5000])
        self.assertNotIn("This article is about", r1.answer)
        self.assertIn("James Gosling", r1.answer)
        self.assertGreater(len(r1.answer.split()), 25)

        r2 = self._run(engine, AnswerRequest(session_id="s6", text="What is Java? in detail"))
        self.assertEqual(wiki.extract_calls[-1], 8000)
        self.assertEqual(wiki.summary_titles[-1], "Java")
        self.assertIn("Java Virtual Machine", r2.answer)

        # options.max_words enforced end-to-end on factoid
        r3 = self._run(
            engine,
            AnswerRequest(
                session_id="s6",
                text="What is Java?",
                options={"max_words": 20, "length_mode": "compulsory"},
            ),
        )
        self.assertLessEqual(len(r3.answer.split()), 20)

        # procedural routes to Wikipedia instead of not_wired
        r4 = self._run(engine, AnswerRequest(session_id="s6", text="How to do programming in Java"))
        self.assertEqual(r4.route_class, "procedural")
        self.assertGreaterEqual(r4.confidence, 0.8)
        self.assertNotIn("not wired", r4.answer.casefold())

    def test_rank_multi_sentences_skips_stubs(self) -> None:
        passage = (
            "This article is about the planet. For other uses, see Mars (disambiguation). "
            "Mars is the fourth planet from the Sun in the Solar System. "
            "It has a thin atmosphere composed primarily of carbon dioxide. "
            "Its reddish surface appearance comes from iron oxide dust."
        )
        out, _evals, _flagged = rank_multi_sentences("What is Mars?", passage, target_sentences=3, max_words=80)
        self.assertNotIn("This article is about", out)
        self.assertIn("fourth planet", out)
        self.assertIn("carbon dioxide", out)


class TestMilestone6Adaptation(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name)
        self.now = time.time()
        self.cfg = Config.from_env(data_dir=self.data_dir)
        self.cache = CacheStore(
            self.cfg.cache_db_path, max_bytes=self.cfg.cache_max_bytes, clock=lambda: self.now
        )
        self.sessions = SessionStore(self.cfg.session_db_path, max_turns=20)
        self.cache.open()
        self.sessions.open()

    def tearDown(self) -> None:
        self.sessions.close()
        self.cache.close()
        self._tmp.cleanup()

    def test_case_base_reuse_and_query_log(self) -> None:
        wiki = _FakeWiki(
            "Java is a programming language.",
            "Java is a high-level programming language released in 1995. It runs on the JVM across operating systems. Developers use it for backend services and Android apps.",
        )
        engine = PipelineEngine(self.cfg, self.sessions, sources=SourceRegistry(wikipedia=wiki), cache=self.cache)
        r1 = asyncio.run(engine.run(AnswerRequest(session_id="cb1", text="What is Java?")))
        self.assertEqual(wiki.summary_calls, 1)
        self.assertGreaterEqual(r1.confidence, 0.85)

        r2 = asyncio.run(engine.run(AnswerRequest(session_id="cb1", text="What is Java?")))
        self.assertEqual(wiki.summary_calls, 1)  # served from case_base!
        self.assertEqual(r2.answer, r1.answer)
        exec_ev = next(ev for ev in r2.trace if ev.stage == "execute")
        real_ev = next(ev for ev in r2.trace if ev.stage == "realise")
        fmt_ev = next(ev for ev in r2.trace if ev.stage == "format")
        self.assertEqual(exec_ev.decision, "case_base")
        self.assertEqual(real_ev.decision, "case_base_reused")
        self.assertEqual(fmt_ev.decision, "case_base_reused")
        self.assertTrue(r2.citations)

        # Detail request bypasses case_base.
        _ = asyncio.run(engine.run(AnswerRequest(session_id="cb1", text="What is Java? in detail")))
        self.assertEqual(wiki.summary_calls, 2)

        stats = self.cache.stats()
        self.assertEqual(stats["query_log_entries"], 3)
        self.assertEqual(stats["case_base_entries"], 1)

    def test_purge_expiring_and_cli_subcommands(self) -> None:
        k_dead = make_cache_key("wikipedia_summary", "dead")
        k_soon = make_cache_key("wikipedia_summary", "soon")
        self.cache.put(k_dead, "wikipedia_summary", {"ok": 1}, ttl=60, stale_ttl=60)
        self.cache.put(k_soon, "wikipedia_summary", {"ok": 2}, ttl=400, stale_ttl=600)
        self.now += 200  # k_dead expired past stale_ttl; k_soon expires in 200s
        expiring = self.cache.popular_expiring_entries(within_seconds=300, limit=5)
        self.assertIn(k_soon, [e["key"] for e in expiring])
        self.assertEqual(self.cache.purge_expired(), 1)

        buf = io.StringIO()
        with redirect_stdout(buf):
            cli_main(["--data-dir", str(self.data_dir), "--cache-stats", "--cache-purge", "--cache-evict", "--cache-refresh-dry"])
        payload = json.loads(buf.getvalue())
        self.assertIn("stats", payload)
        self.assertIn("expiring_popular", payload)
        self.assertEqual(payload["purged"], 0)

    def test_sticky_composer_css_invariants(self) -> None:
        css = Path("web/styles.css").read_text(encoding="utf-8")
        self.assertIn("position: fixed;", css)
        self.assertIn("height: 100dvh;", css)
        self.assertIn("flex: 1 1 0%;", css)
        self.assertIn("min-height: 0;", css)
        self.assertIn("max-block-size: min(9lh, 26dvh);", css)


if __name__ == "__main__":
    unittest.main()
