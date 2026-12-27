"""Tests for Milestone 2: SymSpell, stemmer, char n-gram lang ID, MaxEnt, slots, coref, TextRank, multi-Q."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import TestServer

from assistant.config import Config
from assistant.nlp.coref import resolve_coreference
from assistant.nlp.intent_classifier import get_intent_classifier
from assistant.nlp.slots import detect_contradictions, extract_comparison_pair, extract_slots, split_multi_questions
from assistant.nlp.spelling import SymSpellCorrector
from assistant.nlp.stemmer import stem_token, tokenize_for_language
from assistant.nlp.textrank import summarize_text, textrank_summarize
from assistant.pipeline.engine import PipelineEngine
from assistant.pipeline.language import identify_language_and_script
from assistant.sources.base import HttpSourceClient
from assistant.sources.registry import SourceRegistry
from assistant.sources.wikipedia import WikipediaClient
from assistant.storage.cache import CacheStore
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest, SessionState


class TestSpellingAndStemmer(unittest.TestCase):
    def test_symspell_fixes_english_typos_and_preserves_romanized_and_names(self) -> None:
        sp = SymSpellCorrector()
        fixed, changes = sp.correct_text("tell me the wether in Junagadh and kaise chhe")
        self.assertIn("weather", fixed)
        self.assertIn("Junagadh", fixed)
        self.assertIn("kaise", fixed)
        self.assertIn("chhe", fixed)
        self.assertTrue(any(src == "wether" and dst == "weather" for src, dst in changes))

    def test_language_specific_tokenisation_and_stemming(self) -> None:
        self.assertEqual(stem_token("running", "en"), "run")
        self.assertEqual(stem_token("cities", "en"), "city")
        # Indic combining marks preserved verbatim without English stemming.
        hi_toks = tokenize_for_language("मेरा नाम भारत है", "hi")
        self.assertEqual(hi_toks, ["मेरा", "नाम", "भारत", "है"])
        self.assertEqual(stem_token("namaste", "hi"), "namaste")


class TestLanguageNgramAndScripts(unittest.TestCase):
    def test_unsupported_scripts_and_unseen_romanized(self) -> None:
        bn = identify_language_and_script("আপনি কেমন আছেন?")
        self.assertEqual(bn.script, "Bengali")
        self.assertFalse(bn.supported)

        ta = identify_language_and_script("நீங்கள் எப்படி இருக்கிறீர்கள்?")
        self.assertEqual(ta.script, "Tamil")
        self.assertFalse(ta.supported)

        ar = identify_language_and_script("مرحبا كيف حالك")
        self.assertEqual(ar.script, "Arabic")
        self.assertFalse(ar.supported)

        # Harder unseen romanized sentences not verbatim in NB training set.
        hi_unseen = identify_language_and_script("kal office jaldi jaana padega yaar")
        self.assertEqual(hi_unseen.language, "hi")
        self.assertTrue(hi_unseen.romanized)

        gu_unseen = identify_language_and_script("tamaru ghar kyan aavyu chhe mitra")
        self.assertEqual(gu_unseen.language, "gu")
        self.assertTrue(gu_unseen.romanized)

        gibberish = identify_language_and_script("florb zing quux wibble")
        self.assertTrue(gibberish.abstained)

    def test_langid_mixed_short_and_import_fallback(self) -> None:
        import builtins
        import unittest.mock as mock
        import assistant.pipeline.language as lang_mod

        # English, mixed spans, and short abstention with active langid model
        en = lang_mod.identify_language_and_script("Could you explain how atmospheric pressure works?")
        self.assertEqual(en.language, "en")
        self.assertEqual(en.script, "Latin")
        self.assertFalse(en.abstained)

        mixed = lang_mod.identify_language_and_script("Namaste, how are you today?")
        self.assertTrue(mixed.mixed)
        self.assertGreaterEqual(len(mixed.spans), 2)

        short = lang_mod.identify_language_and_script("hi")
        self.assertTrue(short.abstained)
        self.assertLess(short.confidence, 0.45)

        # Simulate `import langid` raising ImportError and verify in-memory NB fallback works.
        real_import = builtins.__import__

        def fake_import(name, *args, **kwargs):
            if name == "langid" or name.startswith("langid."):
                raise ImportError("mocked missing langid")
            return real_import(name, *args, **kwargs)

        with mock.patch("builtins.__import__", side_effect=fake_import):
            self.assertIsNone(lang_mod._load_langid_identifier())
        with mock.patch.object(lang_mod, "_LANGID_IDENTIFIER", None):
            fb_en = lang_mod.identify_language_and_script("Could you explain how rainbows form?")
            self.assertEqual(fb_en.language, "en")
            fb_hi = lang_mod.identify_language_and_script("kal office jaldi jaana padega yaar")
            self.assertEqual(fb_hi.language, "hi")
            self.assertTrue(fb_hi.romanized)
            fb_gu = lang_mod.identify_language_and_script("tamaru ghar kyan aavyu chhe mitra")
            self.assertEqual(fb_gu.language, "gu")
            self.assertTrue(fb_gu.romanized)


class TestSlotsCorefTextRankMaxEnt(unittest.TestCase):
    def test_slots_contradictions_and_multi_questions(self) -> None:
        slots = extract_slots("Convert 100 km to miles in Junagadh tomorrow")
        self.assertIn("Junagadh", slots.places)
        self.assertIn("tomorrow", slots.dates)
        self.assertTrue(any(q["value"] == "100" and q["unit"] == "km" for q in slots.quantities))

        self.assertEqual(extract_comparison_pair("Python vs JavaScript"), ("Python", "JavaScript"))
        self.assertEqual(extract_comparison_pair("Compare RAM and storage"), ("RAM", "storage"))
        self.assertTrue(detect_contradictions("Give me an answer under 10 words and at least 50 words"))
        self.assertEqual(
            split_multi_questions("What time is it? Who are you?"),
            ["What time is it?", "Who are you?"],
        )

    def test_coreference_and_idiom_guard(self) -> None:
        session = SessionState(
            session_id="c1",
            last_entities=[{"name": "Albert Einstein", "type": "article"}],
        )
        res = resolve_coreference("And his wife?", session)
        self.assertEqual(res.antecedent, "Albert Einstein")
        self.assertIn("Albert Einstein's", res.resolved_text)

        idiom = resolve_coreference("What time is it?", session)
        self.assertIsNone(idiom.antecedent)

    def test_textrank_and_maxent(self) -> None:
        text = (
            "Python is a popular programming language. "
            "Bananas are yellow tropical fruit. "
            "Python programming emphasizes readable code and simple syntax. "
            "Many developers use Python programming for scripting and science."
        )
        top = summarize_text(text, top_k=2)
        self.assertEqual(len(top), 2)
        self.assertTrue(any("Python" in s for s in top))

        clf = get_intent_classifier()
        label, prob, _ = clf.predict("spent three hours fixing a bug and it broke in one minute")
        self.assertEqual(label, "pragmatic")
        self.assertGreater(prob, 0.35)


class TestMilestone2PipelineIntegration(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = Config(data_dir=Path(self.tmp.name), web_dir=Path(self.tmp.name))
        self.cache = CacheStore(self.cfg.cache_db_path)
        self.cache.open()
        self.sessions = SessionStore(self.cfg.session_db_path)
        self.sessions.open()

        app = web.Application()
        app.router.add_get("/wiki/rest/page/summary/{title}", self._wiki_summary)
        app.router.add_get("/wiki/w/api.php", self._wiki_search)
        self.server = TestServer(app)
        await self.server.start_server()

        async def fast_sleep(_s: float) -> None:
            return None

        self.http = HttpSourceClient(self.cache, self.cfg.source_policies, "TestBot/1.0", sleep=fast_sleep)
        await self.http.start()
        self.sources = SourceRegistry(
            wikipedia=WikipediaClient(
                self.http,
                self.cache,
                rest_base=str(self.server.make_url("/wiki/rest")),
                action_url=str(self.server.make_url("/wiki/w/api.php")),
            )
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
        data = {
            "Python": "Python is a high-level general-purpose programming language.",
            "JavaScript": "JavaScript is a programming language core to the web.",
            "Albert_Einstein": "Albert Einstein was a theoretical physicist who developed relativity.",
        }
        if title in data:
            return web.json_response(
                {
                    "title": title.replace("_", " "),
                    "type": "standard",
                    "extract": data[title],
                    "content_urls": {"desktop": {"page": f"https://en.wikipedia.org/wiki/{title}"}},
                }
            )
        return web.Response(status=404)

    async def _wiki_search(self, _request: web.Request) -> web.Response:
        return web.json_response({"query": {"search": []}})

    async def test_comparison_dual_retrieval_and_multi_question(self) -> None:
        comp = await self.engine.run(AnswerRequest(session_id="cmp", text="Python vs JavaScript"))
        self.assertEqual(comp.route_class, "comparison")
        self.assertIn("Python", comp.answer)
        self.assertIn("JavaScript", comp.answer)
        self.assertEqual(len(comp.citations), 2)

        multi = await self.engine.run(AnswerRequest(session_id="mq", text="What time is it? Who are you?"))
        self.assertEqual(multi.route_class, "multi")
        self.assertIn("1.", multi.answer)
        self.assertIn("2.", multi.answer)

    async def test_contradiction_pragmatic_long_textrank_and_memory_summary(self) -> None:
        contra = await self.engine.run(
            AnswerRequest(session_id="edge", text="Write a reply under 5 words and at least 50 words")
        )
        self.assertEqual(contra.route_class, "ambiguous")
        self.assertIn("contradictory", contra.answer.casefold())

        prag = await self.engine.run(
            AnswerRequest(session_id="edge", text="Three hours to fix, five minutes to break")
        )
        self.assertEqual(prag.route_class, "pragmatic")
        self.assertIn("disproportion", prag.answer.casefold())

        long_msg = " ".join(
            ["Python builds reliable tools using simple syntax."] * 60
            + ["Bananas grow in warm climates."] * 30
        )
        too_long = await self.engine.run(AnswerRequest(session_id="edge", text=long_msg))
        self.assertIn("TextRank", too_long.answer)

        # TextRank session summary
        mem = await self.engine.run(AnswerRequest(session_id="edge", text="What did we talk about?"))
        self.assertEqual(mem.route_class, "memory")
        self.assertIn("TextRank summary", mem.answer)

        # Ambiguous candidate prompt after last_entities set
        state = self.sessions.load("amb")
        state.last_entities = [{"name": "Python", "type": "article"}, {"name": "JavaScript", "type": "article"}]
        self.sessions.save_state(state)
        amb = await self.engine.run(AnswerRequest(session_id="amb", text="What about it?"))
        self.assertIn("Python", amb.answer)

        # Bare "book it" with zero entities asks clarifying question
        amb2 = await self.engine.run(AnswerRequest(session_id="amb_empty", text="book it"))
        self.assertEqual(amb2.route_class, "ambiguous")

        # Coreference actually triggers inside engine ("And his wife?" after Einstein)
        est = self.sessions.load("coref_s")
        est.last_entities = [{"name": "Albert Einstein", "type": "article"}]
        self.sessions.save_state(est)
        cf = await self.engine.run(AnswerRequest(session_id="coref_s", text="And his wife?"))
        understand_ev = next(e for e in cf.trace if e.stage == "understand")
        self.assertEqual(understand_ev.evidence["constraint"].get("coref_antecedent"), "Albert Einstein")


if __name__ == "__main__":
    unittest.main()
