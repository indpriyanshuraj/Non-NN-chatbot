"""Tests for the 4 classical-NLP upgrades reviewed in `gemini`:
1. Strict Entity & POS filter (never "a Modi", no verb/stopword/blouse cues in poems)
2. Mood-routed poetry (spooky vs romantic vs melancholic vs nature/calm)
3. Domain-routed essays (philosophy vs history vs policy/tech vs science) + dynamic length beat loop
4. MediaWiki artifact cleaner & discourse-role sentence ordering (never opens with "Besides,")
"""

from __future__ import annotations

import unittest

from assistant.nonfact.compositions import _expand_to_target, classify_essay_domain
from assistant.nonfact.creative import _extract_cue_words, classify_poem_mood, generate_poem
from assistant.nonfact.story_library import classify_entity_type, format_topic_phrase
from assistant.pipeline.rag import clean_wiki_extract, order_extractive_sentences


class GeminiQualityUpgradesTests(unittest.TestCase):
    def test_entity_filter_never_adds_article_to_person_or_surname(self) -> None:
        self.assertEqual(classify_entity_type("Modi"), "person")
        self.assertEqual(format_topic_phrase("Modi"), "Modi")
        self.assertEqual(format_topic_phrase("Narendra Modi", facts=["He is an Indian politician born 17 September 1950."]), "Narendra Modi")
        self.assertEqual(format_topic_phrase("Tomar Rajput"), "Tomar Rajput")
        self.assertEqual(format_topic_phrase("bridge"), "a bridge")

    def test_cue_words_reject_stopwords_and_verbs(self) -> None:
        cues = _extract_cue_words("forest", ["Other part of many building called deforest and blouse shadowed pine ridge."])
        for bad in ("other", "part", "many", "building", "called", "deforest", "blouse"):
            self.assertNotIn(bad, cues)

    def test_mood_routed_poetry_keeps_spooky_in_domain(self) -> None:
        self.assertEqual(classify_poem_mood("write a spooky poem about a haunted mansion", "haunted mansion"), "spooky")
        self.assertEqual(classify_poem_mood("write a romantic poem about moonlight", "moonlight"), "romantic")
        self.assertEqual(classify_poem_mood("write a sad lonely poem about winter", "winter"), "melancholic")
        poem = generate_poem("write a spooky poem about a haunted mansion", stanzas=2, use_lm=False)
        self.assertEqual(poem["mood"], "spooky")
        joined = "\n".join(poem["lines"]).casefold()  # type: ignore[arg-type]
        self.assertNotIn("golden shadows", joined)
        self.assertNotIn("blouse", joined)
        self.assertNotIn("deforest", joined)
        self.assertTrue(poem["rhyme_verified"])

    def test_domain_routed_essays_and_dynamic_length_loop(self) -> None:
        self.assertEqual(classify_essay_domain("ethics and truth", "philosophy essay"), "philosophy")
        self.assertEqual(classify_essay_domain("Tomar Rajput dynasty", "history essay"), "history")
        self.assertEqual(classify_essay_domain("internet privacy policy"), "policy_tech")
        self.assertEqual(classify_essay_domain("photosynthesis"), "science_nature")

        expanded = _expand_to_target(
            ["Intro paragraph about Tomar Rajput history."],
            "Tomar Rajput",
            [],
            420,
            tone="academic",
            kind="essay",
            use_lm=False,
        )
        joined = "\n\n".join(expanded)
        self.assertIn("#### Origins & Early Context", joined)
        self.assertIn("#### Key Turning Points", joined)
        self.assertIn("#### Legacy Today", joined)
        self.assertNotIn("enforceable safeguards", joined.casefold())

    def test_clean_wiki_and_discourse_sentence_ordering(self) -> None:
        raw = (
            "== History ==\n__TOC__\n"
            "Besides, modern families live in Delhi [1]. "
            "Tomar is a Rajput clan of northern India (). "
            "The earliest inscription dates to 882 CE. "
            "Another truncated line ends abruptly..."
        )
        cleaned = clean_wiki_extract(raw)
        self.assertNotIn("==", cleaned)
        self.assertNotIn("__TOC__", cleaned)
        self.assertNotIn("[1]", cleaned)
        self.assertNotIn("()", cleaned)
        self.assertFalse(cleaned.endswith("..."))

        sents = [
            "Besides, modern families also live in nearby regions.",
            "The earliest known inscription dates to 882 CE.",
            "Tomar is a Rajput clan of northern India.",
            "They are primarily located around Delhi and Haryana.",
        ]
        ordered = order_extractive_sentences(sents)
        self.assertTrue(ordered[0].startswith("Tomar is a Rajput clan"))
        self.assertIn("882 CE", ordered[1])
        self.assertTrue(ordered[-1].startswith("Besides,"))


if __name__ == "__main__":
    unittest.main()
