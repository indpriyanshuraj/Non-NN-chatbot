"""Tests for built-in offline lexicon, mini dictionary, FreeDictionaryClient, and pipeline wiring."""

from __future__ import annotations

import asyncio
import random
import tempfile
import unittest
from pathlib import Path

from assistant.config import Config
from assistant.nlp.lexicon import (
    all_names,
    describe_word_usage,
    get_pronoun_info,
    inflect_verb,
    is_known_name,
    is_name_token,
    lexicon_stats,
    lookup_local_dict,
    lookup_pos,
    name_gender,
    resolve_pronoun_candidate,
)
from assistant.nonfact.story_library import (
    char_pronouns,
    format_topic_phrase,
    get_character_name_pool,
    pick_fresh_name,
)
from assistant.pipeline.engine import PipelineEngine
from assistant.sources.base import SourceError, SourceResult
from assistant.sources.dictionary import FreeDictionaryClient
from assistant.sources.registry import SourceRegistry
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest, DiscourseState, TopicFrame


class _FakeHttp:
    def __init__(self, payload: object | None = None, *, status_err: str | None = None) -> None:
        self.payload = payload
        self.status_err = status_err
        self.calls: list[tuple[str, str]] = []

    async def fetch_json(self, source_name: str, url: str, **kwargs: object) -> SourceResult:
        self.calls.append((source_name, url))
        if self.status_err:
            raise SourceError(self.status_err)
        return SourceResult(source=source_name, data=self.payload, from_cache=False, stale=False, elapsed_ms=1.0)


class LexiconUnitTests(unittest.TestCase):
    def test_lexicon_counts_are_rich_and_populated(self) -> None:
        st = lexicon_stats()
        self.assertGreaterEqual(st["dictionary_entries"], 15_000)
        self.assertGreaterEqual(st["nouns"], 3_500)
        self.assertGreaterEqual(st["verbs"], 1_500)
        self.assertGreaterEqual(st["adjectives"], 1_500)
        self.assertGreaterEqual(st["adverbs"], 400)
        self.assertGreaterEqual(st["pronouns"], 45)
        self.assertGreaterEqual(st["names"], 280)
        self.assertGreaterEqual(st["phrases"], 20)

    def test_local_dict_defines_words_and_phrases(self) -> None:
        res = lookup_local_dict("resilience")
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res.pos, "noun")
        self.assertIn("rebound", res.definition.casefold())

        ph = lookup_local_dict("once in a blue moon")
        self.assertIsNotNone(ph)
        assert ph is not None
        self.assertEqual(ph.pos, "phrase")
        self.assertIn("rarely", ph.definition.casefold())

    def test_pos_disambiguates_common_words_from_names(self) -> None:
        self.assertNotEqual(lookup_pos("harsh"), "name")
        self.assertIn(lookup_pos("harsh"), {"adjective", "noun"})
        self.assertEqual(lookup_pos("Harsh"), "name")
        self.assertEqual(lookup_pos("lily"), "noun")
        self.assertEqual(lookup_pos("Lily"), "name")
        self.assertEqual(lookup_pos("priya"), "name")
        self.assertEqual(lookup_pos("run"), "verb")
        self.assertEqual(lookup_pos("her"), "pronoun")
        self.assertTrue(is_name_token("Maya"))
        self.assertFalse(is_name_token("harsh"))
        self.assertTrue(is_known_name("Aarav"))
        self.assertEqual(name_gender("Maya"), "female")

    def test_pronoun_metadata_and_verb_inflection(self) -> None:
        her = get_pronoun_info("her")
        self.assertIsNotNone(her)
        assert her is not None
        self.assertEqual(her["gender"], "female")
        self.assertEqual(her["number"], "sg")
        self.assertEqual([inflect_verb("go", f) for f in ("s", "ed", "ing")], ["goes", "went", "going"])
        self.assertEqual([inflect_verb("run", f) for f in ("s", "ed", "ing")], ["runs", "ran", "running"])

    def test_usage_hints_match_pos(self) -> None:
        self.assertIn("never", describe_word_usage("run", "verb").casefold())
        self.assertIn("naming word", describe_word_usage("resilience", "noun").casefold())
        self.assertIn("describe a noun", describe_word_usage("ubiquitous", "adjective").casefold())
        self.assertIn("pronoun", describe_word_usage("her", "pronoun").casefold())
        self.assertIn("expression/idiom", describe_word_usage("break the ice", "phrase").casefold())

    def test_format_topic_phrase_respects_pos_and_names(self) -> None:
        self.assertEqual(format_topic_phrase("Maya Angelou"), "Maya Angelou")
        self.assertEqual(format_topic_phrase("Priya"), "Priya")
        self.assertEqual(format_topic_phrase("run"), "run")
        self.assertEqual(format_topic_phrase("ubiquitous"), "ubiquitous")
        self.assertEqual(format_topic_phrase("quickly"), "quickly")
        self.assertEqual(format_topic_phrase("her"), "her")
        self.assertEqual(format_topic_phrase("once in a blue moon"), "once in a blue moon")
        self.assertEqual(format_topic_phrase("lily"), "a lily")
        self.assertEqual(format_topic_phrase("bridge"), "a bridge")

    def test_expanded_name_pool_and_gender_pronouns(self) -> None:
        pool = get_character_name_pool()
        self.assertGreaterEqual(len(pool), 280)
        self.assertGreaterEqual(len(all_names()), 280)
        rng = random.Random(7)
        picked = [pick_fresh_name(rng, avoid=[]) for _ in range(3)]
        self.assertTrue(all(isinstance(x, str) and x for x in picked))
        self.assertEqual(char_pronouns(["Priya"]).subj, "she")
        self.assertEqual(char_pronouns(["Rohan"]).subj, "he")
        # Ensure pick_fresh_name avoids blocked entries.
        avoid_list = list(pool[:-1])
        self.assertEqual(pick_fresh_name(rng, avoid=avoid_list), pool[-1])

    def test_resolve_pronoun_candidate_gender_and_number(self) -> None:
        cands = ["Rohan Sharma", "Maya Angelou", "Solar panel"]
        self.assertEqual(resolve_pronoun_candidate("her", cands), "Maya Angelou")
        self.assertEqual(resolve_pronoun_candidate("she", cands), "Maya Angelou")
        self.assertEqual(resolve_pronoun_candidate("he", cands), "Rohan Sharma")
        self.assertEqual(resolve_pronoun_candidate("it", cands), "Solar panel")
        self.assertEqual(resolve_pronoun_candidate("her", ["Rohan Sharma"]), None)
        # Unknown proper name falls back cleanly if no conflict.
        self.assertEqual(resolve_pronoun_candidate("he", ["Albert Einstein"]), "Albert Einstein")


class DictionaryApiAndPipelineTests(unittest.TestCase):
    def test_free_dictionary_client_parses_and_handles_404(self) -> None:
        sample = [
            {
                "word": "ephemeral",
                "phonetic": "/ɪˈfɛm.ə.ɹəl/",
                "meanings": [
                    {
                        "partOfSpeech": "adjective",
                        "synonyms": ["fleeting", "brief"],
                        "antonyms": ["permanent"],
                        "definitions": [
                            {
                                "definition": "Lasting for a short period of time.",
                                "example": "Fashions are ephemeral.",
                            }
                        ],
                    }
                ],
            }
        ]
        client = FreeDictionaryClient(_FakeHttp(sample))  # type: ignore[arg-type]
        res = asyncio.run(client.define("Ephemeral"))
        assert res is not None
        self.assertEqual(res["word"], "ephemeral")
        self.assertEqual(res["primary_pos"], "adjective")
        self.assertEqual(res["phonetic"], "/ɪˈfɛm.ə.ɹəl/")
        self.assertEqual(res["synonyms"], ["fleeting", "brief"])
        self.assertEqual(res["antonyms"], ["permanent"])
        self.assertEqual(res["citation"].source, "dictionary_api")

        client404 = FreeDictionaryClient(_FakeHttp(status_err="HTTP 404 Not Found"))  # type: ignore[arg-type]
        self.assertIsNone(asyncio.run(client404.define("notawordxyz")))

    def test_pipeline_uses_builtin_dictionary_offline_with_usage_hint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(data_dir=Path(tmp))
            store = SessionStore(cfg.session_db_path)
            engine = PipelineEngine(cfg, store, sources=SourceRegistry())
            resp = asyncio.run(engine.run(AnswerRequest(text="Define resilience", session_id="dict_off")))
            self.assertIn("resilience", resp.answer.casefold())
            self.assertIn("noun", resp.answer.casefold())
            self.assertIn("how to use it", resp.answer.casefold())
            self.assertTrue(
                ("built-in offline dictionary" in resp.answer.casefold()) or ("related:" in resp.answer.casefold())
            )
            self.assertGreaterEqual(resp.confidence, 0.74)

    def test_pipeline_prefers_free_dictionary_api_when_online(self) -> None:
        sample = [
            {
                "word": "ephemeral",
                "phonetic": "/ɪˈfɛm.ə.ɹəl/",
                "meanings": [
                    {
                        "partOfSpeech": "adjective",
                        "synonyms": ["transient"],
                        "antonyms": ["eternal"],
                        "definitions": [
                            {
                                "definition": "Lasting for a very short time.",
                                "example": "An ephemeral bloom.",
                            }
                        ],
                    }
                ],
            }
        ]
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(data_dir=Path(tmp))
            store = SessionStore(cfg.session_db_path)
            fake_dict = FreeDictionaryClient(_FakeHttp(sample))  # type: ignore[arg-type]
            engine = PipelineEngine(cfg, store, sources=SourceRegistry(dictionary=fake_dict))
            resp = asyncio.run(engine.run(AnswerRequest(text="Define ephemeral", session_id="dict_on")))
            self.assertIn("ephemeral", resp.answer.casefold())
            self.assertIn("adjective", resp.answer.casefold())
            self.assertIn("transient", resp.answer.casefold())
            self.assertIn("eternal", resp.answer.casefold())
            self.assertIn("describe a noun", resp.answer.casefold())
            self.assertTrue(any(c.source == "dictionary_api" for c in resp.citations))

    def test_pipeline_offline_fallback_if_online_dictionary_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(data_dir=Path(tmp))
            store = SessionStore(cfg.session_db_path)
            broken = FreeDictionaryClient(_FakeHttp(status_err="HTTP 503 Unavailable"))  # type: ignore[arg-type]
            engine = PipelineEngine(cfg, store, sources=SourceRegistry(dictionary=broken))
            resp = asyncio.run(engine.run(AnswerRequest(text="Define resilience", session_id="dict_fb")))
            self.assertIn("noun", resp.answer.casefold())
            self.assertIn("how to use it", resp.answer.casefold())
            self.assertTrue(
                ("built-in offline dictionary" in resp.answer.casefold()) or ("related:" in resp.answer.casefold())
            )
            # Also confirm dictionary_mini fallback directly via a word absent from wordnet_lite.
            resp_local = asyncio.run(engine.run(AnswerRequest(text="Define abacus", session_id="dict_fb2")))
            self.assertGreaterEqual(resp_local.confidence, 0.74)
            self.assertIn("how to use it", resp_local.answer.casefold())

    def test_pronoun_pointing_uses_gender_stack(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(data_dir=Path(tmp))
            store = SessionStore(cfg.session_db_path)
            disc = DiscourseState(
                active_topic=TopicFrame(topic="Rohan Sharma"),
                topic_stack=[TopicFrame(topic="Maya Angelou")],
            )
            store.save_discourse("pron_s", disc)
            engine = PipelineEngine(cfg, store, sources=SourceRegistry())
            resp = asyncio.run(engine.run(AnswerRequest(text="Tell me more about her", session_id="pron_s")))
            # Check that trace/understanding resolved "her" to Maya Angelou, NOT Rohan Sharma.
            trace_dump = " ".join(str(ev.evidence) for ev in resp.trace)
            self.assertIn("Maya Angelou", trace_dump)
            self.assertNotIn("Rohan Sharma", resp.answer)


if __name__ == "__main__":
    unittest.main()
