"""Stage 6: Execute planned tasks (build-plan §8.6).

In the base infrastructure, local deterministic handlers (social turns,
explicit memory/profile, local clock/date, edge-case guards) execute live.
External API and advanced Milestone 1–5 handlers honestly report that the
adapter is not wired yet instead of fabricating answers.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import time
from typing import Any

from assistant.storage.session import SessionStore
from assistant.types import LanguageInfo, SemanticFrame, SessionState, TaskPlan, TaskResult

_PENDING_ADAPTER_MILESTONE: dict[str, str] = {
    "factoid": "Milestone 1 (Wikipedia & Wikidata adapters)",
    "live_data": "Milestone 1 (Open-Meteo adapter)",
    "definition": "Milestone 3 (Wiktionary & WordNet subset)",
    "place": "Milestone 3 (Nominatim & OSRM adapters)",
    "comparison": "Milestone 1/2 (dual retrieval + comparison template)",
    "procedural": "Milestone 1/3 (Wikipedia + step extraction)",
    "computation": "Milestone 4 (SymPy maths & unit conversion)",
    "pragmatic": "Milestone 5 (pragmatic lexicon & disproportion rules)",
    "creative": "Milestone 5 (Tracery grammar & CMUdict)",
}


async def execute_plan(
    task_plan: TaskPlan,
    frame: SemanticFrame,
    lang: LanguageInfo,
    session: SessionState,
    session_store: SessionStore,
) -> list[TaskResult]:
    """Execute independent tasks concurrently within the plan budget."""
    results: dict[str, TaskResult] = {}
    pending = {t.id: t for t in task_plan.tasks if t.type != "realise"}

    deadline_s = max(0.2, task_plan.deadline_ms / 1000.0)
    started_all = time.perf_counter()

    while pending:
        ready = [
            node
            for node in pending.values()
            if all(dep in results for dep in node.depends_on)
        ]
        if not ready:
            break
        remaining = max(0.05, deadline_s - (time.perf_counter() - started_all))
        coros = [
            _run_single_task(node.id, node.args, frame, lang, session, session_store)
            for node in ready
        ]
        batch = await asyncio.wait_for(asyncio.gather(*coros), timeout=remaining)
        for node, res in zip(ready, batch):
            results[node.id] = res
            pending.pop(node.id, None)

    return [results[t.id] for t in task_plan.tasks if t.id in results]


async def _run_single_task(
    task_id: str,
    args: dict[str, Any],
    frame: SemanticFrame,
    lang: LanguageInfo,
    session: SessionState,
    session_store: SessionStore,
) -> TaskResult:
    started = time.perf_counter()
    intent = frame.intent

    if intent == "empty":
        value: dict[str, Any] = {"kind": "empty"}
        conf, src = 1.0, "local_guard"
    elif intent == "too_long":
        value = {"kind": "too_long", "word_count": frame.constraint.get("word_count", 0)}
        conf, src = 1.0, "local_guard"
    elif intent == "unsupported_language":
        value = {
            "kind": "unsupported_language",
            "language": lang.language,
            "script": lang.script,
            "original": frame.target,
        }
        conf, src = 1.0, "language_guard"
    elif intent == "ambiguous":
        value = {"kind": "ambiguous", "target": frame.target}
        conf, src = 0.85, "dialogue_guard"
    elif intent in {"greeting", "who_are_you", "thanks", "goodbye"}:
        value = {"kind": intent, "turn_count": session.turn_count, "profile": session.profile}
        conf, src = 0.95, "template"
    elif intent == "repair":
        session.last_intent = ""
        session_store.save_state(session)
        value = {"kind": "repair", "target": frame.target}
        conf, src = 0.90, "dialogue_state"
    elif intent == "profile_set":
        key = frame.target
        val = str(frame.constraint.get("value", "")).strip()
        if key and val:
            updated = session_store.set_profile_fact(session.session_id, key, val)
            session.profile = updated.profile
            value = {"kind": "profile_set", "key": key, "value": val}
            conf, src = 0.95, "session_store"
        else:
            value = {"kind": "unknown"}
            conf, src = 0.0, "session_store"
    elif intent == "memory_who_am_i":
        name = session.profile.get("name")
        value = {"kind": "memory_who_am_i", "name": name}
        conf, src = (0.95 if name else 0.70), "session_store"
    elif intent == "memory_profile_dump":
        value = {"kind": "memory_profile_dump", "profile": dict(session.profile)}
        conf, src = 0.95, "session_store"
    elif intent == "memory_history":
        recent = [
            {"role": t.role, "text": t.text}
            for t in session.turns[-6:]
        ]
        value = {"kind": "memory_history", "turns": recent}
        conf, src = 0.90, "session_store"
    elif intent == "local_time":
        now = dt.datetime.now().astimezone()
        value = {
            "kind": "local_time",
            "formatted": now.strftime("%H:%M (%Z)"),
            "iso": now.isoformat(timespec="seconds"),
        }
        conf, src = 1.0, "local_clock"
    elif intent == "local_date":
        now = dt.datetime.now().astimezone()
        value = {
            "kind": "local_date",
            "formatted": now.strftime("%A, %d %B %Y"),
            "iso": now.date().isoformat(),
        }
        conf, src = 1.0, "local_clock"
    elif intent in _PENDING_ADAPTER_MILESTONE:
        value = {
            "kind": "not_wired",
            "intent": intent,
            "milestone": _PENDING_ADAPTER_MILESTONE[intent],
            "source": args.get("source", "none"),
        }
        conf, src = 0.0, f"pending:{args.get('source', 'adapter')}"
    else:
        value = {"kind": "unknown", "target": frame.target}
        conf, src = 0.25, "fallback"

    elapsed = (time.perf_counter() - started) * 1000.0
    return TaskResult(
        task_id=task_id,
        value=value,
        confidence=conf,
        source=src,
        elapsed_ms=elapsed,
    )
