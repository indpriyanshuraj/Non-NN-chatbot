"""Query-local Probabilistic Soft Logic / Hinge-Loss MRF (Bach, Broecheler, Huang & Getoor).

Replaces ad-hoc verification thresholds and #P-complete MLNs with fast convex
MAP optimization over continuous truth values in [0, 1] using Lukasiewicz t-norms.
Scoped to query-local subgraphs (<= 50 atoms, < 2 ms).
"""

from __future__ import annotations

from dataclasses import dataclass


def lukasiewicz_and(a: float, b: float) -> float:
    return max(0.0, a + b - 1.0)


def lukasiewicz_or(a: float, b: float) -> float:
    return min(1.0, a + b)


def lukasiewicz_not(a: float) -> float:
    return 1.0 - a


@dataclass(frozen=True)
class SoftRule:
    """Weighted Horn-style soft rule: body_atoms => head_atom (or negated head)."""

    name: str
    weight: float
    body: tuple[str, ...]
    head: str
    negate_head: bool = False


@dataclass
class PSLResult:
    truth_values: dict[str, float]
    claim_score: float
    status: str  # verified | derived | unverified
    fired_rules: list[str]
    iterations: int


def solve_hl_mrf(
    priors: dict[str, float],
    rules: list[SoftRule],
    *,
    observed: set[str] | None = None,
    max_iters: int = 80,
    lr: float = 0.12,
) -> tuple[dict[str, float], int]:
    """Projected gradient descent over convex Hinge-Loss MRF energy on [0, 1]^n."""
    obs = set(observed or ())
    vals: dict[str, float] = {k: max(0.0, min(1.0, float(v))) for k, v in priors.items()}
    for r in rules:
        for a in r.body:
            vals.setdefault(a, 0.0)
        vals.setdefault(r.head, 0.5)

    # Prior anchor pulls unobserved atoms gently toward initial prior if supplied.
    anchors = {k: v for k, v in priors.items() if k not in obs}
    free_atoms = [a for a in vals if a not in obs]
    if not free_atoms:
        return vals, 0

    for it in range(1, max_iters + 1):
        grads: dict[str, float] = {a: 0.0 for a in free_atoms}
        for atom, anch in anchors.items():
            grads[atom] += 0.35 * (vals[atom] - anch)

        for rule in rules:
            if not rule.body:
                continue
            body_val = vals[rule.body[0]]
            for b in rule.body[1:]:
                body_val = lukasiewicz_and(body_val, vals[b])
            head_eff = lukasiewicz_not(vals[rule.head]) if rule.negate_head else vals[rule.head]
            # Distance to satisfaction of (body => head_eff): max(0, body - head_eff)
            dist = body_val - head_eff
            if dist <= 0.0:
                continue
            # Subgradient of w * dist^2 (squared hinge loss ensures smooth convex convergence!)
            coeff = 2.0 * rule.weight * dist
            if rule.head in grads:
                grads[rule.head] += coeff if rule.negate_head else -coeff
            if body_val > 0.0:
                for b in rule.body:
                    if b in grads:
                        grads[b] += coeff

        max_delta = 0.0
        for a in free_atoms:
            new_v = max(0.0, min(1.0, vals[a] - lr * grads[a]))
            max_delta = max(max_delta, abs(new_v - vals[a]))
            vals[a] = new_v
        if max_delta < 1e-4:
            return vals, it
    return vals, max_iters


def verify_claim_psl(
    *,
    passage_support: float,
    source_freshness: float = 0.9,
    contradiction: float = 0.0,
    user_correction: float = 0.0,
    multi_source_agree: float = 0.0,
    is_derived: bool = False,
) -> PSLResult:
    """Compute calibrated claim truth score in [0, 1] unifying support, freshness, conflicts & corrections."""
    priors = {
        "supported": passage_support,
        "fresh": source_freshness,
        "contradicted": contradiction,
        "user_corrected": user_correction,
        "corroborated": multi_source_agree,
        "derived_step": 1.0 if is_derived else 0.0,
        "accepted": 0.5 * passage_support,
    }
    observed = {"supported", "fresh", "contradicted", "user_corrected", "corroborated", "derived_step"}
    rules = [
        SoftRule("support_and_fresh", 2.4, ("supported", "fresh"), "accepted"),
        SoftRule("corroboration_boost", 1.2, ("supported", "corroborated"), "accepted"),
        SoftRule("contradiction_penalty", 3.2, ("contradicted",), "accepted", negate_head=True),
        SoftRule("user_correction_override", 4.0, ("user_corrected",), "accepted"),
        SoftRule("derived_discount", 0.6, ("derived_step",), "accepted", negate_head=True),
    ]
    vals, iters = solve_hl_mrf(priors, rules, observed=observed)
    score = round(vals["accepted"], 4)
    fired = [
        r.name
        for r in rules
        if all(vals[b] >= 0.4 for b in r.body)
    ]
    if user_correction >= 0.8:
        status = "verified"
    elif contradiction >= 0.6 or score < 0.42:
        status = "unverified"
    elif is_derived or score < 0.68:
        status = "derived"
    else:
        status = "verified"
    return PSLResult(
        truth_values={k: round(v, 4) for k, v in vals.items()},
        claim_score=score,
        status=status,
        fired_rules=fired,
        iterations=iters,
    )
