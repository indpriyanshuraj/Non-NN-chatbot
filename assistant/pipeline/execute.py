"""Stage 6: Execute planned tasks with Milestone 1 online adapters & fallbacks (§8.6–§8.7)."""

from __future__ import annotations

import asyncio
import datetime as dt
import re
import time
from typing import Any

from assistant.nlp.textrank import summarize_text, textrank_summarize, top_terms
from assistant.sources.base import SourceError
from assistant.sources.registry import SourceRegistry
from assistant.storage.session import SessionStore
from assistant.types import (
    Citation,
    LanguageInfo,
    SemanticFrame,
    SessionState,
    TaskPlan,
    TaskResult,
)

_PENDING_ADAPTER_MILESTONE: dict[str, str] = {
    "definition": "Milestone 3 (Wiktionary & WordNet subset)",
    "place": "Milestone 3 (Nominatim & OSRM adapters)",
    "procedural": "Milestone 3 (Wikipedia + step extraction)",
    "computation": "Milestone 4 (SymPy maths & unit conversion)",
    "creative": "Milestone 5 (Tracery grammar & CMUdict)",
}

_STOPWORDS = frozenset(
    {
        "the", "a", "an", "is", "are", "was", "were", "of", "in", "on", "at", "to",
        "for", "from", "by", "with", "who", "what", "when", "where", "which", "why",
        "how", "did", "does", "do", "known", "as", "above", "world", "famous",
        "capital", "population", "invented", "discovered", "created", "wrote",
        "chemical", "symbol", "atomic", "number", "state", "city", "located",
        "current", "exact", "tell", "me", "today",
    }
)


def _content_terms(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z0-9]+", text.casefold())
        if len(tok) >= 3 and tok not in _STOPWORDS
    }


def _first_sentences(text: str, *, max_sentences: int = 2) -> str:
    cleaned = re.sub(r"\s+", " ", text or "").strip()
    if not cleaned:
        return ""
    parts = re.split(r"(?<=[.!?])\s+", cleaned)
    return " ".join(parts[:max_sentences]).strip()


def _is_relevant_wiki_hit(subject: str, raw_query: str, title: str, extract_or_snippet: str) -> bool:
    """Reject irrelevant Wikipedia hits (e.g. fictional entities)."""
    subj_terms = _content_terms(subject)
    q_terms = _content_terms(raw_query)
    haystack = f"{title} {extract_or_snippet}".casefold()
    title_low = title.casefold()

    if subj_terms:
        hits_in_title = sum(1 for t in subj_terms if t in title_low)
        hits_in_hay = sum(1 for t in subj_terms if t in haystack)
        if hits_in_title == 0 and hits_in_hay < len(subj_terms):
            return False
        if hits_in_hay / len(subj_terms) < 0.5:
            return False
    elif q_terms:
        hits = sum(1 for t in q_terms if t in haystack)
        if hits / len(q_terms) < 0.5:
            return False
    return True


async def execute_plan(
    task_plan: TaskPlan,
    frame: SemanticFrame,
    lang: LanguageInfo,
    session: SessionState,
    session_store: SessionStore,
    sources: SourceRegistry | None = None,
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
            _run_single_task(node.id, node.args, frame, lang, session, session_store, sources)
            for node in ready
        ]
        batch = await asyncio.wait_for(asyncio.gather(*coros), timeout=remaining)
        for node, res in zip(ready, batch):
            results[node.id] = res
            pending.pop(node.id, None)

    return [results[t.id] for t in task_plan.tasks if t.id in results]


async def _execute_factoid(
    task_id: str,
    frame: SemanticFrame,
    session: SessionState,
    sources: SourceRegistry,
    started: float,
) -> TaskResult:
    subject = str(frame.constraint.get("subject") or frame.target).strip()
    wd_prop = frame.constraint.get("wikidata_property")
    raw_query = frame.target
    had_source_error = False
    last_error = ""

    # 1. Exact structured property query → try Wikidata first.
    if wd_prop and sources.wikidata is not None:
        try:
            wd = await sources.wikidata.lookup_fact(subject, str(wd_prop))
        except SourceError as exc:
            had_source_error = True
            last_error = str(exc)
            wd = None
        if wd is not None and _is_relevant_wiki_hit(subject, raw_query, wd["entity_label"], wd["entity_description"]):
            session.last_entities = [{"name": wd["entity_label"], "type": "entity", "id": wd["entity_id"]}]
            return TaskResult(
                task_id=task_id,
                value={
                    "kind": "factoid_wikidata",
                    "entity": wd["entity_label"],
                    "property": wd["property_label"],
                    "value": wd["value"],
                    "stale": wd["stale"],
                },
                confidence=0.78 if wd["stale"] else 0.92,
                source="wikidata",
                elapsed_ms=(time.perf_counter() - started) * 1000.0,
                citations=[wd["citation"]],
            )

    # 2. Wikipedia REST summary direct lookup.
    if sources.wikipedia is not None:
        try:
            summ = await sources.wikipedia.summary(subject)
        except SourceError as exc:
            had_source_error = True
            last_error = str(exc)
            summ = None
        if (
            summ is not None
            and summ["type"] != "disambiguation"
            and summ["extract"]
            and _is_relevant_wiki_hit(subject, raw_query, summ["title"], summ["extract"])
        ):
            session.last_entities = [{"name": summ["title"], "type": "article"}]
            return TaskResult(
                task_id=task_id,
                value={
                    "kind": "factoid_wiki",
                    "title": summ["title"],
                    "summary": _first_sentences(summ["extract"], max_sentences=2),
                    "description": summ["description"],
                    "stale": summ["stale"],
                },
                confidence=0.72 if summ["stale"] else 0.88,
                source="wikipedia_summary",
                elapsed_ms=(time.perf_counter() - started) * 1000.0,
                citations=[summ["citation"]],
            )

    # 3. Wikipedia Action API search fallback → fetch top relevant summary.
    if sources.wikipedia is not None:
        search_query = subject if subject else raw_query
        try:
            hits = await sources.wikipedia.search(search_query, limit=3)
        except SourceError as exc:
            had_source_error = True
            last_error = str(exc)
            hits = []
        for hit in hits:
            if not _is_relevant_wiki_hit(subject, raw_query, hit["title"], hit["snippet"]):
                continue
            try:
                summ = await sources.wikipedia.summary(hit["title"])
            except SourceError:
                summ = None
            if summ is not None and summ["type"] != "disambiguation" and summ["extract"]:
                session.last_entities = [{"name": summ["title"], "type": "article"}]
                return TaskResult(
                    task_id=task_id,
                    value={
                        "kind": "factoid_wiki",
                        "title": summ["title"],
                        "summary": _first_sentences(summ["extract"], max_sentences=2),
                        "description": summ["description"],
                        "stale": summ["stale"],
                    },
                    confidence=0.68 if summ["stale"] else 0.82,
                    source="wikipedia_search->summary",
                    elapsed_ms=(time.perf_counter() - started) * 1000.0,
                    citations=[summ["citation"]],
                )
            if hit["snippet"]:
                session.last_entities = [{"name": hit["title"], "type": "article"}]
                return TaskResult(
                    task_id=task_id,
                    value={
                        "kind": "factoid_wiki",
                        "title": hit["title"],
                        "summary": hit["snippet"],
                        "description": "",
                        "stale": hit["stale"],
                    },
                    confidence=0.58 if hit["stale"] else 0.68,
                    source="wikipedia_search",
                    elapsed_ms=(time.perf_counter() - started) * 1000.0,
                    citations=[hit["citation"]],
                )

    elapsed = (time.perf_counter() - started) * 1000.0
    if had_source_error:
        return TaskResult(
            task_id=task_id,
            value={"kind": "source_unavailable", "source": "wikipedia/wikidata", "reason": last_error},
            confidence=0.0,
            source="source_error",
            elapsed_ms=elapsed,
        )
    return TaskResult(
        task_id=task_id,
        value={"kind": "not_found", "query": subject or raw_query},
        confidence=0.0,
        source="fallback_exhausted",
        elapsed_ms=elapsed,
    )


async def _execute_weather(
    task_id: str,
    frame: SemanticFrame,
    session: SessionState,
    sources: SourceRegistry,
    started: float,
) -> TaskResult:
    place = str(frame.constraint.get("place") or "").strip()
    if not place:
        place = session.profile.get("city", "").strip()
    if not place:
        return TaskResult(
            task_id=task_id,
            value={"kind": "ask_city"},
            confidence=0.75,
            source="dialogue_guard",
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
        )

    day_offset = int(frame.constraint.get("day_offset") or 0)
    assert sources.open_meteo is not None
    try:
        fc = await sources.open_meteo.forecast(place, day_offset=day_offset)
    except SourceError as exc:
        return TaskResult(
            task_id=task_id,
            value={"kind": "source_unavailable", "source": "open_meteo", "reason": str(exc)},
            confidence=0.0,
            source="source_error",
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
        )

    if fc is None:
        return TaskResult(
            task_id=task_id,
            value={"kind": "not_found", "query": place},
            confidence=0.0,
            source="open_meteo_miss",
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
        )

    session.last_entities = [{"name": fc["place"], "type": "place"}]
    return TaskResult(
        task_id=task_id,
        value={
            "kind": "weather",
            "place": fc["place"],
            "day_offset": fc["day_offset"],
            "current": fc["current"],
            "daily": fc["daily"],
            "stale": fc["stale"],
        },
        confidence=0.75 if fc["stale"] else 0.90,
        source="open_meteo",
        elapsed_ms=(time.perf_counter() - started) * 1000.0,
        citations=[fc["citation"]],
    )


async def _run_single_task(
    task_id: str,
    args: dict[str, Any],
    frame: SemanticFrame,
    lang: LanguageInfo,
    session: SessionState,
    session_store: SessionStore,
    sources: SourceRegistry | None,
) -> TaskResult:
    started = time.perf_counter()
    intent = frame.intent

    if intent == "empty":
        value: dict[str, Any] = {"kind": "empty"}
        conf, src = 1.0, "local_guard"
    elif intent == "too_long":
        summary = summarize_text(
            frame.target, top_k=3, language=lang.language if lang.language in {"en", "hi", "gu"} else "en"
        )
        value = {
            "kind": "too_long",
            "word_count": frame.constraint.get("word_count", 0),
            "summary": summary,
        }
        conf, src = 1.0, "local_textrank"
    elif intent == "contradictory_constraints":
        value = {
            "kind": "contradictory_constraints",
            "conflicts": list(frame.constraint.get("conflicts") or []),
        }
        conf, src = 0.90, "dialogue_guard"
    elif intent == "unsupported_language":
        value = {
            "kind": "unsupported_language",
            "language": lang.language,
            "script": lang.script,
            "original": frame.target,
        }
        conf, src = 1.0, "language_guard"
    elif intent == "ambiguous":
        value = {
            "kind": "ambiguous",
            "target": frame.target,
            "candidates": list(frame.constraint.get("candidates") or []),
        }
        conf, src = 0.85, "dialogue_guard"
    elif intent == "pragmatic":
        value = {
            "kind": "pragmatic_cue",
            "cue": str(frame.constraint.get("pragmatic_cue") or "effort_or_tone"),
        }
        conf, src = 0.72, "pragmatic_rules"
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
        mode = str(frame.constraint.get("mode") or "summary")
        if mode == "you_said":
            filtered = [t for t in session.turns if t.role == "assistant"][-3:]
            recent = [{"role": t.role, "text": t.text} for t in filtered]
            value = {"kind": "memory_history", "mode": mode, "turns": recent, "topics": session.topic}
        elif mode == "i_said":
            filtered = [t for t in session.turns if t.role == "user"][-3:]
            recent = [{"role": t.role, "text": t.text} for t in filtered]
            value = {"kind": "memory_history", "mode": mode, "turns": recent, "topics": session.topic}
        else:
            user_texts = [t.text for t in session.turns if t.role == "user"]
            topics = top_terms(user_texts, limit=5)
            session.topic = topics
            ranked = textrank_summarize(user_texts, top_k=3)
            recent = [{"role": "user", "text": s} for s in ranked]
            value = {
                "kind": "memory_history",
                "mode": "summary",
                "turns": recent,
                "topics": topics,
            }
        conf, src = 0.90, "session_textrank" if mode == "summary" else "session_store"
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
    elif intent == "factoid":
        if sources is not None and (sources.wikipedia is not None or sources.wikidata is not None):
            return await _execute_factoid(task_id, frame, session, sources, started)
        value = {
            "kind": "not_wired",
            "intent": intent,
            "milestone": "Milestone 1 (Wikipedia & Wikidata adapters)",
            "source": args.get("source", "wikipedia"),
        }
        conf, src = 0.0, "pending:wikipedia"
    elif intent == "comparison":
        query = str(args.get("query") or frame.target).strip()
        if sources is not None and sources.wikipedia is not None:
            fake_frame = SemanticFrame(
                intent="factoid",
                target=query,
                constraint={"subject": query},
                confidence=0.8,
            )
            sub = await _execute_factoid(task_id, fake_frame, session, sources, started)
            if sub.confidence >= 0.4 and isinstance(sub.value, dict):
                return TaskResult(
                    task_id=task_id,
                    value={
                        "kind": "comparison_item",
                        "label": query,
                        "title": sub.value.get("title", query),
                        "summary": sub.value.get("summary", ""),
                        "stale": sub.value.get("stale", False),
                    },
                    confidence=sub.confidence,
                    source=sub.source,
                    elapsed_ms=sub.elapsed_ms,
                    citations=sub.citations,
                )
            return TaskResult(
                task_id=task_id,
                value={"kind": "comparison_miss", "label": query},
                confidence=0.0,
                source="wikipedia_miss",
                elapsed_ms=sub.elapsed_ms,
            )
        value = {
            "kind": "not_wired",
            "intent": intent,
            "milestone": "Milestone 1/2 (Wikipedia comparison retrieval)",
            "source": args.get("source", "wikipedia"),
        }
        conf, src = 0.0, "pending:wikipedia"
    elif intent == "live_data":
        if sources is not None and sources.open_meteo is not None:
            return await _execute_weather(task_id, frame, session, sources, started)
        value = {
            "kind": "not_wired",
            "intent": intent,
            "milestone": "Milestone 1 (Open-Meteo adapter)",
            "source": args.get("source", "open_meteo"),
        }
        conf, src = 0.0, "pending:open_meteo"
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
