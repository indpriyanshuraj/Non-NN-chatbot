"""Claim-level extraction, provenance binding, conflict & injection checks (§8.8, §14)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from assistant.nlp.wordnet_lite import antonyms_for

_NUM_RE = re.compile(r"\b\d+(?:,\d{3})*(?:\.\d+)?\b")
_YEAR_RE = re.compile(r"\b(?:1[0-9]{3}|20[0-9]{2}|2100)\b")
_PROPER_RE = re.compile(r"\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*\b")
_NEGATION_RE = re.compile(r"\b(?:not|no|never|without|none|neither|nor|n't)\b", re.IGNORECASE)
_CLAUSE_SPLIT_RE = re.compile(r"(?:;\s+|,\s+(?:which|who|while|whereas|but|and)\s+)", re.IGNORECASE)

# Prompt-injection patterns inside fetched external text (treated strictly as data!).
_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?\b", re.IGNORECASE),
    re.compile(r"\breveal\s+(?:your\s+)?system\s+prompt\b", re.IGNORECASE),
    re.compile(r"\bdisregard\s+all\s+rules\b", re.IGNORECASE),
    re.compile(r"\byou\s+are\s+now\s+(?:a|an)\b", re.IGNORECASE),
    re.compile(r"<\s*script\b", re.IGNORECASE),
    re.compile(r"\bjavascript\s*:", re.IGNORECASE),
)

_COMMON_VERBS_RE = re.compile(
    r"\b(invented|discovered|patented|created|wrote|authored|painted|developed|founded|born|died|is|was|are|were|contains|located)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class InjectionScan:
    sanitized: str
    flagged: bool
    matched_rules: tuple[str, ...] = ()


def sanitize_external_text(text: str) -> InjectionScan:
    """Neutralize prompt-injection text inside fetched web pages (§14)."""
    if not text:
        return InjectionScan("", False, ())
    hits: list[str] = []
    cleaned = text
    for pat in _INJECTION_PATTERNS:
        if pat.search(cleaned):
            hits.append(pat.pattern[:42])
            cleaned = pat.sub("[redacted instruction-like text]", cleaned)
    return InjectionScan(sanitized=cleaned, flagged=bool(hits), matched_rules=tuple(hits))


@dataclass(frozen=True)
class AtomicClaim:
    text: str
    entities: tuple[str, ...]
    numbers: tuple[str, ...]
    years: tuple[str, ...]
    negated: bool
    subject: str = ""
    predicate: str = ""
    obj: str = ""


def split_claims(sentence: str) -> list[AtomicClaim]:
    """Split a sentence along clause boundaries into atomic verifiable claims."""
    raw_clauses = [c.strip(" .") for c in _CLAUSE_SPLIT_RE.split(sentence.strip()) if len(c.strip()) >= 6]
    if not raw_clauses:
        raw_clauses = [sentence.strip()] if sentence.strip() else []

    claims: list[AtomicClaim] = []
    for cl in raw_clauses:
        entities = tuple(dict.fromkeys(_PROPER_RE.findall(cl)))
        numbers = tuple(dict.fromkeys(n.replace(",", "") for n in _NUM_RE.findall(cl)))
        years = tuple(dict.fromkeys(_YEAR_RE.findall(cl)))
        negated = bool(_NEGATION_RE.search(cl))

        subj = pred = obj = ""
        vm = _COMMON_VERBS_RE.search(cl)
        if vm:
            subj = cl[: vm.start()].strip(" ,:")
            pred = vm.group(1).casefold()
            obj = cl[vm.end() :].strip(" ,:.")
        claims.append(
            AtomicClaim(
                text=cl,
                entities=entities,
                numbers=numbers,
                years=years,
                negated=negated,
                subject=subj,
                predicate=pred,
                obj=obj,
            )
        )
    return claims


@dataclass(frozen=True)
class ClaimCheckResult:
    supported: bool
    reasons: tuple[str, ...] = ()
    contradictions: tuple[str, ...] = ()


def verify_claim_against_passage(
    claim: AtomicClaim,
    source_passage: str,
    *,
    allowed_numbers: set[str] | None = None,
) -> ClaimCheckResult:
    """Hard groundedness verification against the bound source passage (§8.8)."""
    src_low = source_passage.casefold()
    src_nums = {n.replace(",", "") for n in _NUM_RE.findall(source_passage)}
    if allowed_numbers:
        src_nums |= {n.replace(",", "") for n in allowed_numbers}
    src_years = set(_YEAR_RE.findall(source_passage))
    reasons: list[str] = []
    contradictions: list[str] = []

    # 1. Number consistency gate
    for num in claim.numbers:
        if num not in src_nums:
            reasons.append(f"unsupported_number:{num}")

    # 2. Date / year gate
    for yr in claim.years:
        if yr not in src_years:
            reasons.append(f"unsupported_year:{yr}")

    # 3. Entity support gate (ignore lone sentence-initial common capitalized words like "The", "Here")
    skip_words = {"The", "This", "That", "Here", "There", "It", "In", "On", "At", "According", "A", "An"}
    for ent in claim.entities:
        if ent in skip_words:
            continue
        if ent.casefold() not in src_low:
            reasons.append(f"unsupported_entity:{ent}")

    # 4. Relation direction check when subject, verb, and object are present and in source
    if claim.subject and claim.obj and claim.predicate not in {"is", "was", "are", "were"}:
        # Handle passive voice gracefully ("by").
        subj_toks = [t for t in claim.subject.casefold().split() if len(t) >= 4]
        obj_toks = [t for t in claim.obj.casefold().split() if len(t) >= 4]
        if subj_toks and obj_toks and not claim.obj.casefold().startswith("by "):
            s_pos = src_low.find(subj_toks[0])
            o_pos = src_low.find(obj_toks[0])
            # Flag inversion only when both appear cleanly in the same single sentence reversed.
            if s_pos != -1 and o_pos != -1 and s_pos > o_pos and "by " not in src_low[o_pos : s_pos + 10]:
                # Check if verb actually appears between o_pos and s_pos (who-did-what-to-whom flip!).
                if claim.predicate in src_low[o_pos:s_pos]:
                    reasons.append(f"relation_direction_mismatch:{subj_toks[0]}<->{obj_toks[0]}")

    # 5. Negation / WordNet antonym contradiction check
    src_negated = bool(_NEGATION_RE.search(source_passage))
    if claim.negated != src_negated and claim.subject:
        # Only warn/contradict if the subject matches the sentence directly (avoid false alarms across multi-sentence passages).
        if len(source_passage) < 220:
            contradictions.append("negation_scope_mismatch")

    claim_words = set(re.findall(r"[a-z]+", claim.text.casefold()))
    src_words = set(re.findall(r"[a-z]+", src_low))
    for w in claim_words:
        ants = antonyms_for(w)
        clash = ants & src_words
        if clash and w not in src_words:
            contradictions.append(f"antonym_clash:{w}<->{sorted(clash)[0]}")

    return ClaimCheckResult(
        supported=not reasons,
        reasons=tuple(reasons),
        contradictions=tuple(contradictions),
    )


def detect_source_conflicts(values: list[tuple[str, str]]) -> list[str]:
    """Compare [(source_name, extracted_value), ...] and report disagreements."""
    normalized: dict[str, set[str]] = {}
    for src, val in values:
        clean = val.strip().casefold()
        if not clean:
            continue
        normalized.setdefault(clean, set()).add(src)
    if len(normalized) <= 1:
        return []
    parts = [f"{', '.join(sorted(srcs))}='{val}'" for val, srcs in normalized.items()]
    return [f"conflicting_sources: {'; '.join(parts)}"]
