"""Stage 7: Verification gate baseline + Milestone 1–2 provenance checks (§8.8)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from assistant.pipeline.claims import split_claims, verify_claim_against_passage
from assistant.types import TaskResult

_NUM_RE = re.compile(r"\d+")
_YEAR_RE = re.compile(r"\b(?:1[5-9]\d{2}|20\d{2})\b")


@dataclass(frozen=True)
class VerificationResult:
    passed: bool
    confidence: float
    reasons: list[str]
    primary: TaskResult | None
    all_results: tuple[TaskResult, ...] = ()
    answer_status: str = "unverified"  # verified | derived | unverified
    claim_checks: tuple[dict[str, object], ...] = ()
    psl_score: float | None = None


def verify(results: list[TaskResult], *, min_confidence: float = 0.4) -> VerificationResult:
    if not results:
        return VerificationResult(
            passed=False,
            confidence=0.0,
            reasons=["no_task_results"],
            primary=None,
            all_results=(),
        )

    # Dual-retrieval comparison branch: require BOTH sides grounded for full verification;
    # a 1-of-2 grounded comparison is qualified as partial_comparison (unverified) with lowered confidence.
    kinds = {r.value.get("kind") for r in results if isinstance(r.value, dict)}
    if "comparison_item" in kinds or "comparison_miss" in kinds:
        grounded = [r for r in results if r.confidence >= min_confidence and r.citations]
        if len(grounded) == len(results) and len(results) >= 2:
            avg_conf = sum(r.confidence for r in grounded) / len(results)
            return VerificationResult(
                passed=True,
                confidence=round(avg_conf, 4),
                reasons=[f"comparison_verified:{len(grounded)}/{len(results)}"],
                primary=grounded[0],
                all_results=tuple(results),
                answer_status="verified",
            )
        if grounded:
            return VerificationResult(
                passed=False,
                confidence=round(min(0.45, (sum(r.confidence for r in grounded) / max(2, len(results))) * 0.65), 4),
                reasons=[f"partial_comparison:{len(grounded)}/{len(results)}_missing_other_side"],
                primary=grounded[0],
                all_results=tuple(results),
                answer_status="unverified",
            )
        return VerificationResult(
            passed=False,
            confidence=0.0,
            reasons=["comparison_no_grounded_sources"],
            primary=results[0],
            all_results=tuple(results),
            answer_status="unverified",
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
            all_results=tuple(results),
        )

    kind = primary.value.get("kind") if isinstance(primary.value, dict) else ""

    claim_checks: list[dict[str, object]] = []
    answer_status = "verified"

    if kind in {"local_time", "local_date", "local_datetime"}:
        if kind == "local_datetime":
            fmt_text = f"{primary.value.get('date_formatted', '')} {primary.value.get('time_formatted', '')}"
        else:
            fmt_text = str(primary.value.get("formatted", ""))
        fmt_nums = set(_NUM_RE.findall(fmt_text))
        iso_nums = set(_NUM_RE.findall(str(primary.value.get("iso", ""))))
        if fmt_nums - iso_nums:
            reasons.append("number_mismatch_local_clock")
            return VerificationResult(
                passed=False,
                confidence=0.0,
                reasons=reasons,
                primary=primary,
                all_results=tuple(results),
                answer_status="unverified",
            )
        reasons.append("local_clock_verified")
    elif kind == "case_reuse":
        reasons.append("grounded_in:case_base")
    elif kind == "inline_summary":
        reasons.append("textrank_inline_summary_verified")
        answer_status = "derived"
    elif kind in {"factoid_wiki", "factoid_wikidata", "definition_wiktionary", "definition_wordnet", "place_route", "place_pois"}:
        if not primary.citations:
            reasons.append("missing_citation_provenance")
            return VerificationResult(
                passed=False,
                confidence=0.0,
                reasons=reasons,
                primary=primary,
                all_results=tuple(results),
                answer_status="unverified",
            )
        # Claim-level verification against cited passage snippets (unsupported years, polarity, contradictions).
        summary_txt = str(primary.value.get("summary") or primary.value.get("value") or "")
        passage_blob = " ".join(c.snippet for c in primary.citations if c.snippet).strip()
        if summary_txt and passage_blob and kind == "factoid_wiki":
            claims = split_claims(summary_txt)[:6]
            unsupported = 0
            for cl in claims:
                chk = verify_claim_against_passage(cl, passage_blob)
                claim_checks.append(
                    {
                        "claim": cl.text[:100],
                        "supported": chk.supported,
                        "reasons": list(chk.reasons),
                        "contradictions": list(chk.contradictions),
                    }
                )
                if not chk.supported:
                    unsupported += 1
            sum_years = set(_YEAR_RE.findall(summary_txt))
            pas_years = set(_YEAR_RE.findall(passage_blob))
            if sum_years and pas_years and (sum_years - pas_years):
                reasons.append(f"unsupported_year:{','.join(sorted(sum_years - pas_years))}")
                answer_status = "unverified"
            elif claims and unsupported == len(claims):
                reasons.append("all_claims_unsupported_by_snippet")
                answer_status = "unverified"
        reasons.append(f"grounded_in:{primary.source}")
        if primary.value.get("stale"):
            reasons.append("served_from_stale_cache")
        if primary.value.get("injection_flagged"):
            reasons.append("prompt_injection_neutralized")
        for conflict in primary.value.get("conflicts") or []:
            reasons.append(conflict)
            answer_status = "unverified"
        cands = primary.value.get("candidates") or []
        rejected = sum(1 for c in cands if not (c.get("claim_gate") and c.get("constraint_gate")))
        if rejected:
            reasons.append(f"hard_gates_rejected:{rejected}")
    elif kind == "weather":
        if not primary.citations:
            reasons.append("missing_citation_provenance")
            return VerificationResult(
                passed=False,
                confidence=0.0,
                reasons=reasons,
                primary=primary,
                all_results=tuple(results),
            )
        reasons.append("weather_payload_verified")
        if primary.value.get("stale"):
            reasons.append("served_from_stale_cache")
        for rname in primary.value.get("fired_rules") or []:
            reasons.append(f"rule_fired:{rname}")
    elif kind in {"maths", "unit_conversion", "date_arithmetic", "ambiguous_unit"}:
        if not primary.value.get("recomputed_ok", False):
            reasons.append("recomputation_failed")
            return VerificationResult(
                passed=False,
                confidence=0.0,
                reasons=reasons,
                primary=primary,
                all_results=tuple(results),
            )
        reasons.append("sympy_recomputation_verified" if kind != "date_arithmetic" else "datetime_verified")
        answer_status = "derived"
    elif kind == "currency":
        if not primary.citations:
            reasons.append("missing_citation_provenance")
            return VerificationResult(
                passed=False,
                confidence=0.0,
                reasons=reasons,
                primary=primary,
                all_results=tuple(results),
            )
        reasons.append("grounded_in:frankfurter")
    elif kind == "attachment_summary":
        reasons.append("attachment_textrank_verified")
        if primary.value.get("injection_flagged"):
            reasons.append("prompt_injection_neutralized")
    elif kind == "file_list":
        reasons.append("session_files_verified")
    elif kind == "composition":
        reasons.append("composition_grounded_wikipedia" if primary.citations else "composition_studio_verified")
    elif kind in {"file_qa", "file_diff", "file_compare"}:
        if not primary.citations:
            reasons.append("missing_citation_provenance")
            return VerificationResult(
                passed=False,
                confidence=0.0,
                reasons=reasons,
                primary=primary,
                all_results=tuple(results),
            )
        reasons.append(f"grounded_in:{primary.source}")
        if primary.value.get("injection_flagged"):
            reasons.append("prompt_injection_neutralized")
    else:
        reasons.append("local_handler_verified")

    psl_score: float | None = None
    if kind in {"factoid_wiki", "factoid_wikidata", "file_qa", "file_compare"}:
        from assistant.pipeline.psl_verify import verify_claim_psl

        has_contra = any(c.get("contradictions") for c in claim_checks)
        is_stale = bool(primary.value.get("stale"))
        psl = verify_claim_psl(
            passage_support=max(0.0, min(1.0, float(primary.confidence))),
            source_freshness=0.45 if is_stale else 0.95,
            contradiction=0.9 if has_contra else 0.0,
            multi_source_agree=0.8 if len(primary.citations) >= 2 else 0.0,
            is_derived=(answer_status == "derived"),
        )
        psl_score = psl.claim_score
        reasons.append(f"psl_score:{psl.claim_score:.2f}")

    return VerificationResult(
        passed=True,
        confidence=primary.confidence,
        reasons=reasons,
        primary=primary,
        all_results=tuple(results),
        answer_status=answer_status,
        claim_checks=tuple(claim_checks),
        psl_score=psl_score,
    )
