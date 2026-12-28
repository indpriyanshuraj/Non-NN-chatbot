"""Specialised deterministic reasoning engines (Sarvam Phase 2 §5).

Separates domain-specific reasoning instead of pushing everything through one generic rule loop:
- TemporalEngine: chronological ordering & year/duration intervals
- SpatialEngine: transitive containment (`located_in`) checks
- DecisionEngine: transparent weighted criterion scoring over explicit alternatives
- CausalEngine: multi-hop cause-effect chaining preserving uncertainty & correlation caveat
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_YEAR_RE = re.compile(r"\b(1[0-9]{3}|20[0-9]{2})\b")


@dataclass
class EngineOutput:
    engine: str
    summary: str
    steps: list[str] = field(default_factory=list)
    confidence: float = 0.0
    status: str = "derived"  # verified | derived | unverified


class TemporalEngine:
    """Chronological ordering and duration reasoning from dated facts."""

    @staticmethod
    def compare_events(
        event_a: str,
        year_a: int | None,
        event_b: str,
        year_b: int | None,
    ) -> EngineOutput | None:
        if year_a is None or year_b is None:
            return None
        diff = abs(year_a - year_b)
        if year_a < year_b:
            rel = f"**{event_a}** (`{year_a}`) occurred **{diff} year{'s' if diff != 1 else ''} before** **{event_b}** (`{year_b}`)."
        elif year_a > year_b:
            rel = f"**{event_a}** (`{year_a}`) occurred **{diff} year{'s' if diff != 1 else ''} after** **{event_b}** (`{year_b}`)."
        else:
            rel = f"**{event_a}** and **{event_b}** occurred in the same year (**`{year_a}`**)."
        return EngineOutput(
            engine="temporal",
            summary=rel,
            steps=[
                f"Extracted `{event_a}` = `{year_a}` and `{event_b}` = `{year_b}`.",
                f"Computed interval `|{year_a} - {year_b}| = {diff}` year(s).",
            ],
            confidence=0.88,
            status="derived",
        )

    @staticmethod
    def extract_year(text: str) -> int | None:
        m = _YEAR_RE.search(text or "")
        return int(m.group(1)) if m else None


class SpatialEngine:
    """Transitive spatial containment checks (`A located_in B` and `B located_in C` -> `A in C`)."""

    @staticmethod
    def check_containment(
        entity: str,
        container: str,
        edges: list[tuple[str, str]],
        *,
        max_depth: int = 5,
    ) -> EngineOutput | None:
        if not entity or not container or not edges:
            return None
        adj: dict[str, list[str]] = {}
        for a, b in edges:
            adj.setdefault(a.casefold(), []).append(b)
        target = container.casefold()
        queue: list[tuple[str, list[str]]] = [(entity, [entity])]
        visited = {entity.casefold()}
        while queue:
            cur, path = queue.pop(0)
            if len(path) - 1 >= max_depth:
                continue
            for nxt in adj.get(cur.casefold(), []):
                if nxt.casefold() == target:
                    chain = " → ".join(f"**{p}**" for p in path + [nxt])
                    return EngineOutput(
                        engine="spatial",
                        summary=f"Yes — {entity} is within {nxt} via containment chain: {chain}.",
                        steps=[f"Traversed `located_in` graph ({len(path)} hop(s))."],
                        confidence=0.86,
                        status="derived",
                    )
                if nxt.casefold() not in visited:
                    visited.add(nxt.casefold())
                    queue.append((nxt, path + [nxt]))
        return None


class DecisionEngine:
    """Transparent weighted-criterion scoring matrix over alternatives."""

    @staticmethod
    def evaluate(
        option_a: str,
        option_b: str,
        criteria: list[str],
        evidence_a: dict[str, float] | None = None,
        evidence_b: dict[str, float] | None = None,
    ) -> EngineOutput:
        crits = criteria or ["cost", "performance", "reliability"]
        sa = evidence_a or {}
        sb = evidence_b or {}
        rows = [
            f"| Criterion | `{option_a}` | `{option_b}` |",
            "|---|---|---|",
        ]
        tot_a = 0.0
        tot_b = 0.0
        scored_any = False
        for c in crits[:5]:
            va = sa.get(c)
            vb = sb.get(c)
            if va is not None and vb is not None:
                scored_any = True
                tot_a += va
                tot_b += vb
                rows.append(f"| **{c.title()}** | `{va:g}` | `{vb:g}` |")
            else:
                rows.append(f"| **{c.title()}** | *unscored* | *unscored* |")

        if scored_any:
            winner = option_a if tot_a > tot_b else (option_b if tot_b > tot_a else "Tie")
            verdict = (
                f"Weighted sum over scored evidence criteria: **`{option_a}` = `{tot_a:g}`**, **`{option_b}` = `{tot_b:g}`** → **{winner}** leads."
            )
            conf = 0.72
            status = "derived"
        else:
            verdict = (
                f"No numeric scores were supplied for `{option_a}` vs `{option_b}`, so I won't invent ratings. "
                f"Rank **{', '.join(c.title() for c in crits[:3])}** or paste constraints/specs and I'll compute the weighted trade-off."
            )
            conf = 0.45
            status = "unverified"

        return EngineOutput(
            engine="decision",
            summary="\n".join(rows) + "\n\n" + verdict,
            steps=[f"Evaluated criteria: {', '.join(crits[:5])}.", f"Numeric evidence present: {scored_any}."],
            confidence=conf,
            status=status,
        )


class CausalEngine:
    """Multi-hop cause-effect chaining that preserves uncertainty and distinguishes correlation."""

    @staticmethod
    def chain_indirect(edges: list[tuple[str, str, float]], *, max_hops: int = 3) -> list[tuple[str, str, float, list[str]]]:
        """Return `(src, dst, attenuated_conf, path)` for indirect causal chains."""
        adj: dict[str, list[tuple[str, float]]] = {}
        for a, b, conf in edges:
            adj.setdefault(a.casefold(), []).append((b, conf))

        derived: list[tuple[str, str, float, list[str]]] = []
        seen: set[tuple[str, str]] = set()
        for start, _, start_c in edges:
            stack: list[tuple[str, float, list[str]]] = [(start, 1.0, [start])]
            while stack:
                node, acc, path = stack.pop()
                if len(path) - 1 >= max_hops:
                    continue
                for nxt, ec in adj.get(node.casefold(), []):
                    if nxt.casefold() in {p.casefold() for p in path}:
                        continue
                    new_conf = round(acc * ec * 0.85, 3)
                    new_path = path + [nxt]
                    if len(new_path) >= 3:
                        key = (start.casefold(), nxt.casefold())
                        if key not in seen:
                            seen.add(key)
                            derived.append((start, nxt, new_conf, new_path))
                    stack.append((nxt, new_conf, new_path))
        return derived[:8]
