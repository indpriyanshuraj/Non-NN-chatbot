"""Stage 6: Task execution with Milestone 1–3 adapters, ranker, and fallbacks."""

from __future__ import annotations

import asyncio
import datetime as dt
import re
import time
from typing import Any

from assistant.lm.loader import load_language_layer
from assistant.models import resolve_model_profile
from assistant.nlp.length_control import LengthSpec, cap_text_words, compute_length_spec, select_to_word_target
from assistant.nlp.lexicon import describe_word_usage, lookup_local_dict
from assistant.nlp.numbers import normalize_word_numbers
from assistant.nlp.spelling import get_spell_corrector
from assistant.nlp.textrank import summarize_text, textrank_summarize, top_terms
from assistant.nlp.wordnet_lite import lesk_disambiguate, lookup_senses
from assistant.nonfact.compositions import build_composition, fetch_topic_facts
from assistant.nonfact.creative import _extract_characters, _extract_topic, generate_haiku, generate_poem, generate_story
from assistant.nonfact.pragmatics import analyze_pragmatics
from assistant.pipeline.claims import detect_source_conflicts, sanitize_external_text
from assistant.pipeline.files import extract_file_mentions
from assistant.pipeline.files import clean_text_for_summary as _clean_text_for_summary
from assistant.pipeline.files import try_execute_file_task
from assistant.pipeline.ranker import rank_candidates, rank_multi_sentences
from assistant.sources.base import SourceError
from assistant.sources.reference import NEWS_FEEDS
from assistant.sources.registry import SourceRegistry
from assistant.tools.texttools import (
    are_anagrams,
    count_emojis,
    count_text,
    emoji_inventory,
    hash_text,
    is_palindrome,
    parse_text_tool,
    strip_emojis,
    transform_text,
)
from assistant.storage.session import SessionStore
from assistant.tools.inference import FactTuple, SymbolicEngine
from assistant.types import (
    Attachment,
    Citation,
    LanguageInfo,
    SemanticFrame,
    SessionState,
    TaskPlan,
    TaskResult,
)

_PENDING_ADAPTER_MILESTONE: dict[str, str] = {}
_SYMBOLIC_ENGINE = SymbolicEngine(max_depth=4)
_RECENT_CREATIVE_KEYS: dict[str, list[str]] = {}
_MAX_RECENT_CREATIVE = 36


def _get_recent_creative(session_id: str, session_store: SessionStore | None = None) -> set[str]:
    if session_store is not None and hasattr(session_store, "get_discourse"):
        try:
            disc = session_store.get_discourse(session_id)
            if disc.recent_creative_keys:
                return set(disc.recent_creative_keys)
        except Exception:
            pass
    return set(_RECENT_CREATIVE_KEYS.get(session_id, ()))


def _record_recent_creative(
    session_id: str,
    keys: list[str],
    session_store: SessionStore | None = None,
) -> None:
    if not keys:
        return
    if session_store is not None and hasattr(session_store, "get_discourse") and hasattr(session_store, "save_discourse"):
        try:
            disc = session_store.get_discourse(session_id)
            existing = list(disc.recent_creative_keys)
            for k in keys:
                if k in existing:
                    existing.remove(k)
                existing.append(k)
            disc.recent_creative_keys = existing[-_MAX_RECENT_CREATIVE:]
            session_store.save_discourse(session_id, disc)
            return
        except Exception:
            pass
    existing = _RECENT_CREATIVE_KEYS.setdefault(session_id, [])
    for k in keys:
        if k in existing:
            existing.remove(k)
        existing.append(k)
    if len(existing) > _MAX_RECENT_CREATIVE:
        _RECENT_CREATIVE_KEYS[session_id] = existing[-_MAX_RECENT_CREATIVE:]
    # Bound global session count to keep RAM flat.
    if len(_RECENT_CREATIVE_KEYS) > 128:
        oldest = next(iter(_RECENT_CREATIVE_KEYS))
        _RECENT_CREATIVE_KEYS.pop(oldest, None)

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


_QUESTION_VERBS = frozenset(
    {
        "built", "made", "wrote", "launched", "started", "created", "designed", "year",
        "reach", "reached", "stores", "store", "inside", "living", "organisms", "first",
        "last", "called", "known", "gave", "took", "used", "become", "became", "found",
        "molecule", "scientist", "surface", "lunar", "tool", "system",
    }
)


def _is_relevant_wiki_hit(subject: str, raw_query: str, title: str, extract_or_snippet: str) -> bool:
    """Reject irrelevant Wikipedia hits while tolerating paraphrases, synonyms, and typos."""
    subj_terms = _content_terms(subject)
    core_terms = subj_terms - _QUESTION_VERBS
    if len(core_terms) >= 2:
        subj_terms = core_terms
    q_terms = _content_terms(raw_query)
    haystack = f"{title} {extract_or_snippet}".casefold()
    title_low = title.casefold()

    if subj_terms:
        hits_in_title = sum(1 for t in subj_terms if t in title_low)
        hits_in_hay = sum(1 for t in subj_terms if t in haystack)
        # WordNet synonym tolerance for paraphrased predicates/nouns.
        if hits_in_hay / len(subj_terms) < 0.5:
            from assistant.nlp.wordnet_lite import expand_query_terms

            exp_hay_hits = sum(
                1 for t in subj_terms
                if t in haystack or any(s in haystack for s in expand_query_terms({t}) if len(s) >= 4)
            )
            if exp_hay_hits / len(subj_terms) >= 0.5:
                return True
        # Char 3-5 gram typo tolerance strictly against the title (e.g. "Einstien" -> "Einstein").
        if hits_in_title == 0:
            from assistant.pipeline.ir_v2 import char_ngrams, _cosine_counter

            q_ng = {k: float(v) for k, v in char_ngrams(subject).items()}
            t_ng = {k: float(v) for k, v in char_ngrams(title).items()}
            if _cosine_counter(q_ng, t_ng) >= 0.36:
                return True
            if len(subj_terms) <= 2 and hits_in_hay < len(subj_terms):
                return False
            if len(subj_terms) >= 3 and hits_in_hay < 2:
                return False
        if hits_in_hay / len(subj_terms) < 0.5:
            return False
    elif q_terms:
        hits = sum(1 for t in q_terms if t in haystack)
        if hits / len(q_terms) < 0.5:
            return False
    return True


def _serialize_candidates(evaluated: list) -> list[dict[str, Any]]:
    return [
        {
            "score": c.score,
            "terms": c.terms,
            "claim_gate": c.passed_claim_gate,
            "constraint_gate": c.passed_constraint_gate,
            "reasons": list(c.rejection_reasons),
            "preview": c.text[:100],
        }
        for c in evaluated[:5]
    ]


async def execute_plan(
    task_plan: TaskPlan,
    frame: SemanticFrame,
    lang: LanguageInfo,
    session: SessionState,
    session_store: SessionStore,
    sources: SourceRegistry | None = None,
    *,
    attachments: list[Attachment] | None = None,
    options: dict[str, Any] | None = None,
    on_task_done: Any = None,
) -> list[TaskResult]:
    """Execute independent tasks concurrently within the plan budget."""
    started_all = time.perf_counter()

    # Check persistent session files / inline attachments once before launching parallel DAG tasks
    # (prevents redundant sibling Wikipedia calls on queries like `@a.md vs @b.md`).
    file_res = try_execute_file_task(
        "t1",
        frame.target,
        session.session_id,
        session_store,
        attachments or [],
        started_all,
        options=options,
    )
    if file_res is not None:
        if on_task_done is not None:
            await on_task_done(file_res)
        return [file_res]

    results: dict[str, TaskResult] = {}
    pending = {t.id: t for t in task_plan.tasks if t.type != "realise"}

    deadline_s = max(0.2, task_plan.deadline_ms / 1000.0)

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
            _run_single_task(
                node.id,
                node.args,
                frame,
                lang,
                session,
                session_store,
                sources,
                attachments=attachments or [],
                options=options,
            )
            for node in ready
        ]
        try:
            batch = await asyncio.wait_for(asyncio.gather(*coros), timeout=remaining)
        except asyncio.TimeoutError:
            for node in ready:
                timeout_res = TaskResult(
                    task_id=node.id,
                    value={
                        "kind": "source_unavailable",
                        "source": str(node.args.get("source") or "upstream"),
                        "reason": f"exceeded deadline ({task_plan.deadline_ms} ms)",
                    },
                    confidence=0.0,
                    source="timeout",
                    elapsed_ms=(time.perf_counter() - started_all) * 1000.0,
                )
                results[node.id] = timeout_res
                pending.pop(node.id, None)
                if on_task_done is not None:
                    await on_task_done(timeout_res)
            break
        for node, res in zip(ready, batch):
            results[node.id] = res
            pending.pop(node.id, None)
            if on_task_done is not None:
                await on_task_done(res)

    return [results[t.id] for t in task_plan.tasks if t.id in results]


async def _rank_wiki_passage(
    raw_query: str,
    title: str,
    passage: str,
    sources: SourceRegistry,
    *,
    length_spec: LengthSpec | None = None,
    allow_extract_fetch: bool = True,
) -> tuple[str, list[dict[str, Any]], bool]:
    """Return multi-sentence claim-verified prose from summary/extract matching length_spec."""
    spec = length_spec or compute_length_spec(raw_query)
    # Use eval-gated non-neural language layer (PPM-D, Kneser-Ney, PPMI+SVD) when built on disk.
    lm_bundle = load_language_layer()
    best_passage = passage
    flagged = False
    winner, evaluated, f1 = rank_candidates(
        raw_query,
        passage,
        ppm_model=lm_bundle.ppm_model,
        kn_model=lm_bundle.kn_model,
        vectors=lm_bundle.vectors,
    )
    flagged = flagged or f1

    q_low = raw_query.casefold()
    relation_query = any(
        kw in q_low
        for kw in ("who ", "when ", "invent", "discover", "patent", "born", "died", "wrote", "created", "painted")
    )
    wants_longer = (
        spec.detail_requested
        or spec.target_sentences >= 3
        or (relation_query and (winner is None or winner.terms.get("V", 0.0) < 0.65))
        or len(passage.split()) < min(120, spec.whole_max_words)
    )
    if allow_extract_fetch and sources.wikipedia is not None and wants_longer:
        try:
            ext = await sources.wikipedia.extract(title, chars=8000 if spec.detail_requested else 5000)
        except SourceError:
            ext = None
        if ext and ext.get("extract") and len(str(ext["extract"])) > len(passage):
            best_passage = str(ext["extract"])

    # Clean MediaWiki artifacts (`== Heading ==`, `__TOC__`, `[1]`, trailing `...`) before sentence ranking!
    from assistant.pipeline.rag import clean_wiki_extract, order_extractive_sentences

    best_passage = clean_wiki_extract(best_passage)
    ranked_text, eval_multi, f2 = rank_multi_sentences(
        raw_query,
        best_passage,
        target_sentences=spec.target_sentences,
        max_words=spec.whole_max_words,
        ppm_model=lm_bundle.ppm_model,
        kn_model=lm_bundle.kn_model,
        vectors=lm_bundle.vectors,
    )
    flagged = flagged or f2
    if ranked_text:
        ordered_sents = order_extractive_sentences(
            [s.strip() for s in re.split(r"(?<=[.!?])\s+", ranked_text) if s.strip()]
        )
        ranked_text = " ".join(ordered_sents)
        return ranked_text, _serialize_candidates(eval_multi or evaluated), flagged
    scan = sanitize_external_text(best_passage)
    fallback_text = cap_text_words(re.sub(r"\s+", " ", scan.sanitized).strip(), spec.whole_max_words)
    return fallback_text, _serialize_candidates(evaluated), flagged or scan.flagged


async def _execute_suggest(
    task_id: str,
    frame: SemanticFrame,
    sources: SourceRegistry | None,
    started: float,
) -> TaskResult:
    """Open-ended "suggest me ...": a local idea bank, widened with live topics."""
    from assistant.nonfact.ideas import extract_topic, ideas_for

    domain, items = ideas_for(frame.target, limit=4)
    topic = extract_topic(frame.target)
    live: list[str] = []
    citations: list[Citation] = []
    if topic and sources is not None and sources.wikipedia is not None:
        try:
            hits = await sources.wikipedia.search(topic, limit=4)
        except SourceError:
            hits = []
        for hit in hits[:3]:
            title = str(hit.get("title") or "").strip()
            if not title:
                continue
            snippet = str(hit.get("snippet") or "").strip()
            live.append(title + (f" — {snippet[:90]}" if snippet else ""))
            citation = hit.get("citation")
            if citation is not None:
                citations.append(citation)
    if live:
        items = live + items
    return TaskResult(
        task_id=task_id,
        value={"kind": "suggest", "domain": domain, "topic": topic, "items": items[:5]},
        confidence=0.78 if live else 0.62,
        source="ideas+wikipedia" if live else "local_ideas",
        elapsed_ms=(time.perf_counter() - started) * 1000.0,
        citations=citations,
    )


async def _execute_factoid(
    task_id: str,
    frame: SemanticFrame,
    session: SessionState,
    sources: SourceRegistry,
    started: float,
    *,
    options: dict[str, Any] | None = None,
) -> TaskResult:
    subject = str(frame.constraint.get("subject") or frame.target).strip()
    wd_prop = frame.constraint.get("wikidata_property")
    raw_query = frame.target
    had_source_error = False
    last_error = ""
    conflicts: list[str] = []

    # Resolve customizable / auto length spec for Wikipedia responses.
    wiki_spec = compute_length_spec(raw_query, options=options)

    # 1. Exact structured property query -> try Wikidata first (skip if user asked for detail/longer prose).
    wd_hit: dict[str, Any] | None = None
    if wd_prop and sources.wikidata is not None and not wiki_spec.detail_requested:
        try:
            wd = await sources.wikidata.lookup_fact(subject, str(wd_prop))
        except SourceError as exc:
            had_source_error = True
            last_error = str(exc)
            wd = None
        if wd is not None and _is_relevant_wiki_hit(subject, raw_query, wd["entity_label"], wd["entity_description"]):
            wd_hit = wd
            session.last_entities = [{"name": wd["entity_label"], "type": "entity", "id": wd["entity_id"]}]
            return TaskResult(
                task_id=task_id,
                value={
                    "kind": "factoid_wikidata",
                    "entity": wd["entity_label"],
                    "property": wd["property_label"],
                    "value": wd["value"],
                    "stale": wd["stale"],
                    "conflicts": conflicts,
                    "injection_flagged": False,
                },
                confidence=0.78 if wd["stale"] else 0.92,
                source="wikidata",
                elapsed_ms=(time.perf_counter() - started) * 1000.0,
                citations=[wd["citation"]],
            )

    # 2. Wikipedia REST summary -> sentence-ranked & claim-verified (+ extract expansion if weak match).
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
            best_sent, cand_trace, inj_flagged = await _rank_wiki_passage(
                raw_query, summ["title"], summ["extract"], sources, length_spec=wiki_spec
            )
            session.last_entities = [{"name": summ["title"], "type": "article"}]
            return TaskResult(
                task_id=task_id,
                value={
                    "kind": "factoid_wiki",
                    "title": summ["title"],
                    "summary": best_sent,
                    "description": summ["description"],
                    "stale": summ["stale"],
                    "candidates": cand_trace,
                    "injection_flagged": inj_flagged,
                    "conflicts": conflicts,
                },
                confidence=0.72 if summ["stale"] else 0.88,
                source="wikipedia_summary",
                elapsed_ms=(time.perf_counter() - started) * 1000.0,
                citations=[summ["citation"]],
            )

    # 3. Wikipedia Action API search fallback -> prefer exact/closest title match before ranking!
    if sources.wikipedia is not None:
        search_query = subject if subject else raw_query
        try:
            hits = await sources.wikipedia.search(search_query, limit=5)
        except SourceError as exc:
            had_source_error = True
            last_error = str(exc)
            hits = []
        # Tier 1 IR v2 ranking over returned search hits (exact match + BM25F + char n-grams + RM3).
        if len(hits) > 1:
            try:
                from assistant.pipeline.ir_v2 import score_and_rank_rows

                ranked_h = score_and_rank_rows(
                    f"{subject} {raw_query}".strip(),
                    [{"title": h["title"], "heading": "", "body": h.get("snippet", ""), "_orig": h} for h in hits],
                    doc_id_fn=lambda r: str(r["title"]),
                )
                subj_l = subject.casefold()
                ranked_h.sort(
                    key=lambda sd: (1 if sd.row["title"].casefold() == subj_l else 0, sd.combined),
                    reverse=True,
                )
                hits = [sd.row["_orig"] for sd in ranked_h]
            except Exception:
                pass
        for hit in hits:
            if not _is_relevant_wiki_hit(subject, raw_query, hit["title"], hit["snippet"]):
                continue
            try:
                summ = await sources.wikipedia.summary(hit["title"])
            except SourceError:
                summ = None
            if summ is not None and summ["type"] != "disambiguation" and summ["extract"]:
                best_sent, cand_trace, inj_flagged = await _rank_wiki_passage(
                    raw_query, summ["title"], summ["extract"], sources, length_spec=wiki_spec
                )
                if wd_hit is not None:
                    conflicts.extend(
                        detect_source_conflicts(
                            [("wikidata", wd_hit["value"]), ("wikipedia", best_sent)]
                        )
                    )
                session.last_entities = [{"name": summ["title"], "type": "article"}]
                return TaskResult(
                    task_id=task_id,
                    value={
                        "kind": "factoid_wiki",
                        "title": summ["title"],
                        "summary": best_sent,
                        "description": summ["description"],
                        "stale": summ["stale"],
                        "candidates": cand_trace,
                        "injection_flagged": inj_flagged,
                        "conflicts": conflicts,
                    },
                    confidence=0.68 if summ["stale"] else 0.82,
                    source="wikipedia_search->summary",
                    elapsed_ms=(time.perf_counter() - started) * 1000.0,
                    citations=[summ["citation"]],
                )
            if hit["snippet"]:
                scan = sanitize_external_text(hit["snippet"])
                session.last_entities = [{"name": hit["title"], "type": "article"}]
                return TaskResult(
                    task_id=task_id,
                    value={
                        "kind": "factoid_wiki",
                        "title": hit["title"],
                        "summary": scan.sanitized,
                        "description": "",
                        "stale": hit["stale"],
                        "injection_flagged": scan.flagged,
                        "conflicts": conflicts,
                    },
                    confidence=0.58 if hit["stale"] else 0.68,
                    source="wikipedia_search",
                    elapsed_ms=(time.perf_counter() - started) * 1000.0,
                    citations=[hit["citation"]],
                )

    # 3b. DuckDuckGo Instant Answer fallback when Wikipedia has nothing.
    if sources.duckduckgo is not None:
        try:
            ddg = await sources.duckduckgo.instant_answer(raw_query)
        except SourceError as exc:
            had_source_error = True
            last_error = str(exc)
            ddg = None
        if ddg and (ddg.get("abstract") or ddg.get("related")):
            text = ddg.get("abstract") or ""
            if not text and ddg.get("related"):
                text = str(ddg["related"][0].get("text") or "")
            scan = sanitize_external_text(text)
            title = str(ddg.get("heading") or subject or raw_query)
            session.last_entities = [{"name": title, "type": "article"}]
            return TaskResult(
                task_id=task_id,
                value={
                    "kind": "factoid_ddg",
                    "title": title,
                    "summary": scan.sanitized,
                    "description": "",
                    "stale": bool(ddg.get("stale")),
                    "injection_flagged": scan.flagged,
                    "conflicts": conflicts,
                },
                confidence=0.55 if ddg.get("stale") else 0.62,
                source="duckduckgo",
                elapsed_ms=(time.perf_counter() - started) * 1000.0,
                citations=[
                    Citation(
                        source="duckduckgo",
                        title=title,
                        url=str(ddg.get("url") or ""),
                        stale=bool(ddg.get("stale")),
                    )
                ],
            )

    # 4. Offline FTS5 cache fallback when network fails.
    if had_source_error and sources.wikipedia is not None:
        try:
            cached_hits = sources.wikipedia.cache.search_articles(subject or raw_query, limit=2)
        except Exception:
            cached_hits = []
        if cached_hits and _is_relevant_wiki_hit(subject, raw_query, cached_hits[0]["title"], cached_hits[0]["body"]):
            best_sent, cand_trace, inj_flagged = await _rank_wiki_passage(
                raw_query, cached_hits[0]["title"], cached_hits[0]["body"], sources, length_spec=wiki_spec, allow_extract_fetch=False
            )
            return TaskResult(
                task_id=task_id,
                value={
                    "kind": "factoid_wiki",
                    "title": cached_hits[0]["title"],
                    "summary": best_sent,
                    "stale": True,
                    "candidates": cand_trace,
                    "injection_flagged": inj_flagged,
                    "conflicts": [],
                },
                confidence=0.62,
                source="fts5_offline_cache",
                elapsed_ms=(time.perf_counter() - started) * 1000.0,
                citations=[
                    Citation(
                        source="fts5_cache",
                        title=cached_hits[0]["title"],
                        snippet=best_sent[:220],
                        stale=True,
                    )
                ],
            )

    # 5. Keyless API catalogue fallback (mods, papers, books, packages, ...).
    from assistant.sources.keyless import detect_category

    keyless_category = detect_category(raw_query)
    if keyless_category is not None and sources.keyless is not None:
        try:
            found = await sources.keyless.lookup(keyless_category, subject or raw_query)
        except SourceError:
            found = None
        if found and found.get("items"):
            items = found["items"][:3]
            top = items[0]
            lines = []
            for it in items:
                title = str(it.get("title") or "").strip()
                text = str(it.get("text") or "").strip()
                lines.append(f"**{title}** — {text}" if title and text else (title or text))
            summary = " · ".join(line for line in lines if line)[:900]
            return TaskResult(
                task_id=task_id,
                value={
                    "kind": "factoid_wiki",
                    "title": str(top.get("title") or keyless_category),
                    "summary": summary,
                    "description": "",
                    "stale": False,
                    "injection_flagged": False,
                    "conflicts": conflicts,
                },
                confidence=0.6,
                source="keyless:" + str(found.get("source") or ""),
                elapsed_ms=(time.perf_counter() - started) * 1000.0,
                citations=[
                    Citation(
                        source=str(found.get("source") or "keyless"),
                        title=str(top.get("title") or keyless_category),
                        url=str(top.get("url") or ""),
                    )
                ],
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


async def _execute_definition(
    task_id: str,
    frame: SemanticFrame,
    sources: SourceRegistry | None,
    started: float,
) -> TaskResult:
    """Fallback order: Free Dictionary API -> Wiktionary -> built-in mini dictionary -> WordNet -> spell-correct retry."""
    term = str(frame.constraint.get("term") or "").strip()
    if not term:
        return TaskResult(
            task_id=task_id,
            value={"kind": "not_found", "query": frame.target},
            confidence=0.0,
            source="missing_term",
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
        )

    had_error = False
    last_error = ""

    def _dict_result(payload: dict[str, Any], *, corrected_from: str = "") -> TaskResult:
        entries = list(payload.get("entries") or [])
        cleaned_entries: list[dict[str, str]] = []
        for ent in entries[:4]:
            pos_e = str(ent.get("pos") or "unknown")
            def_e = sanitize_external_text(str(ent.get("definition") or "")).sanitized
            ex_e = sanitize_external_text(str(ent.get("example") or "")).sanitized if ent.get("example") else ""
            if def_e:
                cleaned_entries.append({"pos": pos_e, "definition": def_e, "example": ex_e})
        primary_pos = str(payload.get("primary_pos") or (cleaned_entries[0]["pos"] if cleaned_entries else "unknown"))
        resolved_w = str(payload.get("word") or term)
        val: dict[str, Any] = {
            "kind": "definition_dictionary",
            "word": resolved_w,
            "phonetic": str(payload.get("phonetic") or ""),
            "primary_pos": primary_pos,
            "entries": cleaned_entries,
            "synonyms": list(payload.get("synonyms") or [])[:6],
            "antonyms": list(payload.get("antonyms") or [])[:6],
            "usage_hint": describe_word_usage(resolved_w, primary_pos),
            "stale": bool(payload.get("stale")),
            "offline": False,
        }
        if corrected_from:
            val["corrected_from"] = corrected_from
        src_name = "spell_correct->dictionary_api" if corrected_from else "dictionary_api"
        conf = 0.76 if corrected_from else (0.78 if val["stale"] else 0.93)
        return TaskResult(
            task_id=task_id,
            value=val,
            confidence=conf,
            source=src_name,
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
            citations=[payload["citation"]],
        )

    def _local_dict_result(word_q: str, *, corrected_from: str = "") -> TaskResult | None:
        local = lookup_local_dict(word_q)
        if local is None:
            return None
        val: dict[str, Any] = {
            "kind": "definition_dictionary",
            "word": local.word,
            "phonetic": "",
            "primary_pos": local.pos,
            "entries": [{"pos": local.pos, "definition": local.definition, "example": ""}],
            "synonyms": [],
            "antonyms": [],
            "usage_hint": describe_word_usage(local.word, local.pos),
            "stale": False,
            "offline": True,
        }
        if corrected_from:
            val["corrected_from"] = corrected_from
        return TaskResult(
            task_id=task_id,
            value=val,
            confidence=0.76 if corrected_from else 0.85,
            source="spell_correct->builtin_dictionary" if corrected_from else "builtin_dictionary",
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
            citations=[
                Citation(
                    source="builtin_dictionary",
                    title=f"WebsterMini:{local.word}",
                    snippet=f"({local.pos}) {local.definition}"[:220],
                )
            ],
        )

    # 1. Free Dictionary API (rich online definitions, POS, phonetic, examples, synonyms/antonyms)
    if sources is not None and sources.dictionary is not None:
        try:
            fd = await sources.dictionary.define(term)
        except SourceError as exc:
            had_error = True
            last_error = str(exc)
            fd = None
        if fd is not None:
            return _dict_result(fd)

    # 2. Wiktionary direct lookup (online backup)
    if sources is not None and sources.wiktionary is not None:
        try:
            wk = await sources.wiktionary.define(term)
        except SourceError as exc:
            had_error = True
            last_error = str(exc)
            wk = None
        if wk is not None:
            scan = sanitize_external_text(wk["senses"][0])
            return TaskResult(
                task_id=task_id,
                value={
                    "kind": "definition_wiktionary",
                    "word": wk["word"],
                    "senses": [sanitize_external_text(s).sanitized for s in wk["senses"][:3]],
                    "stale": wk["stale"],
                    "injection_flagged": scan.flagged,
                },
                confidence=0.76 if wk["stale"] else 0.90,
                source="wiktionary",
                elapsed_ms=(time.perf_counter() - started) * 1000.0,
                citations=[wk["citation"]],
            )

    # 3. Local curated modern WordNet subset with Lesk WSD (beats archaic 1913 entries when present)
    senses = lookup_senses(term)
    if senses:
        chosen, conf = lesk_disambiguate(term, frame.target, senses)
        if chosen is not None:
            return TaskResult(
                task_id=task_id,
                value={
                    "kind": "definition_wordnet",
                    "word": term,
                    "pos": chosen.pos,
                    "gloss": chosen.gloss,
                    "synonyms": list(chosen.synonyms),
                    "sense_id": chosen.sense_id,
                    "usage_hint": describe_word_usage(term, chosen.pos),
                },
                confidence=max(0.75, conf),
                source="wordnet_lite",
                elapsed_ms=(time.perf_counter() - started) * 1000.0,
                citations=[
                    Citation(
                        source="wordnet_lite",
                        title=f"WordNet:{term}",
                        snippet=chosen.gloss[:220],
                    )
                ],
            )

    # 4. Built-in offline mini dictionary (Webster's 1913 compact 16k + phrases)
    local_hit = _local_dict_result(term)
    if local_hit is not None:
        return local_hit

    # 5. Spell-correct then retry Free Dictionary API -> Wiktionary -> built-in mini dictionary
    fixed = get_spell_corrector().correct_word(term)
    if fixed != term:
        if sources is not None and sources.dictionary is not None:
            try:
                fd2 = await sources.dictionary.define(fixed)
            except SourceError as exc:
                had_error = True
                last_error = str(exc)
                fd2 = None
            if fd2 is not None:
                return _dict_result(fd2, corrected_from=term)
        if sources is not None and sources.wiktionary is not None:
            try:
                wk2 = await sources.wiktionary.define(fixed)
            except SourceError as exc:
                had_error = True
                last_error = str(exc)
                wk2 = None
            if wk2 is not None:
                return TaskResult(
                    task_id=task_id,
                    value={
                        "kind": "definition_wiktionary",
                        "word": wk2["word"],
                        "senses": [sanitize_external_text(s).sanitized for s in wk2["senses"][:3]],
                        "stale": wk2["stale"],
                        "corrected_from": term,
                    },
                    confidence=0.74,
                    source="spell_correct->wiktionary",
                    elapsed_ms=(time.perf_counter() - started) * 1000.0,
                    citations=[wk2["citation"]],
                )
        local_hit2 = _local_dict_result(fixed, corrected_from=term)
        if local_hit2 is not None:
            return local_hit2

    elapsed = (time.perf_counter() - started) * 1000.0
    if had_error:
        return TaskResult(
            task_id=task_id,
            value={"kind": "source_unavailable", "source": "dictionary", "reason": last_error},
            confidence=0.0,
            source="source_error",
            elapsed_ms=elapsed,
        )
    return TaskResult(
        task_id=task_id,
        value={"kind": "not_found", "query": term},
        confidence=0.0,
        source="definition_miss",
        elapsed_ms=elapsed,
    )


async def _execute_place(
    task_id: str,
    frame: SemanticFrame,
    session: SessionState,
    sources: SourceRegistry,
    started: float,
) -> TaskResult:
    origin = str(frame.constraint.get("origin") or "").strip()
    dest = str(frame.constraint.get("destination") or "").strip()
    amenity = str(frame.constraint.get("amenity") or "").strip()

    assert sources.nominatim is not None
    try:
        if origin and dest and sources.osrm is not None:
            g1, g2 = await asyncio.gather(
                sources.nominatim.geocode(origin),
                sources.nominatim.geocode(dest),
            )
            if g1 is None or g2 is None:
                missing = origin if g1 is None else dest
                return TaskResult(
                    task_id=task_id,
                    value={"kind": "not_found", "query": missing},
                    confidence=0.0,
                    source="nominatim_miss",
                    elapsed_ms=(time.perf_counter() - started) * 1000.0,
                )
            route_info = await sources.osrm.driving_route(g1["lat"], g1["lon"], g2["lat"], g2["lon"])
            if route_info is None:
                return TaskResult(
                    task_id=task_id,
                    value={"kind": "not_found", "query": f"{origin} -> {dest}"},
                    confidence=0.0,
                    source="osrm_miss",
                    elapsed_ms=(time.perf_counter() - started) * 1000.0,
                )
            return TaskResult(
                task_id=task_id,
                value={
                    "kind": "place_route",
                    "origin": origin,
                    "destination": dest,
                    "distance_km": route_info["distance_km"],
                    "duration_min": route_info["duration_min"],
                    "stale": route_info["stale"] or g1["stale"] or g2["stale"],
                },
                confidence=0.88,
                source="nominatim->osrm",
                elapsed_ms=(time.perf_counter() - started) * 1000.0,
                citations=[g1["citation"], g2["citation"], route_info["citation"]],
            )

        if amenity and sources.overpass is not None:
            city = session.profile.get("city", "").strip()
            if not city:
                return TaskResult(
                    task_id=task_id,
                    value={"kind": "ask_city"},
                    confidence=0.75,
                    source="dialogue_guard",
                    elapsed_ms=(time.perf_counter() - started) * 1000.0,
                )
            geo = await sources.nominatim.geocode(city)
            if geo is None:
                return TaskResult(
                    task_id=task_id,
                    value={"kind": "not_found", "query": city},
                    confidence=0.0,
                    source="nominatim_miss",
                    elapsed_ms=(time.perf_counter() - started) * 1000.0,
                )
            pois = await sources.overpass.find_pois(geo["lat"], geo["lon"], amenity)
            return TaskResult(
                task_id=task_id,
                value={"kind": "place_pois", "city": city, "amenity": amenity, "pois": pois},
                confidence=0.82 if pois else 0.0,
                source="nominatim->overpass",
                elapsed_ms=(time.perf_counter() - started) * 1000.0,
                citations=[geo["citation"]],
            )
    except SourceError as exc:
        return TaskResult(
            task_id=task_id,
            value={"kind": "source_unavailable", "source": "nominatim/osrm", "reason": str(exc)},
            confidence=0.0,
            source="source_error",
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
        )

    return TaskResult(
        task_id=task_id,
        value={"kind": "ask_city"},
        confidence=0.75,
        source="dialogue_guard",
        elapsed_ms=(time.perf_counter() - started) * 1000.0,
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

    # Symbolic inference rule firing for weather (e.g. umbrella recommendation).
    fired_rules: list[str] = []
    derived_advice: str | None = None
    precip_prob = (fc.get("daily") or {}).get("precip_prob_max")
    if precip_prob is not None:
        inf = _SYMBOLIC_ENGINE.forward_chain(
            [
                FactTuple(
                    entity=fc["place"],
                    relation="precip_prob_max",
                    value=str(precip_prob),
                    source="open_meteo",
                    confidence=0.75 if fc["stale"] else 0.90,
                )
            ]
        )
        fired_rules = inf.fired_rules
        for d in inf.derived:
            if d.relation == "advice":
                derived_advice = d.value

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
            "derived_advice": derived_advice,
            "fired_rules": fired_rules,
        },
        confidence=0.75 if fc["stale"] else 0.90,
        source="open_meteo",
        elapsed_ms=(time.perf_counter() - started) * 1000.0,
        citations=[fc["citation"]],
    )


async def _execute_attachments(
    task_id: str,
    raw_query: str,
    attachments: list[Attachment],
    started: float,
    *,
    options: dict[str, Any] | None = None,
) -> TaskResult | None:
    """Summarize or inspect attached text files referenced via @filename (future-plan baseline)."""
    if not attachments:
        return None
    known_att = {a.name for a in attachments}
    mentions = [m.casefold() for m in extract_file_mentions(raw_query, known_att)]
    low = raw_query.casefold()
    wants_summary = any(k in low for k in ("summarize", "summarise", "summary", "tldr", "read", "key points"))
    if not mentions and not wants_summary:
        return None

    selected = (
        [a for a in attachments if a.name.casefold() in mentions or any(a.name.casefold().startswith(m) for m in mentions)]
        if mentions
        else attachments
    )
    if not selected:
        return TaskResult(
            task_id=task_id,
            value={"kind": "not_found", "query": ", ".join(f"@{m}" for m in mentions)},
            confidence=0.0,
            source="attachment_miss",
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
        )

    cleaned_entries: list[tuple[Attachment, str, bool]] = []
    total_src_words = 0
    for att in selected:
        scan = sanitize_external_text(att.text)
        clean_body = _clean_text_for_summary(scan.sanitized, att.name)
        total_src_words += len(clean_body.split())
        cleaned_entries.append((att, clean_body, scan.flagged))

    ls = compute_length_spec(
        raw_query,
        source_words=total_src_words,
        num_sections=len(cleaned_entries),
        options=options,
    )

    summaries: list[dict[str, Any]] = []
    any_flagged = False
    remaining_words = ls.whole_max_words
    for att, clean_body, flagged in cleaned_entries:
        any_flagged = any_flagged or flagged
        if ls.mode == "compulsory" and remaining_words <= 0:
            break
        per_file_cap = (
            min(ls.section_max_words, remaining_words)
            if ls.mode == "compulsory"
            else min(ls.section_max_words, max(20, remaining_words))
        )
        top_sents = summarize_text(clean_body, top_k=max(2, min(8, round(per_file_cap / 20))))
        if not top_sents and clean_body:
            top_sents = [clean_body[:400]]
        capped_sents: list[str] = []
        used = 0
        for s in top_sents:
            w = len(s.split())
            if capped_sents and used + w > per_file_cap:
                break
            budget = max(1, per_file_cap - used) if ls.mode == "compulsory" else max(12, per_file_cap - used)
            capped = cap_text_words(s, budget, hard=(ls.mode == "compulsory"))
            capped_sents.append(capped)
            used += len(capped.split())
        remaining_words = max(0, remaining_words - used)
        summaries.append(
            {
                "name": att.name,
                "chars": len(att.text),
                "words": len(att.text.split()),
                "clean_words": len(clean_body.split()),
                "summary": capped_sents,
            }
        )
    return TaskResult(
        task_id=task_id,
        value={
            "kind": "attachment_summary",
            "files": summaries,
            "injection_flagged": any_flagged,
            "length_spec": ls.to_dict(),
        },
        confidence=0.90,
        source="attachment_textrank",
        elapsed_ms=(time.perf_counter() - started) * 1000.0,
    )


async def _run_single_task(
    task_id: str,
    args: dict[str, Any],
    frame: SemanticFrame,
    lang: LanguageInfo,
    session: SessionState,
    session_store: SessionStore,
    sources: SourceRegistry | None,
    *,
    attachments: list[Attachment] | None = None,
    options: dict[str, Any] | None = None,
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
    elif intent == "abstain_honest":
        value = {
            "kind": "abstain_honest",
            "reason": str(frame.constraint.get("reason") or "unsupported"),
        }
        conf, src = 0.0, "safety_guard"
    elif intent == "ambiguous":
        value = {
            "kind": "ambiguous",
            "target": frame.target,
            "candidates": list(frame.constraint.get("candidates") or []),
        }
        conf, src = 0.85, "dialogue_guard"
    elif intent == "pragmatic":
        reading = analyze_pragmatics(frame.target)
        value = {
            "kind": "pragmatic_cue",
            "cue": reading.cue if reading.cue != "neutral" else str(frame.constraint.get("pragmatic_cue") or "effort_or_tone"),
            "response": reading.response,
            "positive": list(reading.positive_hits),
            "negative": list(reading.negative_hits),
            "effort": list(reading.effort_hits),
            "break": list(reading.break_hits),
            "quantities": reading.quantity_hits,
        }
        conf, src = max(0.72, reading.confidence), "pragmatic_lexicon"
    elif intent == "composition":
        comp_kind = str(frame.constraint.get("comp_kind") or "essay")
        comp_val, comp_cites = await build_composition(
            frame.target,
            kind=comp_kind,
            sources=sources,
            profile=session.profile,
            options=options,
        )
        if (
            session_store is not None
            and isinstance(comp_val.get("draft"), dict)
            and hasattr(session_store, "get_discourse")
            and hasattr(session_store, "save_discourse")
        ):
            try:
                from assistant.types import DraftArtifact

                disc = session_store.get_discourse(session.session_id)
                new_draft = DraftArtifact.from_dict(comp_val["draft"])
                disc.active_draft = new_draft
                disc.draft_history[f"v{new_draft.version}"] = new_draft
                if len(disc.draft_history) > 4:
                    oldest_k = next(iter(disc.draft_history))
                    disc.draft_history.pop(oldest_k, None)
                session_store.save_discourse(session.session_id, disc)
            except Exception:
                pass
        return TaskResult(
            task_id=task_id,
            value=comp_val,
            confidence=0.88 if comp_val.get("grounded") else 0.82,
            source="composition_studio+wikipedia" if comp_val.get("grounded") else "composition_studio",
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
            citations=comp_cites,
        )
    elif intent == "creative":
        low_q = frame.target.casefold()
        model_prof = resolve_model_profile(str((options or {}).get("model") or "auto"))
        ls = compute_length_spec(frame.target, default_max_words=280, options=options)
        topic_guess = _extract_topic(frame.target)
        avoid_keys = _get_recent_creative(session.session_id, session_store)
        facts: list[str] = []
        cites: list[Citation] = []
        from assistant.nonfact.creative import extract_quoted_title

        quoted_poem_title = extract_quoted_title(frame.target)
        is_poem_or_haiku = ("poem" in low_q or "haiku" in low_q) and "story" not in low_q
        # Hard Wikipedia bypass for pure/quoted creative titles (never hijack "I remember, I remember" -> Remember the Titans!).
        skip_wiki_creative = bool(quoted_poem_title) and is_poem_or_haiku
        if not skip_wiki_creative and sources is not None and sources.wikipedia is not None and topic_guess not in {"morning", "the topic"}:
            prev_titles = {k[5:] for k in avoid_keys if k.startswith("wiki:")}
            want_more = "story" in low_q and (ls.whole_max_words >= 300 or any(k == f"topic:{topic_guess}" for k in avoid_keys))
            extra_q = [f"{topic_guess} history", f"{topic_guess} culture"] if (want_more and model_prof.search_again) else None
            facts, cites = await fetch_topic_facts(
                topic_guess,
                sources,
                max_sentences=6 if want_more else 4,
                skip_titles=prev_titles if (want_more and prev_titles) else None,
                extra_queries=extra_q,
            )
            # Drop unrelated Wikipedia hijacks whose title tokens miss the requested creative topic.
            if cites and is_poem_or_haiku:
                t_toks = set(re.findall(r"[a-z]{3,}", topic_guess.casefold()))
                c_toks = set(re.findall(r"[a-z]{3,}", cites[0].title.casefold()))
                if c_toks and (len(t_toks & c_toks) / max(1, len(c_toks))) < 0.5:
                    facts, cites = [], []
            if cites:
                _record_recent_creative(session.session_id, [f"wiki:{c.title}" for c in cites if c.title], session_store)
        if "haiku" in low_q:
            value = generate_haiku(frame.target, topic_override=topic_guess, seed=session.turn_count + len(avoid_keys) + 7)
            src = "creative_haiku"
        elif "story" in low_q:
            target_w = (
                int(sum(ls.approx_band_words) / 2)
                if ls.approx_band_words
                else (ls.whole_max_words if ls.mode != "auto" else (480 if ls.detail_requested else 240))
            )
            chars = _extract_characters(frame.target)
            value = generate_story(
                frame.target,
                seed=session.turn_count + len(avoid_keys) + 7,
                target_words=target_w,
                topic_override=topic_guess,
                facts=facts,
                characters=chars,
                avoid_keys=avoid_keys,
                use_lm=model_prof.use_lm,
            )
            _record_recent_creative(
                session.session_id,
                list(value.get("used_keys") or []) + [f"topic:{topic_guess}"],  # type: ignore[call-overload]
                session_store,
            )
            if ls.capped_notice:
                value["capped_notice"] = ls.capped_notice
            value["length_spec"] = ls.to_dict()
            src = "story_grammar+wikipedia" if facts else "story_grammar"
        else:
            import math as _math

            scheme = "AABB" if "aabb" in low_q else "ABAB"
            m_st = re.search(r"\b(\d+)\s+stanzas?\b", normalize_word_numbers(low_q))
            if m_st:
                stanzas = max(1, min(32, int(m_st.group(1))))
            elif ls.mode != "auto":
                target_pw = int(sum(ls.approx_band_words) / 2) if ls.approx_band_words else ls.whole_max_words
                stanzas = max(1, min(32, _math.ceil(target_pw / 32)))
            else:
                stanzas = 1
            value = generate_poem(
                frame.target,
                scheme=scheme,
                seed=session.turn_count + len(avoid_keys) + 7,
                topic_override=topic_guess,
                facts=facts,
                stanzas=stanzas,
                use_lm=model_prof.use_lm,
            )
            _record_recent_creative(session.session_id, [f"topic:{topic_guess}"], session_store)
            src = "poem_cmudict+wikipedia" if facts else "poem_cmudict"
        return TaskResult(
            task_id=task_id,
            value=value,
            confidence=0.87 if facts else 0.85,
            source=src,
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
            citations=cites,
        )
    elif intent in {"greeting", "who_are_you", "thanks", "goodbye"}:
        value = {"kind": intent, "turn_count": session.turn_count, "profile": session.profile}
        conf, src = 0.95, "template"
    elif intent in {"how_are_you", "identity", "help", "ack", "sorry"}:
        value = {"kind": intent, "turn_count": session.turn_count}
        conf, src = 0.93, "template"
    elif intent == "smalltalk":
        value = {"kind": "smalltalk", "mode": str(frame.constraint.get("mode") or "ack"), "turn_count": session.turn_count}
        conf, src = 0.92, "conversational_template"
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
    elif intent == "memory_attr_get":
        key = frame.target
        val = session.profile.get(key)  # type: ignore[assignment]
        value = {"kind": "memory_attr_get", "key": key, "value": val}
        conf, src = (0.95 if val else 0.70), "session_store"
    elif intent == "var_list":
        value = {"kind": "var_list", "vars": dict(session.vars)}
        conf, src = 0.95, "session_store"
    elif intent == "var_clear":
        updated = session_store.clear_vars(session.session_id)
        session.vars = updated.vars
        value = {"kind": "var_clear"}
        conf, src = 0.95, "session_store"
    elif intent == "var_forget":
        matched_key = next((k for k in session.vars if k.casefold() == frame.target.casefold()), frame.target)
        updated = session_store.delete_var(session.session_id, matched_key)
        session.vars = updated.vars
        value = {"kind": "var_forget", "key": matched_key}
        conf, src = 0.95, "session_store"
    elif intent == "memory_profile_dump":
        value = {"kind": "memory_profile_dump", "profile": dict(session.profile)}
        conf, src = 0.95, "session_store"
    elif intent == "memory_city":
        city = session.profile.get("city")
        value = {"kind": "memory_city", "city": city}
        conf, src = (0.95 if city else 0.70), "session_store"
    elif intent == "memory_remember":
        value = {
            "kind": "memory_remember",
            "turns": len(session.turns),
            "profile": dict(session.profile),
            "last_intent": session.last_intent,
        }
        conf, src = 0.92, "session_store"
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
    elif intent == "local_datetime":
        now = dt.datetime.now().astimezone()
        value = {
            "kind": "local_datetime",
            "date_formatted": now.strftime("%A, %d %B %Y"),
            "time_formatted": now.strftime("%H:%M (%Z)"),
            "iso": now.isoformat(timespec="seconds"),
        }
        conf, src = 1.0, "local_clock"
    elif intent == "summarize_last":
        scope = str(frame.constraint.get("summary_scope") or "last")
        assistant_turns = [t.text for t in session.turns if t.role == "assistant"]
        if not assistant_turns:
            value = {"kind": "not_found", "query": "previous assistant reply"}
            conf, src = 0.0, "session_store"
        else:
            picked = assistant_turns[-2:] if scope == "both" and len(assistant_turns) >= 2 else assistant_turns[-1:]
            cleaned_parts = []
            for part in picked:
                sp = re.sub(r"\n\s*\*\((?:summary|limit|file FTS5)\s*[·:].*\)\*\s*$", "", part, flags=re.IGNORECASE).strip()
                cleaned_parts.append(_clean_text_for_summary(sp or part))
            clean_prev = "\n".join(p for p in cleaned_parts if p)
            ls = compute_length_spec(frame.target, source_words=len(clean_prev.split()), options=options)
            target_w = (
                int(sum(ls.approx_band_words) / 2)
                if ls.approx_band_words
                else ls.whole_max_words
            )
            summary_txt, _meta = select_to_word_target(
                clean_prev, target_w, hard_cap=ls.whole_max_words, mode=ls.mode
            )
            if not summary_txt:
                summary_txt = clean_prev
            value = {"kind": "inline_summary", "summary": summary_txt, "source_words": len(clean_prev.split()), "length_spec": ls.to_dict()}
            conf, src = 0.90, "local_textrank"
    elif intent == "summarize_inline":
        stripped_src = re.sub(
            r"(?:^\s*(?:summarize|summarise|give (?:me )?a summary of|summary of|tldr)\s*[:\-]?\s+|[\s,;]+(?:summarize|summarise|tldr)\s*[?.!]*$)",
            "",
            frame.target,
            flags=re.IGNORECASE,
        ).strip()
        stripped_src = re.sub(
            r"\s*(?:in|to|under|within|about|around|near|compulsory|cunolosry|strictly|exactly|max(?:imum)?|at most)?\s*(?:\d+|one|two|three|four|five|ten|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand)(?:\s+(?:hundred|thousand|and|\w+))?\s+(?:words?|wrods?|wrds?|sentences?|paragraphs?)\s*[?.!]*$",
            "",
            stripped_src,
            flags=re.IGNORECASE,
        ).strip()
        clean_src = _clean_text_for_summary(stripped_src)
        ls = compute_length_spec(frame.target, source_words=len(clean_src.split()), options=options)
        target_w = (
            int(sum(ls.approx_band_words) / 2)
            if ls.approx_band_words
            else ls.whole_max_words
        )
        summary_txt, _meta = select_to_word_target(
            clean_src, target_w, hard_cap=ls.whole_max_words, mode=ls.mode
        )
        if not summary_txt:
            summary_txt = clean_src
        value = {
            "kind": "inline_summary",
            "summary": summary_txt,
            "source_words": len(clean_src.split()),
            "length_spec": ls.to_dict(),
            "auto_pasted": bool(frame.constraint.get("auto_pasted")),
        }
        conf, src = 0.86, "local_textrank"
    elif intent == "procedural":
        if sources is not None and sources.wikipedia is not None:
            proc_q = re.sub(r"^how (?:to|do i)\s+", "", frame.target, flags=re.IGNORECASE).strip(" ?!.")
            fake_frame = SemanticFrame(
                intent="factoid",
                target=frame.target,
                constraint={"subject": proc_q},
                confidence=0.78,
            )
            return await _execute_factoid(task_id, fake_frame, session, sources, started, options=options)
        value = {
            "kind": "not_wired",
            "intent": intent,
            "milestone": "Milestone 1/3 (Wikipedia adapter offline)",
            "source": args.get("source", "wikipedia"),
        }
        conf, src = 0.0, "pending:wikipedia"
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
    elif intent == "suggest":
        return await _execute_suggest(task_id, frame, sources, started)
    elif intent == "factoid":
        if sources is not None and (sources.wikipedia is not None or sources.wikidata is not None):
            return await _execute_factoid(task_id, frame, session, sources, started, options=options)
        value = {
            "kind": "not_wired",
            "intent": intent,
            "milestone": "Milestone 1 (Wikipedia & Wikidata adapters)",
            "source": args.get("source", "wikipedia"),
        }
        conf, src = 0.0, "pending:wikipedia"
    elif intent == "definition":
        # Free Dictionary API, Wiktionary, built-in 16k mini dictionary, and WordNet all work here.
        if sources is not None and (sources.dictionary is not None or sources.wiktionary is not None):
            return await _execute_definition(task_id, frame, sources, started)
        term = str(frame.constraint.get("term") or "").strip()
        if term and (lookup_local_dict(term) or lookup_senses(term)):
            return await _execute_definition(task_id, frame, sources, started)
        value = {
            "kind": "not_wired",
            "intent": intent,
            "milestone": "Milestone 3 (Wiktionary adapter)",
            "source": args.get("source", "wiktionary"),
        }
        conf, src = 0.0, "pending:wiktionary"
    elif intent == "place":
        if sources is not None and sources.nominatim is not None:
            return await _execute_place(task_id, frame, session, sources, started)
        value = {
            "kind": "not_wired",
            "intent": intent,
            "milestone": "Milestone 3 (Nominatim & OSRM adapters)",
            "source": args.get("source", "nominatim"),
        }
        conf, src = 0.0, "pending:nominatim"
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
    elif intent == "computation":
        from assistant.tools.maths import try_currency_parse

        fx_parsed = try_currency_parse(frame.target)
        if fx_parsed is not None and sources is not None and sources.frankfurter is not None:
            amt, src_ccy, dst_ccy = fx_parsed
            try:
                fx = await sources.frankfurter.convert(amt, src_ccy, dst_ccy)
            except SourceError as exc:
                return TaskResult(
                    task_id=task_id,
                    value={"kind": "source_unavailable", "source": "frankfurter", "reason": str(exc)},
                    confidence=0.0,
                    source="source_error",
                    elapsed_ms=(time.perf_counter() - started) * 1000.0,
                )
            if fx is not None:
                return TaskResult(
                    task_id=task_id,
                    value={"kind": "currency", **fx},
                    confidence=0.78 if fx["stale"] else 0.94,
                    source="frankfurter",
                    elapsed_ms=(time.perf_counter() - started) * 1000.0,
                    citations=[fx["citation"]],
                )
        from assistant.tools.maths import solve_maths

        out = solve_maths(frame.target, variables=session.vars, options=options)
        if out.assign_var is not None:
            vk, vv = out.assign_var
            updated = session_store.set_var(session.session_id, vk, vv)
            session.vars = updated.vars
        if out.ok and out.last_answer is not None:
            updated = session_store.set_var(session.session_id, "ans", out.last_answer)
            session.vars = updated.vars
        if out.kind == "division_by_zero":
            return TaskResult(
                task_id=task_id,
                value={"kind": "division_by_zero", "formatted": out.formatted},
                confidence=0.0,
                source="safe_math",
                elapsed_ms=(time.perf_counter() - started) * 1000.0,
            )
        if not out.ok:
            return TaskResult(
                task_id=task_id,
                value={"kind": "maths_error", "formatted": out.formatted, "error": out.error},
                confidence=0.0,
                source="safe_math",
                elapsed_ms=(time.perf_counter() - started) * 1000.0,
            )
        return TaskResult(
            task_id=task_id,
            value={
                "kind": out.kind,
                "formatted": out.formatted,
                "expression": out.expression,
                "recomputed_ok": out.recomputed_ok,
                "result": out.value,
                "method": out.method_name,
            },
            confidence=0.98 if out.recomputed_ok else 0.0,
            source="local_clock" if out.kind == "date_arithmetic" else ("safe_ast" if out.method_name in {"safe_ast", "variable", "follow_up"} else "maths_sympy"),
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
        )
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
    elif intent == "news":
        if sources is not None and sources.rss is not None:
            topic = str(frame.constraint.get("topic") or "top")
            limit = max(1, min(10, int(frame.constraint.get("limit") or 5)))
            feed = NEWS_FEEDS.get(topic, NEWS_FEEDS["top"])
            try:
                items = await sources.rss.fetch_headlines(feed, limit=limit)
            except SourceError as exc:
                value = {"kind": "source_unavailable", "source": "rss", "reason": str(exc)}
                conf, src = 0.0, "source_error"
            else:
                value = {"kind": "news", "topic": topic, "limit": limit, "items": items}
                conf, src = 0.85, "rss"
        else:
            value = {
                "kind": "not_wired",
                "intent": intent,
                "milestone": "RSS adapter",
                "source": "rss",
            }
            conf, src = 0.0, "pending:rss"
    elif intent == "keyless":
        if sources is not None and sources.keyless is not None:
            kl_cat = str(frame.constraint.get("category") or "").strip()
            kl_q = str(frame.constraint.get("query") or "").strip()
            kl_limit = max(1, min(15, int(frame.constraint.get("limit") or 5)))
            kl_extra = frame.constraint.get("extra_params")
            extra_map = dict(kl_extra) if isinstance(kl_extra, dict) else None
            try:
                found = await sources.keyless.lookup(
                    kl_cat,
                    kl_q,
                    limit=kl_limit,
                    extra_params=extra_map,
                )
            except SourceError as exc:
                value = {"kind": "source_unavailable", "source": f"keyless:{kl_cat}", "reason": str(exc)}
                conf, src = 0.0, "source_error"
            else:
                items = found.get("items") or []
                value = {
                    "kind": "keyless_results",
                    "category": kl_cat,
                    "query": kl_q,
                    "source": str(found.get("source") or "keyless"),
                    "items": items,
                }
                conf, src = 0.86, f"keyless:{found.get('source', kl_cat)}"
                elapsed = (time.perf_counter() - started) * 1000.0
                return TaskResult(
                    task_id=task_id,
                    value=value,
                    confidence=conf,
                    source=src,
                    elapsed_ms=elapsed,
                    citations=[
                        Citation(
                            source=str(found.get("source") or "keyless"),
                            title=str(it.get("title") or kl_cat),
                            url=str(it.get("url") or ""),
                            snippet=str(it.get("text") or "")[:180],
                        )
                        for it in items[:5]
                    ],
                )
        else:
            value = {
                "kind": "not_wired",
                "intent": intent,
                "milestone": "keyless API catalogue",
                "source": "keyless",
            }
            conf, src = 0.0, "pending:keyless"
    elif intent == "joke":
        if sources is not None and sources.joke is not None:
            j_count = max(1, min(10, int(frame.constraint.get("count") or 1)))
            j_cat = str(frame.constraint.get("category") or "Any")
            try:
                if hasattr(sources.joke, "random_jokes"):
                    jokes = await sources.joke.random_jokes(count=j_count, category=j_cat)
                else:
                    one = await sources.joke.random_joke()
                    jokes = [one] if one else []
            except SourceError as exc:
                value = {"kind": "source_unavailable", "source": "joke_api", "reason": str(exc)}
                conf, src = 0.0, "source_error"
            else:
                value = {
                    "kind": "joke",
                    "joke": jokes[0] if jokes else {},
                    "jokes": jokes,
                    "requested": j_count,
                    "category": j_cat,
                }
                conf, src = 0.85, "joke_api"
        else:
            value = {
                "kind": "not_wired",
                "intent": intent,
                "milestone": "joke adapter",
                "source": "joke_api",
            }
            conf, src = 0.0, "pending:joke"
    elif intent == "text_tool":
        value, conf, src = _execute_text_tool(frame)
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


def _execute_text_tool(frame: SemanticFrame) -> tuple[dict[str, Any], float, str]:
    """Local text tools: counting, palindromes, anagrams, transforms, hashing, emoji."""
    parsed = parse_text_tool(frame.target)
    if parsed is None:
        from assistant.tools.toolbox import ToolboxError, parse_toolbox, run_toolbox

        tb = parse_toolbox(frame.target)
        if tb is not None:
            try:
                return run_toolbox(tb), 0.93, "local_toolbox"
            except ToolboxError as exc:
                return {"kind": "toolbox_error", "op": str(tb.get("op") or ""), "error": str(exc)}, 0.3, "local_toolbox"
        return {"kind": "not_found", "query": frame.target}, 0.3, "text_tool_miss"

    tool = str(parsed.get("tool"))
    if tool == "count":
        kind = str(parsed.get("kind") or "words")
        text = str(parsed.get("text") or "")
        return (
            {"kind": "text_tool", "tool": "count", "unit": kind.rstrip("s"), "count": count_text(kind, text), "text": text},
            0.95,
            "local_text_tools",
        )
    if tool == "count_char":
        from assistant.tools.texttools import count_char

        char = str(parsed.get("char") or "")
        text = str(parsed.get("text") or "")
        return (
            {"kind": "text_tool", "tool": "count_char", "char": char, "count": count_char(char, text), "text": text},
            0.95,
            "local_text_tools",
        )
    if tool == "palindrome":
        text = str(parsed.get("text") or "")
        return (
            {"kind": "text_tool", "tool": "palindrome", "text": text, "answer": is_palindrome(text)},
            0.95,
            "local_text_tools",
        )
    if tool == "anagram":
        first = str(parsed.get("first") or "")
        second = str(parsed.get("second") or "")
        return (
            {"kind": "text_tool", "tool": "anagram", "first": first, "second": second,
             "answer": are_anagrams(first, second)},
            0.95,
            "local_text_tools",
        )
    if tool == "transform":
        op = str(parsed.get("op") or "")
        text = str(parsed.get("text") or "")
        return (
            {"kind": "text_tool", "tool": "transform", "op": op, "text": text, "result": transform_text(op, text)},
            0.95,
            "local_text_tools",
        )
    if tool == "hash":
        algo = str(parsed.get("algo") or "sha256")
        text = str(parsed.get("text") or "")
        return (
            {"kind": "text_tool", "tool": "hash", "algo": algo, "text": text, "digest": hash_text(algo, text)},
            0.95,
            "local_text_tools",
        )
    if tool == "strip_emoji":
        text = str(parsed.get("text") or "")
        return (
            {"kind": "text_tool", "tool": "strip_emoji", "text": text, "result": strip_emojis(text)},
            0.95,
            "local_text_tools",
        )
    if tool == "count_emoji":
        text = str(parsed.get("text") or "")
        return (
            {"kind": "text_tool", "tool": "count_emoji", "text": text, "count": count_emojis(text),
             "inventory": emoji_inventory(text)},
            0.95,
            "local_text_tools",
        )
    return {"kind": "not_found", "query": frame.target}, 0.3, "text_tool_miss"
