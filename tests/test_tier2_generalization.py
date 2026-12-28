"""Tests for Tier 2 generalizing algorithms:
- Word (1,2) + char_wb (3,5) TF-IDF calibrated MaxEntIntentClassifier
- General BIO Linear-Chain CRF (`CITY`, `DATE`, `COUNT`, `STYLE`, `NEG`, `ENTITY`) + unseen eval F1
- POS-based SVO triple parser canonicalizing paraphrases
- End-to-end `understand()` rescue on typos & unseen sentence shapes
"""

from __future__ import annotations

import json
import time
import unittest
from pathlib import Path

from assistant.nlp.general_crf import get_general_crf
from assistant.nlp.intent_classifier import get_intent_classifier
from assistant.nlp.svo_parser import parse_svo_triple
from assistant.pipeline.language import identify_language_and_script
from assistant.pipeline.normalise import normalise
from assistant.pipeline.understand import understand
from assistant.types import SessionState

EVAL_CRF_PATH = Path(__file__).resolve().parent.parent / "eval" / "general_crf_eval.jsonl"


class IntentClassifierTier2Tests(unittest.TestCase):
    def test_char_ngram_handles_typos_and_paraphrases(self) -> None:
        clf = get_intent_classifier()
        self.assertGreaterEqual(clf.temperature, 0.5)
        self.assertLessEqual(clf.temperature, 2.0)

        for q, exp in (
            ("fotecast for Berlin tomorrow", "live_data"),
            ("give me the definiton of entropy", "definition"),
            ("whos the creater of Ruby", "factoid"),
            ("contrast MySQL and MariaDB", "comparison"),
        ):
            lbl, prob, _ = clf.predict(q)
            self.assertEqual(lbl, exp, msg=f"{q!r} -> {lbl} ({prob:.2f})")
            self.assertGreaterEqual(prob, 0.30)

        # Raw code injection must never be hallucinated into a domain intent.
        lbl_code, prob_code, _ = clf.predict("__import__('os').system('echo hi')")
        self.assertEqual(lbl_code, "unknown")
        self.assertEqual(prob_code, 0.0)


class GeneralCrfTests(unittest.TestCase):
    def test_extract_slots_and_unseen_eval_accuracy(self) -> None:
        crf = get_general_crf()
        s1 = crf.extract("forecast for Chennai tomorrow")
        self.assertIn("Chennai", s1.cities)
        self.assertIn("tomorrow", s1.dates)

        s2 = crf.extract("return 7 jokes please")
        self.assertIn("7", s2.counts)

        s3 = crf.extract("define ubiquitous briefly")
        self.assertIn("ubiquitous", s3.entities)
        self.assertIn("briefly", s3.styles)

        # Unseen held-out BIO accuracy benchmark.
        rows = [json.loads(ln) for ln in EVAL_CRF_PATH.read_text(encoding="utf-8").splitlines() if ln.strip()]
        t0 = time.perf_counter()
        tok_ok = 0
        tok_n = 0
        for row in rows:
            pred = crf.tag_tokens(row["tokens"])
            for p, g in zip(pred, row["tags"]):
                tok_n += 1
                if p == g:
                    tok_ok += 1
        ms_per_sent = ((time.perf_counter() - t0) * 1000.0) / max(1, len(rows))
        acc = tok_ok / max(1, tok_n)
        self.assertGreaterEqual(acc, 0.80, msg=f"General CRF unseen tok_acc={acc:.3f}")
        self.assertLess(ms_per_sent, 15.0)


class SvoTripleParserTests(unittest.TestCase):
    def test_paraphrases_canonicalize_to_same_triple(self) -> None:
        t1 = parse_svo_triple("What is the melting point of iron?")
        t2 = parse_svo_triple("Iron's melting point?")
        t3 = parse_svo_triple("At what temperature does iron melt?")
        for t in (t1, t2, t3):
            self.assertEqual(t.attr, "melt", msg=f"Bad attr: {t}")
            self.assertEqual(t.subject.casefold(), "iron", msg=f"Bad subj: {t}")
            self.assertEqual(t.canonical_rel, "attribute")

        c1 = parse_svo_triple("Who built the telephone?")
        c2 = parse_svo_triple("Who created the telephone?")
        self.assertEqual(c1.canonical_rel, "inventor")
        self.assertEqual(c2.canonical_rel, "inventor")
        self.assertIn("telephone", c1.subject.casefold())
        self.assertIn("telephone", c2.subject.casefold())


class UnderstandTier2IntegrationTests(unittest.TestCase):
    def test_understand_rescues_paraphrases_and_typos(self) -> None:
        sess = SessionState(session_id="t2")
        for q, exp_intent in (
            ("Iron's melting point?", "factoid"),
            ("Who built the telephone?", "factoid"),
            ("whos the creater of python", "factoid"),
            ("fotecast for surat tomorrow", "live_data"),
            ("__import__('os').system('echo hi')", "unknown"),
        ):
            n = normalise(q)
            l = identify_language_and_script(n.raw)
            fr = understand(n, l, sess)
            self.assertEqual(fr.intent, exp_intent, msg=f"{q!r} -> {fr.intent} ({fr.constraint})")


if __name__ == "__main__":
    unittest.main()
