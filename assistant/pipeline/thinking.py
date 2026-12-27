"""Turn the real pipeline trace into short thinking statements (build-plan §8, UI).

Every sentence here is derived from a trace event the pipeline actually emitted;
nothing is invented for display.
"""

from __future__ import annotations

from assistant.types import TraceEvent

_STAGE_ORDER = (
    "normalise",
    "identify_language_and_script",
    "understand",
    "route",
    "plan",
    "execute",
    "verify",
    "realise",
    "format",
)


def _pct(value: float) -> str:
    return f"{max(0.0, min(1.0, float(value))) * 100:.0f}%"


_LANGUAGE_NAMES = {
    "en": "English",
    "hi": "Hindi",
    "gu": "Gujarati",
    "bn": "Bengali",
    "ta": "Tamil",
    "te": "Telugu",
    "mr": "Marathi",
    "ur": "Urdu",
    "ar": "Arabic",
    "und": "an unknown language",
}


def _language_line(ev: TraceEvent) -> str:
    evid = ev.evidence or {}
    code = str(evid.get("language") or "unknown")
    language = _LANGUAGE_NAMES.get(code, code)
    script = evid.get("script") or "Unknown"
    bits = [f"Detected {language} in {script} script"]
    if evid.get("romanized"):
        bits.append("written in Latin letters (romanized)")
    if evid.get("mixed"):
        bits.append("mixed with another language")
    if evid.get("abstained"):
        bits.append("with low confidence, so I am being careful")
    if not evid.get("supported", True):
        bits.append("which is not supported yet")
    return ", ".join(bits) + f" (confidence {_pct(ev.score)})."


def _execute_line(ev: TraceEvent) -> str:
    evid = ev.evidence or {}
    results = evid.get("results") or []
    if not results:
        return "Ran the planned step and got no usable result."
    parts = []
    for r in results[:4]:
        if not isinstance(r, dict):
            continue
        source = r.get("source") or "local"
        conf = r.get("confidence")
        if isinstance(conf, (int, float)):
            parts.append(f"{source} ({_pct(conf)})")
        else:
            parts.append(str(source))
    if not parts:
        return "Ran the planned step."
    if len(parts) == 1:
        return f"Queried {parts[0]} and got a result."
    return "Queried " + ", ".join(parts) + "."


def _verify_line(ev: TraceEvent) -> str:
    evid = ev.evidence or {}
    reasons = [str(r) for r in (evid.get("reasons") or [])]
    readable = ", ".join(r.replace("_", " ") for r in reasons[:4])
    if ev.decision == "pass":
        base = "Checked the answer against its source and it passed"
    else:
        base = "Checked the answer against its source and it did not fully pass"
    if readable:
        return f"{base}: {readable}."
    return base + "."


def _realise_line(ev: TraceEvent) -> str:
    evid = ev.evidence or {}
    decision = ev.decision
    if decision == "case_base_reused":
        return "Reused a previously verified answer from the case base."
    candidates = evid.get("candidates")
    if decision == "ranked_candidate_realised" or candidates:
        count = len(candidates) if isinstance(candidates, list) else 0
        if count:
            return f"Ranked {count} candidate sentences and wrote the reply from the best one."
        return "Ranked the candidate sentences and wrote the reply from the best one."
    return "Wrote the reply from the matching answer template."


def _plan_line(ev: TraceEvent) -> str:
    evid = ev.evidence or {}
    tasks = evid.get("tasks")
    count = len(tasks) if isinstance(tasks, list) else None
    if count is None and ev.decision.endswith("_tasks"):
        head = ev.decision.split("_", 1)[0]
        count = int(head) if head.isdigit() else None
    if count == 1:
        return "Planned one step to answer it."
    if count:
        return f"Planned {count} steps to answer it."
    return "Planned the steps to answer it."


def _sentence_for(ev: TraceEvent) -> str:
    stage = ev.stage
    evid = ev.evidence or {}
    decision = ev.decision or ""

    if stage == "normalise":
        if decision == "multi_question_split":
            count = evid.get("count") or 0
            return f"Split the message into {count} separate questions."
        if decision == "empty":
            return "The message was empty, so there is nothing to answer."
        if decision == "too_long":
            return "The message was very long, so I summarised it first."
        changes = evid.get("spell_changes") or []
        if changes:
            pairs = ", ".join(f"{a} -> {b}" for a, b in list(changes)[:3])
            return f"Normalised the text and corrected spelling: {pairs}."
        return "Normalised the text and kept the original wording."
    if stage == "identify_language_and_script":
        return _language_line(ev)
    if stage == "understand":
        intent = decision.replace("_", " ")
        return f"Read the request as a {intent} request (confidence {_pct(ev.score)})."
    if stage == "route":
        sources = evid.get("default_sources") or []
        tail = f" using {', '.join(str(s) for s in sources)}" if sources else ""
        return f"Routed it to the {decision} class{tail}."
    if stage == "plan":
        return _plan_line(ev)
    if stage == "execute":
        return _execute_line(ev)
    if stage == "verify":
        return _verify_line(ev)
    if stage == "realise":
        return _realise_line(ev)
    if stage == "format":
        words = evid.get("word_count")
        if isinstance(words, int) and words > 0:
            return f"Formatted the reply as markdown ({words} words)."
        return "Formatted the reply as markdown."
    return f"Stage {stage}: {decision}."


def build_thinking(trace: list[TraceEvent]) -> list[str]:
    """Return short, ordered thinking statements for the given trace events."""
    ordered = sorted(
        enumerate(trace),
        key=lambda pair: (
            _STAGE_ORDER.index(pair[1].stage) if pair[1].stage in _STAGE_ORDER else len(_STAGE_ORDER),
            pair[0],
        ),
    )
    lines: list[str] = []
    for _, ev in ordered:
        try:
            lines.append(_sentence_for(ev))
        except Exception:  # pragma: no cover - display must never break the answer
            continue
    return lines
