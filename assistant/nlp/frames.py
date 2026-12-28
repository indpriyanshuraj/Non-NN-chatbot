"""Compositional semantic frame extraction (Sarvam Phase 2).

Breaks complex multi-clause questions into explicit structured fields:
  - entity: primary subject ("Minecraft")
  - condition: antecedent / event ("updates = stopped")
  - subject: affected target ("modding community")
  - question: normalized goal ("survival", "importance", "causal_effect", ...)
  - constraints: explicit criteria ("cost", "speed", "offline", ...)
  - required_reasoning: specialized engines to invoke
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_IF_CLAUSE_RE = re.compile(
    r"\bif\s+(.+?)\s+(stopped|stops|ended|ends|disappeared|disappears|failed|fails|doubled|doubles|tripled|triples|shut\s+down|lost|removed|dropped)\b([^,?.!]*)[,;]?\s*(.+)?$",
    re.IGNORECASE,
)
_WOULD_SURVIVE_RE = re.compile(
    r"\bwould\s+(?:its|their|the)?\s*([A-Za-z][A-Za-z0-9\s\-]{1,40}?)\s+(survive|continue|collapse|grow|fail|work|still\s+work|break|drop|rise)\b",
    re.IGNORECASE,
)
_IMPORTANCE_RE = re.compile(
    r"\bwhat\s+made\s+(.+?)\s+(?:important|useful|famous|popular|significant)\b(?:\s+for\s+([A-Za-z\s]{2,30}))?",
    re.IGNORECASE,
)
_BEFORE_AFTER_RE = re.compile(
    r"\b(?:did|was|happened)\s+(.+?)\s+(before|after)\s+(.+?)[?.!]*$",
    re.IGNORECASE,
)
_LOCATED_TRANS_RE = re.compile(
    r"\b[Ii]s\s+([A-Z][A-Za-z\s]{1,30}?)\s+(?:in|inside|part\s+of|located\s+in)\s+([A-Z][A-Za-z\s]{1,30}?)[?.!]*$"
)
_DECISION_OPTS_RE = re.compile(
    r"\b(?:should\s+(?:i|we)\s+(?:choose|pick|use|buy|learn|switch\s+to)?\s*(.+?)\s+(?:or|instead\s+of)\s+([^?.!]+)"
    r"|between\s+(.+?)\s+and\s+([^,?.!]+),\s*which\s+(?:should\s+(?:i|we)\s+\w+|is\s+better)"
    r"|is\s+(.+?)\s+preferable\s+to\s+([^?.!]+)"
    r"|which\s+is\s+better[,:\s]+(.+?)\s+or\s+([^?.!]+)"
    r"|advantages?\s+does\s+(.+?)\s+have\s+over\s+([^?.!]+))",
    re.IGNORECASE,
)
_CRITERIA_KEYWORDS: dict[str, tuple[str, ...]] = {
    "cost": ("cheap", "cost", "price", "budget", "affordable", "expensive", "free"),
    "performance": ("fast", "speed", "latency", "performance", "quick", "throughput"),
    "reliability": ("reliable", "stable", "safe", "secure", "durable", "offline"),
    "simplicity": ("simple", "easy", "beginner", "maintain", "clean", "readable"),
    "scale": ("scale", "large", "heavy", "capacity", "power", "efficiency"),
    "environment": ("clean", "green", "carbon", "emission", "renewable", "solar"),
}


@dataclass
class CompositionalFrame:
    entity: str = ""
    condition: str = ""
    subject: str = ""
    question: str = "overview"
    options: list[str] = field(default_factory=list)
    constraints: list[str] = field(default_factory=list)
    required_reasoning: list[str] = field(default_factory=list)
    secondary_entity: str = ""

    def to_dict(self) -> dict[str, object]:
        out: dict[str, object] = {
            "entity": self.entity,
            "condition": self.condition,
            "subject": self.subject,
            "question": self.question,
            "required_reasoning": list(self.required_reasoning),
        }
        if self.options:
            out["options"] = list(self.options)
        if self.constraints:
            out["constraints"] = list(self.constraints)
        if self.secondary_entity:
            out["secondary_entity"] = self.secondary_entity
        return out


def extract_compositional_frame(text: str) -> CompositionalFrame:
    """Parse multi-clause requests into explicit compositional semantic frames."""
    raw = (text or "").strip()
    low = raw.casefold()
    constraints = [
        name for name, kws in _CRITERIA_KEYWORDS.items() if any(kw in low for kw in kws)
    ]

    # 1. Counterfactual conditional ("If Minecraft stopped receiving updates, would its modding community survive?")
    m_if = _IF_CLAUSE_RE.search(raw)
    if m_if:
        entity = re.sub(r"^(?:the|all|every)\s+", "", m_if.group(1).strip(), flags=re.IGNORECASE).strip()
        verb = m_if.group(2).strip().casefold()
        obj = re.sub(r"^(?:receiving|getting|having|making|working\s+on)\s+", "", (m_if.group(3) or "").strip(), flags=re.IGNORECASE).strip()
        cond = f"{obj} = {verb}" if obj else f"state = {verb}"
        tail = (m_if.group(4) or "").strip()
        subj = ""
        q_goal = "counterfactual_effect"
        m_surv = _WOULD_SURVIVE_RE.search(tail)
        if m_surv:
            subj = m_surv.group(1).strip()
            outcome_v = m_surv.group(2).casefold().replace(" ", "_")
            q_goal = f"community_{outcome_v}" if "community" in subj.casefold() else f"target_{outcome_v}"
        return CompositionalFrame(
            entity=entity,
            condition=cond,
            subject=subj or entity,
            question=q_goal,
            constraints=constraints,
            required_reasoning=["counterfactual", "dependency_analysis"],
        )

    # 2. Decision / preference frame ("Is A preferable to B?", "What advantages does A have over B?")
    m_dec = _DECISION_OPTS_RE.search(raw)
    if m_dec:
        groups = [g.strip(" ,?") for g in m_dec.groups() if g]
        if len(groups) >= 2:
            opt_a = re.sub(r"\s+(?:for|with|in|when)\s+.*$", "", groups[0], flags=re.IGNORECASE).strip()
            opt_b = re.sub(r"\s+(?:for|with|in|when)\s+.*$", "", groups[1], flags=re.IGNORECASE).strip()
            return CompositionalFrame(
                entity=opt_a,
                secondary_entity=opt_b,
                subject=f"{opt_a} vs {opt_b}",
                question="decision_tradeoff",
                options=[opt_a, opt_b],
                constraints=constraints or ["cost", "performance", "reliability"],
                required_reasoning=["decision"],
            )

    # 3. Impact / importance frame ("What made the telephone important for society?")
    m_imp = _IMPORTANCE_RE.search(raw)
    if m_imp:
        ent = re.sub(r"^(?:the|a|an)\s+", "", m_imp.group(1).strip(), flags=re.IGNORECASE).strip()
        scope = (m_imp.group(2) or "").strip(" ?.")
        return CompositionalFrame(
            entity=ent,
            subject=scope or "society",
            question="importance",
            constraints=constraints,
            required_reasoning=["causal"],
        )

    # 4. Temporal order frame ("Did X happen before Y?")
    m_tmp = _BEFORE_AFTER_RE.search(raw)
    if m_tmp:
        a = m_tmp.group(1).strip()
        rel = m_tmp.group(2).casefold()
        b = m_tmp.group(3).strip(" ?.")
        return CompositionalFrame(
            entity=a,
            secondary_entity=b,
            condition=f"order = {rel}",
            subject=f"{a} / {b}",
            question="temporal_order",
            required_reasoning=["temporal"],
        )

    # 5. Spatial containment frame ("Is Surat in India?")
    m_sp = _LOCATED_TRANS_RE.search(raw)
    if m_sp:
        return CompositionalFrame(
            entity=m_sp.group(1).strip(),
            secondary_entity=m_sp.group(2).strip(" ?."),
            question="spatial_containment",
            required_reasoning=["spatial"],
        )

    # 6. Causal fallback ("why does X cause Y")
    if re.search(r"\b(?:why|causes?|leads?\s+to|effect\s+of)\b", low):
        return CompositionalFrame(
            question="causal_effect",
            constraints=constraints,
            required_reasoning=["causal"],
        )

    return CompositionalFrame(constraints=constraints)
