"""Offline batch ILP / Meta-Interpretive Learning (Metagol-style) rule proposer (Phase D).

Strictly offline & human-reviewed: searches 3 Horn metarules (`chain`, `trans`, `inverse`)
over curated relational triples and reports support, coverage, and precision. NEVER mutates
runtime SymbolicEngine rules automatically.

Usage:
    python3 scripts/induce_rules.py --triples path/to/triples.json
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Triple:
    subj: str
    rel: str
    obj: str


@dataclass(frozen=True)
class CandidateRule:
    metarule: str
    head_rel: str
    body: str
    support: int
    total_body: int
    precision: float


def induce_metarules(triples: list[Triple], *, min_support: int = 2, min_precision: float = 0.6) -> list[CandidateRule]:
    """Search `trans`, `inverse`, and `chain` metarules over grounded `(subj, rel, obj)` triples."""
    by_rel: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for t in triples:
        by_rel[t.rel].add((t.subj, t.obj))
    rels = sorted(by_rel.keys())
    candidates: list[CandidateRule] = []

    # 1. Transitivity: R(X, Z) :- R(X, Y), R(Y, Z)
    for r in rels:
        pairs = by_rel[r]
        adj: dict[str, set[str]] = defaultdict(set)
        for a, b in pairs:
            adj[a].add(b)
        body_hits: set[tuple[str, str]] = set()
        for a, b in pairs:
            for c in adj.get(b, ()):
                if a != c:
                    body_hits.add((a, c))
        if not body_hits:
            continue
        sup = len(body_hits & pairs)
        prec = sup / len(body_hits)
        if sup >= min_support and prec >= min_precision:
            candidates.append(CandidateRule("trans", r, f"{r}(X, Y), {r}(Y, Z)", sup, len(body_hits), round(prec, 3)))

    # 2. Inverse: H(X, Y) :- B(Y, X)
    for h in rels:
        hp = by_rel[h]
        for b in rels:
            if h == b:
                continue
            inv_hits = {(y, x) for x, y in by_rel[b]}
            sup = len(inv_hits & hp)
            if not inv_hits:
                continue
            prec = sup / len(inv_hits)
            if sup >= min_support and prec >= min_precision:
                candidates.append(CandidateRule("inverse", h, f"{b}(Y, X)", sup, len(inv_hits), round(prec, 3)))

    # 3. Chain: H(X, Z) :- R1(X, Y), R2(Y, Z)
    for r1 in rels:
        adj1: dict[str, set[str]] = defaultdict(set)
        for a, b in by_rel[r1]:
            adj1[a].add(b)
        for r2 in rels:
            if r1 == r2:
                continue
            adj2: dict[str, set[str]] = defaultdict(set)
            for b, c in by_rel[r2]:
                adj2[b].add(c)
            body_pairs: set[tuple[str, str]] = set()
            for a, mids in adj1.items():
                for m in mids:
                    for c in adj2.get(m, ()):
                        if a != c:
                            body_pairs.add((a, c))
            if not body_pairs:
                continue
            for h in rels:
                if h in {r1, r2}:
                    continue
                sup = len(body_pairs & by_rel[h])
                prec = sup / len(body_pairs)
                if sup >= min_support and prec >= min_precision:
                    candidates.append(
                        CandidateRule("chain", h, f"{r1}(X, Y), {r2}(Y, Z)", sup, len(body_pairs), round(prec, 3))
                    )

    candidates.sort(key=lambda c: (-c.precision, -c.support, c.head_rel))
    return candidates


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Offline Metagol-style ILP Horn rule proposer (human review required).")
    p.add_argument("--triples", type=Path, required=True, help="JSON list of [subj, rel, obj]")
    p.add_argument("--min-support", type=int, default=2)
    p.add_argument("--min-precision", type=float, default=0.6)
    args = p.parse_args(argv)

    raw = json.loads(args.triples.read_text(encoding="utf-8"))
    triples = [Triple(str(x[0]), str(x[1]), str(x[2])) for x in raw]
    rules = induce_metarules(triples, min_support=args.min_support, min_precision=args.min_precision)
    print(json.dumps([r.__dict__ for r in rules], indent=2))


if __name__ == "__main__":
    main()
