"""Tests for Phases B, C & D: Linear-Chain CRF, RST/entity-grid coherence, DBN/POMDP/MDP/Kalman, PSL & offline ILP."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from assistant.nlp.crf_slots import get_crf_slot_tagger
from assistant.nonfact.coherence import (
    RSTNode,
    build_rst_markdown,
    diff_drafts,
    entity_grid_coherence,
    rank_by_coherence,
)
from assistant.pipeline.dialogue_bayes import (
    Dialogue2TBN,
    DialoguePOMDP,
    ScalarKalmanFilter,
    ToolBudgetMDP,
)
from assistant.pipeline.psl_verify import lukasiewicz_and, verify_claim_psl
from assistant.types import DraftArtifact
from scripts.induce_rules import Triple, induce_metarules

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestPhasesBCD(unittest.TestCase):
    def test_linear_chain_crf_on_unseen_bio_eval(self) -> None:
        crf = get_crf_slot_tagger()
        rows = [
            json.loads(line)
            for line in (REPO_ROOT / "eval" / "crf_bio_eval.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        tok_total = tok_ok = 0
        slot_tp = slot_fp = slot_fn = 0
        for row in rows:
            pred = crf.decode(row["tokens"])
            gold = row["tags"]
            self.assertEqual(len(pred), len(gold))
            for p, g in zip(pred, gold, strict=True):
                tok_total += 1
                if p == g:
                    tok_ok += 1
                if p != "O" and p == g:
                    slot_tp += 1
                elif p != "O" and p != g:
                    slot_fp += 1
                elif p == "O" and g != "O":
                    slot_fn += 1
        acc = tok_ok / tok_total
        f1 = (2 * slot_tp) / max(1, 2 * slot_tp + slot_fp + slot_fn)
        self.assertGreaterEqual(acc, 0.78, f"CRF unseen token acc too low: {acc:.3f}")
        self.assertGreaterEqual(f1, 0.70, f"CRF unseen slot F1 too low: {f1:.3f}")

        # Verify span extraction on real email text with To/Cc/Bcc
        spans = {(s.label, s.text) for s in crf.extract_spans("draft email to alice@firm.org cc hr@firm.org bcc ceo@firm.org about launch")}
        self.assertIn(("RECIP", "alice@firm.org"), spans)
        self.assertIn(("CC", "hr@firm.org"), spans)
        self.assertIn(("BCC", "ceo@firm.org"), spans)

    def test_rst_entity_grid_coherence_and_draft_diff(self) -> None:
        tree = RSTNode(
            "nucleus",
            "**Solar power** provides clean electricity.",
            satellites=[
                RSTNode("elaboration", "Zero direct emissions"),
                RSTNode("elaboration", "Low operating cost"),
                RSTNode("elaboration", "Modular rooftop panels"),
                RSTNode("contrast", "Output falls at night without storage."),
                RSTNode("summary", "Overall, batteries solve intermittency."),
            ],
        )
        md = build_rst_markdown(tree)
        self.assertIn("\n- Zero direct emissions", md)
        self.assertIn("*On the other hand:*", md)

        coherent = entity_grid_coherence([
            "Solar panels convert sunlight into clean electricity during daylight.",
            "Solar panels also lower electricity bills for rooftop owners.",
        ])
        incoherent = entity_grid_coherence([
            "Solar panels convert sunlight into clean electricity during daylight.",
            "Medieval castles protected feudal knights near mountain rivers.",
        ])
        self.assertGreater(coherent, incoherent)

        ranked = rank_by_coherence(
            "SQLite stores tables inside a single local file.",
            [
                "Bananas ripen rapidly under warm tropical humidity.",
                "SQLite supports fast local full-text search on that file.",
            ],
        )
        self.assertIn("SQLite", ranked[0][0])

        d1 = DraftArtifact(kind="email", topic="delay", to=["a@co.com"], subject="Delay v1", body_paragraphs=["Line one."], version=1)
        d2 = DraftArtifact(kind="email", topic="delay", to=["a@co.com"], cc=["hr@co.com"], subject="Delay v2", body_paragraphs=["Line one."], version=2)
        diff = diff_drafts(d1, d2, label_a="v1", label_b="v2")
        self.assertIn("+**Cc:** hr@co.com", diff)
        self.assertIn("-**Subject:** Delay v1", diff)
        self.assertIn("+**Subject:** Delay v2", diff)

    def test_dbn_pomdp_mdp_and_scalar_kalman(self) -> None:
        dbn = Dialogue2TBN()
        s1 = dbn.step(is_draft_turn=True, has_topic_overlap=True)
        self.assertGreater(s1["draft_active"], 0.6)
        s2 = dbn.step(negative_signal=True, is_draft_revision=True)
        self.assertGreater(s2["user_frustration"], s1["user_frustration"])
        s3 = dbn.step(waiting_signal=True)
        self.assertGreater(s3["pending_mode"], 0.5)

        pomdp = DialoguePOMDP()
        pomdp.update({"answer_direct": 0.9, "revise_draft": 0.05, "clarify_meaning": 0.05, "wait_for_source": 0.01, "use_file": 0.01, "abstain": 0.02})
        act, ev, _ = pomdp.choose_action()
        self.assertEqual(act, "answer_direct")
        self.assertGreater(ev, 5.0)

        pomdp2 = DialoguePOMDP()
        pomdp2.update({"answer_direct": 0.05, "revise_draft": 0.02, "clarify_meaning": 0.85, "wait_for_source": 0.02, "use_file": 0.02, "abstain": 0.04})
        act2, _, _ = pomdp2.choose_action()
        self.assertEqual(act2, "clarify_meaning")

        self.assertEqual(ToolBudgetMDP.select_tool(remaining_hops=0, remaining_ms=1000), "abstain")
        self.assertEqual(ToolBudgetMDP.select_tool(remaining_hops=2, remaining_ms=1000, has_files=True, local_hit_confidence=0.7), "session_files")
        self.assertEqual(ToolBudgetMDP.select_tool(remaining_hops=2, remaining_ms=2000, local_hit_confidence=0.2), "wikipedia_live")

        kf = ScalarKalmanFilter(estimate=200.0, variance=2500.0)
        est1, sd1 = kf.update(100.0)
        est2, sd2 = kf.update(100.0)
        self.assertLess(abs(est2 - 100.0), abs(est1 - 100.0))
        self.assertLess(sd2, sd1)

    def test_psl_hl_mrf_and_offline_ilp(self) -> None:
        self.assertAlmostEqual(lukasiewicz_and(0.8, 0.7), 0.5)
        r_good = verify_claim_psl(passage_support=0.95, source_freshness=0.95, multi_source_agree=0.9)
        self.assertEqual(r_good.status, "verified")
        self.assertGreater(r_good.claim_score, 0.75)

        r_bad = verify_claim_psl(passage_support=0.8, source_freshness=0.9, contradiction=0.95)
        self.assertEqual(r_bad.status, "unverified")
        self.assertLess(r_bad.claim_score, r_good.claim_score)

        r_corr = verify_claim_psl(passage_support=0.1, source_freshness=0.2, user_correction=0.98)
        self.assertEqual(r_corr.status, "verified")
        self.assertGreater(r_corr.claim_score, 0.7)

        triples = [
            Triple("Surat", "located_in", "Gujarat"),
            Triple("Gujarat", "located_in", "India"),
            Triple("Surat", "located_in", "India"),
            Triple("Ahmedabad", "located_in", "Gujarat"),
            Triple("Ahmedabad", "located_in", "India"),
            Triple("Alice", "parent_of", "Bob"),
            Triple("Bob", "child_of", "Alice"),
            Triple("Carol", "parent_of", "Dave"),
            Triple("Dave", "child_of", "Carol"),
        ]
        rules = induce_metarules(triples, min_support=2, min_precision=0.8)
        names = {(r.metarule, r.head_rel) for r in rules}
        self.assertIn(("trans", "located_in"), names)
        self.assertIn(("inverse", "child_of"), names)


if __name__ == "__main__":
    unittest.main()
