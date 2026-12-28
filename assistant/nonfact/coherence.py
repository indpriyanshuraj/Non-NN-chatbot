"""RST discourse tree planner, Barzilay-Lapata entity-grid coherence & draft diffing (Phase B)."""

from __future__ import annotations

import difflib
import re
from collections import Counter
from dataclasses import dataclass, field

from assistant.nonfact.drafts import render_draft
from assistant.types import DraftArtifact

_SENT_RE = re.compile(r"(?<=[.!?])\s+")
_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9'\-]{2,}")
_STOP = frozenset(
    {
        "the", "and", "for", "that", "this", "with", "from", "are", "was", "were",
        "have", "has", "had", "not", "but", "they", "their", "them", "been", "into",
        "about", "which", "when", "where", "while", "also", "more", "than", "very",
        "can", "will", "would", "could", "should", "its", "there", "here", "such",
    }
)


@dataclass
class RSTNode:
    """Minimal Mann & Thompson (1988) Rhetorical Structure Theory node."""

    relation: str  # nucleus | elaboration | evidence | contrast | concession | cause | summary
    text: str
    satellites: list["RSTNode"] = field(default_factory=list)


def build_rst_markdown(root: RSTNode) -> str:
    """Render an RST discourse tree into balanced mixed Markdown (prose + list + italic caveat)."""
    blocks: list[str] = []
    if root.text.strip():
        blocks.append(root.text.strip())

    elabs = [s.text.strip() for s in root.satellites if s.relation in {"elaboration", "evidence", "cause"} and s.text.strip()]
    contrasts = [s.text.strip() for s in root.satellites if s.relation in {"contrast", "concession"} and s.text.strip()]
    summaries = [s.text.strip() for s in root.satellites if s.relation == "summary" and s.text.strip()]

    if len(elabs) >= 3:
        blocks.append("\n".join(f"- {item}" for item in elabs))
    elif elabs:
        blocks.append(" ".join(elabs))

    if contrasts:
        blocks.append("*On the other hand:* " + " ".join(contrasts))
    if summaries:
        blocks.append(" ".join(summaries))
    return "\n\n".join(b for b in blocks if b)


def _sentence_entity_roles(sentence: str) -> dict[str, str]:
    """Heuristic grammatical-role assignment (`S` subject-like leading noun, `O` other)."""
    toks = [t.casefold() for t in _WORD_RE.findall(sentence)]
    roles: dict[str, str] = {}
    for idx, tok in enumerate(toks):
        if tok in _STOP:
            continue
        if tok not in roles:
            # Treat tokens in the first 4 content positions as subject-salient (`S`), rest object (`O`).
            roles[tok] = "S" if idx < 4 else "O"
    return roles


def entity_grid_coherence(paragraphs: list[str]) -> float:
    """Barzilay & Lapata (2008) local coherence score over adjacent sentence entity transitions."""
    sents: list[str] = []
    for p in paragraphs:
        for s in _SENT_RE.split(p.strip()):
            if len(s.split()) >= 3:
                sents.append(s)
    if len(sents) < 2:
        return 1.0 if sents else 0.0

    role_maps = [_sentence_entity_roles(s) for s in sents]
    entities: set[str] = set()
    for rm in role_maps:
        entities.update(rm.keys())
    if not entities:
        return 0.0

    # Weight smooth entity transitions (`S->S`, `S->O`, `O->S`, `O->O`) positively.
    weights = {
        ("S", "S"): 1.0,
        ("S", "O"): 0.8,
        ("O", "S"): 0.9,
        ("O", "O"): 0.5,
        ("S", "-"): 0.0,
        ("O", "-"): 0.0,
        ("-", "S"): 0.0,
        ("-", "O"): 0.0,
    }
    trans_counts: Counter[tuple[str, str]] = Counter()
    active_pairs = 0
    for i in range(len(role_maps) - 1):
        a, b = role_maps[i], role_maps[i + 1]
        for ent in entities:
            ra = a.get(ent, "-")
            rb = b.get(ent, "-")
            if ra == "-" and rb == "-":
                continue
            trans_counts[(ra, rb)] += 1
            active_pairs += 1
    if active_pairs == 0:
        return 0.0
    score = sum(cnt * weights.get(pair, 0.0) for pair, cnt in trans_counts.items()) / active_pairs
    return round(max(0.0, min(1.0, score)), 4)


def rank_by_coherence(anchor_paragraph: str, candidates: list[str]) -> list[tuple[str, float]]:
    """Order candidate follow-up paragraphs by highest Barzilay-Lapata transition smoothness."""
    scored = [
        (cand, entity_grid_coherence([anchor_paragraph, cand]))
        for cand in candidates
    ]
    scored.sort(key=lambda kv: (-kv[1], kv[0]))
    return scored


def diff_drafts(draft_a: DraftArtifact, draft_b: DraftArtifact, *, label_a: str = "draft_a", label_b: str = "draft_b") -> str:
    """Produce a readable unified diff between two saved `DraftArtifact` revisions."""
    a_lines = render_draft(draft_a).splitlines(keepends=True)
    b_lines = render_draft(draft_b).splitlines(keepends=True)
    diff = list(difflib.unified_diff(a_lines, b_lines, fromfile=label_a, tofile=label_b))
    if not diff:
        return f"No differences between `{label_a}` and `{label_b}`."
    return "```diff\n" + "".join(diff).rstrip() + "\n```"
