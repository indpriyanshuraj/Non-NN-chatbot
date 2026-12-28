"""Tests for Sarvam P6 (LM optimization/pruning/prediction) and P7 (Hindi/Gujarati multilingual)."""

from __future__ import annotations

import unittest

from assistant.lm.kneser_ney import ModifiedKneserNeyLM
from assistant.lm.ppm import PpmDModel
from assistant.nlp.intent_classifier import MaxEntIntentClassifier
from assistant.nlp.multilingual import (
    extract_indic_intent_features,
    stem_indic,
    tokenize_multilingual,
)


class SarvamP6P7Tests(unittest.TestCase):
    def test_ppm_fast_path_and_prune(self) -> None:
        text = "the quick brown fox jumps over the lazy dog. " * 12
        m = PpmDModel(max_order=6)
        m.train(text)
        before_ctx = len(m.contexts)
        bpc_before = m.bits_per_char("the quick brown fox")
        removed = m.prune(min_order=4, min_count=3)
        bpc_after = m.bits_per_char("the quick brown fox")
        self.assertGreaterEqual(before_ctx, len(m.contexts))
        self.assertGreaterEqual(removed, 0)
        self.assertLess(bpc_before, bpc_after + 0.5)
        self.assertLess(bpc_after, m.bits_per_char("qxzwj vkpbm fgyrl"))

    def test_kneser_ney_predict_next_and_prune(self) -> None:
        sents = [
            "solar power produces clean renewable electricity",
            "solar power produces clean energy at low cost",
            "solar power reduces carbon emissions across cities",
            "wind power generates clean renewable electricity",
        ] * 4
        kn = ModifiedKneserNeyLM(order=4)
        kn.train(sents)
        preds = kn.predict_next("solar power produces", top_k=3)
        self.assertTrue(preds)
        self.assertEqual(preds[0][0], "clean")
        ppl_real = kn.perplexity("solar power produces clean renewable electricity")
        ppl_gib = kn.perplexity("qxzwj vkpbm fgyrl dtnhc")
        self.assertLess(ppl_real, ppl_gib)
        # Pruning singleton 4-grams keeps model valid & lowers/preserves order tables.
        kn.prune_high_order(min_count=2)
        self.assertLess(kn.perplexity("solar power produces clean"), ppl_gib)

    def test_indic_tokenization_and_morphology(self) -> None:
        hi_toks = tokenize_multilingual("भारत की राजधानी दिल्ली है")
        self.assertIn("राजधानी", hi_toks)
        self.assertEqual(stem_indic("बारिशों"), "बारिश")
        self.assertEqual(stem_indic("जिलों"), "जिल")

        gu_toks = tokenize_multilingual("સુરત ગુજરાતમાં આવેલું છે")
        self.assertIn("ગુજરાતમાં", gu_toks)
        self.assertEqual(stem_indic("ગુજરાતમાં"), "ગુજરાત")

        rom = tokenize_multilingual("aaje havaman kevu chhe kyaa")
        self.assertIn("che", rom)
        self.assertIn("kya", rom)

        feats = extract_indic_intent_features("आज मौसम कैसा है")
        self.assertIn("ind_cue:live_data", feats)

    def test_multilingual_intent_classification(self) -> None:
        clf = MaxEntIntentClassifier()
        cases = (
            ("पाकिस्तान की राजधानी क्या है", "factoid"),
            ("आज सूरत में मौसम कैसा है", "live_data"),
            ("30 और 12 जोड़ो", "computation"),
            ("અમદાવાદમાં વરસાદ થશે?", "live_data"),
            ("મારું નામ શું છે", "memory"),
            ("aaje havaman kevu che", "live_data"),
        )
        for text, expected in cases:
            got, _, _ = clf.predict(text)
            self.assertEqual(got, expected, f"Expected {expected!r} for {text!r}, got {got!r}")


if __name__ == "__main__":
    unittest.main()
