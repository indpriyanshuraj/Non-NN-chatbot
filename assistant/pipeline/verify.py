"""Stage 7: Verification gate baseline + Milestone 1 provenance checks (§8.8)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from assistant.types import TaskResult

_NUM_RE = re.compile(r"\d+")


@dataclass(frozen=True)
class VerificationResult:
    passed: bool
    confidence: float
    reasons: list[str]
    primary: TaskResult | None


def verify(results: list[TaskResult], *, min_confidence: float = 0.4) -> VerificationResult:
    if not results:
        return VerificationResult(
            passed=False,
            confidence=0.0,
            reasons=["no_task_results"],
            primary=None,
        )

    primary = results[0]
    reasons: list[str] = []

    if primary.confidence < min_confidence:
        reasons.append(f"below_confidence_threshold:{primary.confidence:.2f}<{min_confidence:.2f}")
        kind = primary.value.get("kind") if isinstance(primary.value, dict) else ""
        if kind == "not_wired":
            reasons.append("adapter_not_wired_honest_abstain")
        elif kind == "source_unavailable":
            reasons.append("upstream_source_unavailable")
        elif kind == "not_found":
            reasons.append("retrieval_miss")
        else:
            reasons.append("honest_abstain")
        return VerificationResult(
            passed=False,
            confidence=primary.confidence,
            reasons=reasons,
            primary=primary,
        )

    kind = primary.value.get("kind") if isinstance(primary.value, dict) else ""

    if kind in {"local_time", "local_date"}:
        fmt_nums = set(_NUM_RE.findall(str(primary.value.get("formatted", ""))))
        iso_nums = set(_NUM_RE.findall(str(primary.value.get("iso", ""))))
        if fmt_nums - iso_nums:
            reasons.append("number_mismatch_local_clock")
            return VerificationResult(
                passed=False,
                confidence=0.0,
                reasons=reasons,
                primary=primary,
            )
        reasons.append("local_clock_verified")
    elif kind in {"factoid_wiki", "factoid_wikidata"}:
        if not primary.citations:
            reasons.append("missing_citation_provenance")
            return VerificationResult(
                passed=False,
                confidence=0.0,
                reasons=reasons,
                primary=primary,
            )
        reasons.append(f"grounded_in:{primary.source}")
        if primary.value.get("stale"):
            reasons.append("served_from_stale_cache")
    elif kind == "weather":
        if not primary.citations:
            reasons.append("missing_citation_provenance")
            return VerificationResult(
                passed=False,
                confidence=0.0,
                reasons=reasons,
                primary=primary,
            )
        reasons.append("weather_payload_verified")
        if primary.value.get("stale"):
            reasons.append("served_from_stale_cache")
    else:
        reasons.append("local_handler_verified")

    return VerificationResult(
        passed=True,
        confidence=primary.confidence,
        reasons=reasons,
        primary=primary,
    )
