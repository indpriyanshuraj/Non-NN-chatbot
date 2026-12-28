"""Tests for broken-English/shorthand/spelling repair, live chat-history bug fixes from `gemini`,
and expanded template variation.
"""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from assistant.config import Config
from assistant.nlp.grammar_repair import repair_broken_english
from assistant.nonfact.compositions import parse_composition_spec
from assistant.nonfact.creative import extract_quoted_title, generate_poem
from assistant.pipeline.engine import PipelineEngine
from assistant.pipeline.language import identify_language_and_script
from assistant.pipeline.normalise import apply_spell_correction, normalise
from assistant.pipeline.rag import order_extractive_sentences, smart_truncate
from assistant.pipeline.understand import understand
from assistant.sources.registry import SourceRegistry
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest, Citation, DiscourseState, SessionState, TopicFrame


class BrokenEnglishAndSpellingTests(unittest.TestCase):
    def test_shorthand_grammar_and_duplicate_repair(self) -> None:
        txt1, ch1 = repair_broken_english("wat u mean by resilience")
        self.assertEqual(txt1, "what is the meaning of resilience")
        self.assertTrue(ch1)

        txt2, _ = repair_broken_english("delhi weather tmr")
        self.assertEqual(txt2, "weather in delhi tomorrow")

        txt3, _ = repair_broken_english("who make telephone")
        self.assertEqual(txt3, "who created telephone")

        txt4, _ = repair_broken_english("tell tell me abt python plz")
        self.assertEqual(txt4, "tell me about python please")

        txt5, _ = repair_broken_english("why sky blue")
        self.assertEqual(txt5, "why is sky blue")

        # Guards: never corrupt Indic romanized or math units (`20 u`) or code!
        self.assertEqual(repair_broken_english("aaje havaman kevu che")[0], "aaje havaman kevu che")
        self.assertEqual(repair_broken_english("20 u mass")[0], "20 u mass")
        self.assertEqual(repair_broken_english("def foo(x):")[0], "def foo(x):")

    def test_understand_handles_broken_and_misspelled_english(self) -> None:
        sess = SessionState(session_id="brk")
        for q, exp_intent in (
            ("wat u mean by definiton of gravity", "definition"),
            ("delhi wheater tmr plz", "live_data"),
            ("who make python", "factoid"),
            ("tell me 5 jock", "joke"),
            ("hw photosynthesis work", "factoid"),
        ):
            n = apply_spell_correction(normalise(q), "en")
            l = identify_language_and_script(n.raw)
            fr = understand(n, l, sess)
            self.assertEqual(fr.intent, exp_intent, msg=f"{q!r} -> cleaned={n.cleaned!r}, got={fr.intent}")


class GeminiLiveBugFixesTests(unittest.TestCase):
    def test_quoted_poem_title_no_mangling_and_scales_toward_1000_words(self) -> None:
        prompt = 'Write 1000 word poem with title " I remember, I remember"'
        self.assertEqual(extract_quoted_title(prompt), "I remember, I remember")
        poem = generate_poem(prompt, stanzas=30, use_lm=False)
        self.assertEqual(poem["title"], "I remember, I remember")
        joined = "\n".join(poem["lines"]).casefold()  # type: ignore[arg-type]
        self.assertNotIn("a title remember remember", joined)
        self.assertNotIn("recital", joined)
        # 30 stanzas should reach well past 800 words (previously capped at ~140 words!).
        self.assertGreaterEqual(len(joined.split()), 800)
        self.assertTrue(poem["rhyme_verified"])

    def test_referring_tag_inherits_essay_kind_and_topic(self) -> None:
        raw = (
            'I want it in 1000 words\n\n'
            '[referring to earlier answer: "### Argumentative Essay: Presence Of God  '
            '**Presence of god** draws strong viewpoints..."]'
        )
        spec = parse_composition_spec(raw)
        self.assertEqual(spec.kind, "argumentative_essay")
        self.assertEqual(spec.topic, "Presence Of God")

    def test_smart_truncate_and_chronological_4_bucket_order(self) -> None:
        sample = (
            "Mohandas Karamchand Gandhi was an Indian lawyer, anti-colonial nationalist, "
            "and political ethicist who employed nonviolent resistance to lead the successful campaign."
        )
        cut = smart_truncate(sample, 130)
        self.assertFalse(cut.endswith(" lea"))
        self.assertTrue(cut.endswith(("…", ".")))

        sents = [
            "In 1915, he returned to India permanently.",
            "Besides, his birthday is observed worldwide.",
            "In 1893, he traveled to South Africa to practice law.",
            "Mohandas Karamchand Gandhi (1869–1948) was an Indian lawyer.",
            "Born and raised in coastal Gujarat, he trained in London.",
        ]
        ordered = order_extractive_sentences(sents)
        self.assertIn("(1869–1948)", ordered[0])
        self.assertIn("Born and raised", ordered[1])
        self.assertIn("1893", ordered[2])
        self.assertIn("1915", ordered[3])
        self.assertTrue(ordered[4].startswith("Besides,"))

    def test_canonical_entity_lock_prevents_gandhi_to_rahul_drift(self) -> None:
        fake_wiki = AsyncMock()
        fake_wiki.summary = AsyncMock(
            return_value={
                "title": "Mahatma Gandhi",
                "extract": "Mohandas Karamchand Gandhi (1869–1948) led India's independence movement.",
                "description": "Indian lawyer",
                "type": "standard",
                "url": "https://en.wikipedia.org/wiki/Mahatma_Gandhi",
                "stale": False,
                "from_cache": False,
                "citation": Citation(source="wikipedia_summary", title="Mahatma Gandhi", url="https://en.wikipedia.org/wiki/Mahatma_Gandhi", snippet="Leader."),
            }
        )
        fake_wiki.search = AsyncMock(return_value=[])
        fake_wiki.extract = AsyncMock(return_value=None)
        fake_wiki.sections = AsyncMock(return_value=[])

        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(data_dir=Path(tmp))
            store = SessionStore(cfg.session_db_path)
            store.save_discourse("g1", DiscourseState(active_topic=TopicFrame(topic="Mahatma Gandhi")))
            engine = PipelineEngine(cfg, store, sources=SourceRegistry(wikipedia=fake_wiki))
            resp = asyncio.run(engine.run(AnswerRequest(text="What is the history of Gandhi?", session_id="g1")))
            self.assertIn("Mahatma Gandhi", resp.answer)
            self.assertNotIn("Rahul Gandhi", resp.answer)

    def test_quoted_poem_skips_wikipedia_hijack(self) -> None:
        fake_wiki = AsyncMock()
        fake_wiki.search = AsyncMock()
        fake_wiki.summary = AsyncMock()
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(data_dir=Path(tmp))
            store = SessionStore(cfg.session_db_path)
            engine = PipelineEngine(cfg, store, sources=SourceRegistry(wikipedia=fake_wiki))
            resp = asyncio.run(
                engine.run(AnswerRequest(text='Write 1000 word poem with title " I remember, I remember"', session_id="p1"))
            )
            fake_wiki.search.assert_not_called()
            fake_wiki.summary.assert_not_called()
            self.assertIn("### I remember, I remember", resp.answer)
            self.assertNotIn("Titans", resp.answer)
            self.assertGreaterEqual(len(resp.answer.split()), 750)


if __name__ == "__main__":
    unittest.main()
