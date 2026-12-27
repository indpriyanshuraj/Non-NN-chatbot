"""Bounded symbolic inference layer over typed IR fact tuples (build-plan §9.4).

Implements:
- Typed fact tuples: (entity, relation, value, source, confidence)
- Forward chaining with strict depth cap (3–5 iterations)
- Backward chaining for yes/no goal queries
- Constraint propagation check
- Contradiction detection preferring higher-priority sources
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

SOURCE_PRIORITY: dict[str, int] = {
    "user_explicit": 100,
    "sympy": 95,
    "local_clock": 95,
    "wikidata": 90,
    "open_meteo": 85,
    "wiktionary": 85,
    "wikipedia_summary": 80,
    "wikipedia_extract": 78,
    "wikipedia_search": 70,
    "wordnet_lite": 68,
    "rule_derived": 60,
    "stale_cache": 50,
}


@dataclass(frozen=True)
class FactTuple:
    entity: str
    relation: str
    value: str
    source: str
    confidence: float

    def key(self) -> tuple[str, str, str]:
        return (self.entity.casefold(), self.relation.casefold(), self.value.casefold())


@dataclass
class InferenceResult:
    facts: list[FactTuple] = field(default_factory=list)
    derived: list[FactTuple] = field(default_factory=list)
    fired_rules: list[str] = field(default_factory=list)
    contradictions: list[str] = field(default_factory=list)


RuleFn = Callable[[list[FactTuple]], list[FactTuple]]


def _default_rules() -> list[tuple[str, RuleFn]]:
    def umbrella_rule(facts: list[FactTuple]) -> list[FactTuple]:
        out: list[FactTuple] = []
        for f in facts:
            if f.relation == "precip_prob_max":
                try:
                    prob = float(f.value)
                except ValueError:
                    continue
                if prob >= 50:
                    out.append(FactTuple(f.entity, "advice", "carry_umbrella", "rule_derived", round(f.confidence * 0.9, 3)))
                elif prob < 20:
                    out.append(FactTuple(f.entity, "advice", "umbrella_unlikely_needed", "rule_derived", round(f.confidence * 0.9, 3)))
        return out

    def overheating_rule(facts: list[FactTuple]) -> list[FactTuple]:
        by_ent: dict[str, set[str]] = {}
        for f in facts:
            by_ent.setdefault(f.entity.casefold(), set()).add(f"{f.relation}={f.value.casefold()}")
        out: list[FactTuple] = []
        for ent, props in by_ent.items():
            if "state=charging" in props and "symptom=overheating" in props:
                out.append(FactTuple(ent, "possible_cause", "charging", "rule_derived", 0.72))
        return out

    def transitive_located_in(facts: list[FactTuple]) -> list[FactTuple]:
        loc_edges = [f for f in facts if f.relation == "located_in"]
        out: list[FactTuple] = []
        for a in loc_edges:
            for b in loc_edges:
                if a.value.casefold() == b.entity.casefold() and a.entity.casefold() != b.value.casefold():
                    out.append(
                        FactTuple(
                            a.entity,
                            "located_in",
                            b.value,
                            "rule_derived",
                            round(min(a.confidence, b.confidence) * 0.95, 3),
                        )
                    )
        return out

    return [
        ("umbrella_from_precip", umbrella_rule),
        ("charging_overheating_cause", overheating_rule),
        ("transitive_located_in", transitive_located_in),
    ]


class SymbolicEngine:
    """Bounded forward/backward chaining rule engine with conflict detection."""

    def __init__(self, *, max_depth: int = 4) -> None:
        self.max_depth = max(1, min(5, max_depth))
        self.rules = _default_rules()

    def detect_contradictions(self, facts: list[FactTuple]) -> list[str]:
        """Single-valued relations holding conflicting values prefer highest-priority source."""
        single_valued = {"capital", "atomic_number", "chemical_symbol", "advice"}
        grouped: dict[tuple[str, str], list[FactTuple]] = {}
        for f in facts:
            if f.relation in single_valued:
                grouped.setdefault((f.entity.casefold(), f.relation.casefold()), []).append(f)

        issues: list[str] = []
        for (ent, rel), items in grouped.items():
            distinct_vals = {it.value.casefold() for it in items}
            if len(distinct_vals) > 1:
                winner = max(items, key=lambda x: (SOURCE_PRIORITY.get(x.source, 0), x.confidence))
                others = sorted({it.value for it in items if it.value.casefold() != winner.value.casefold()})
                issues.append(
                    f"conflict({ent}.{rel}): keeping {winner.source}='{winner.value}' over {others}"
                )
        return issues

    def forward_chain(self, seed_facts: list[FactTuple]) -> InferenceResult:
        facts = list(seed_facts)
        seen = {f.key() for f in facts}
        derived: list[FactTuple] = []
        fired: list[str] = []

        for _ in range(self.max_depth):
            added_any = False
            for rule_name, rule_fn in self.rules:
                for new_fact in rule_fn(facts):
                    if new_fact.key() not in seen:
                        seen.add(new_fact.key())
                        facts.append(new_fact)
                        derived.append(new_fact)
                        fired.append(rule_name)
                        added_any = True
            if not added_any:
                break

        return InferenceResult(
            facts=facts,
            derived=derived,
            fired_rules=list(dict.fromkeys(fired)),
            contradictions=self.detect_contradictions(facts),
        )

    def backward_chain(
        self,
        goal_entity: str,
        goal_relation: str,
        goal_value: str,
        seed_facts: list[FactTuple],
    ) -> tuple[bool, list[str]]:
        """Check whether goal tuple is satisfied directly or via bounded rule derivation."""
        target = (goal_entity.casefold(), goal_relation.casefold(), goal_value.casefold())
        for f in seed_facts:
            if f.key() == target:
                return True, [f"direct:{f.source}"]
        res = self.forward_chain(seed_facts)
        for f in res.derived:
            if f.key() == target:
                return True, [f"derived:{r}" for r in res.fired_rules]
        return False, ["goal_not_satisfied"]


def propagate_constraints(constraints: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Narrow compatible numeric/length constraints or report conflicts."""
    narrowed = dict(constraints)
    conflicts: list[str] = []
    min_w = narrowed.get("min_words")
    max_w = narrowed.get("max_words")
    if isinstance(min_w, int) and isinstance(max_w, int) and min_w > max_w:
        conflicts.append(f"min_words ({min_w}) > max_words ({max_w})")
    return narrowed, conflicts
