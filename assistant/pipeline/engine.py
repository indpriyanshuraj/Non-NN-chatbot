"""Pipeline orchestrator executing all 9 stages + multi-question splitting."""

from __future__ import annotations

import time
from typing import Awaitable, Callable

from assistant.config import Config
from assistant.nlp.length_control import compute_length_spec
from assistant.nlp.slots import split_multi_questions
from assistant.pipeline.execute import execute_plan
from assistant.pipeline.format import format_reply
from assistant.pipeline.language import identify_language_and_script
from assistant.pipeline.normalise import normalise
from assistant.pipeline.plan import plan as build_plan
from assistant.pipeline.suggestions import build_suggestions
from assistant.pipeline.realise import realise
from assistant.pipeline.thinking import build_thinking
from assistant.pipeline.route import route
from assistant.pipeline.understand import understand
from assistant.pipeline.verify import verify
from assistant.sources.registry import SourceRegistry
from assistant.storage.cache import CacheStore
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest, AnswerResponse, Citation, TraceEvent

TraceCallback = Callable[[TraceEvent], Awaitable[None]]
EventCallback = Callable[[str, dict[str, object]], Awaitable[None]]


class PipelineEngine:
    """Runs the 9-stage pipeline with real intermediate trace events."""

    def __init__(
        self,
        config: Config,
        session_store: SessionStore,
        sources: SourceRegistry | None = None,
        cache: CacheStore | None = None,
    ) -> None:
        self.config = config
        self.session_store = session_store
        self.sources = sources
        self.cache = cache

    async def run(
        self,
        request: AnswerRequest,
        *,
        on_trace: TraceCallback | None = None,
        on_event: EventCallback | None = None,
    ) -> AnswerResponse:
        # Multi-question splitting (build-plan §14): split only when below long-input threshold.
        raw_words = len(request.text.split())
        if not request.attachments and 0 < raw_words <= self.config.long_input_word_threshold:
            sub_questions = split_multi_questions(request.text, max_parts=5)
            if len(sub_questions) > 1:
                return await self._run_multi(
                    request, sub_questions, on_trace=on_trace, on_event=on_event
                )
        return await self._run_single(request, on_trace=on_trace, on_event=on_event)

    async def _run_multi(
        self,
        request: AnswerRequest,
        sub_questions: list[str],
        *,
        on_trace: TraceCallback | None = None,
        on_event: EventCallback | None = None,
    ) -> AnswerResponse:
        total_start = time.perf_counter()
        combined_trace: list[TraceEvent] = []
        combined_citations: list[Citation] = []
        answers: list[str] = []
        confs: list[float] = []
        first_lang = None

        split_ev = TraceEvent(
            stage="normalise",
            decision="multi_question_split",
            score=1.0,
            evidence={"sub_questions": sub_questions, "count": len(sub_questions)},
            elapsed_ms=(time.perf_counter() - total_start) * 1000.0,
        )
        combined_trace.append(split_ev)
        if on_trace is not None:
            await on_trace(split_ev)

        for idx, sub_q in enumerate(sub_questions, start=1):
            sub_resp = await self._run_single(
                AnswerRequest(session_id=request.session_id, text=sub_q, options=request.options)
            )
            if first_lang is None:
                first_lang = sub_resp.language
            answers.append(f"{idx}. {sub_resp.answer}")
            confs.append(sub_resp.confidence)
            combined_citations.extend(sub_resp.citations)
            for ev in sub_resp.trace:
                tagged = TraceEvent(
                    stage=ev.stage,
                    decision=f"[q{idx}] {ev.decision}",
                    score=ev.score,
                    evidence=ev.evidence,
                    elapsed_ms=ev.elapsed_ms,
                )
                combined_trace.append(tagged)
                if on_trace is not None:
                    await on_trace(tagged)

        assert first_lang is not None
        merged = format_reply("\n".join(answers), max_words=max(self.config.max_reply_words, 350))
        return AnswerResponse(
            answer=merged,
            trace=combined_trace,
            citations=combined_citations,
            confidence=min(confs) if confs else 0.0,
            language=first_lang,
            session_id=request.session_id,
            elapsed_ms=(time.perf_counter() - total_start) * 1000.0,
            route_class="multi",
            thinking=build_thinking(combined_trace),
            suggestions=build_suggestions(
                question=request.text, answer=merged, route_class="multi", citations=combined_citations
            ),
        )

    async def _run_single(
        self,
        request: AnswerRequest,
        *,
        on_trace: TraceCallback | None = None,
        on_event: EventCallback | None = None,
    ) -> AnswerResponse:
        total_start = time.perf_counter()
        trace: list[TraceEvent] = []
        session = self.session_store.load(request.session_id)

        async def emit(event: TraceEvent) -> None:
            trace.append(event)
            if on_trace is not None:
                await on_trace(event)

        # 1. normalise
        t0 = time.perf_counter()
        norm = normalise(request.text, long_word_threshold=self.config.long_input_word_threshold)
        await emit(
            TraceEvent(
                stage="normalise",
                decision="empty" if norm.is_empty else ("too_long" if norm.is_too_long else "normalised"),
                score=0.0 if norm.is_empty else 1.0,
                evidence={
                    "word_count": norm.word_count,
                    "sentence_count": len(norm.sentences),
                    "tokens_preview": norm.tokens[:12],
                },
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            )
        )

        # 2. identify_language_and_script
        t0 = time.perf_counter()
        lang = identify_language_and_script(norm.raw)
        await emit(
            TraceEvent(
                stage="identify_language_and_script",
                decision="abstain" if lang.abstained else (
                    "mixed" if lang.mixed else f"{lang.language}:{lang.script}"
                ),
                score=lang.confidence,
                evidence={
                    "language": lang.language,
                    "script": lang.script,
                    "romanized": lang.romanized,
                    "mixed": lang.mixed,
                    "supported": lang.supported,
                    "abstained": lang.abstained,
                    "span_count": len(lang.spans),
                    "spans": [s.to_dict() for s in lang.spans[:8]],
                },
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            )
        )

        # 3. understand
        t0 = time.perf_counter()
        frame = understand(norm, lang, session)
        await emit(
            TraceEvent(
                stage="understand",
                decision=frame.intent,
                score=frame.confidence,
                evidence=frame.to_dict(),
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            )
        )

        # 4. route
        t0 = time.perf_counter()
        routing = route(frame)
        await emit(
            TraceEvent(
                stage="route",
                decision=routing.question_class,
                score=routing.confidence,
                evidence={"default_sources": list(routing.default_sources)},
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            )
        )

        # 5. plan
        t0 = time.perf_counter()
        task_plan = build_plan(
            frame,
            routing,
            max_tasks=self.config.max_tasks_per_plan,
            max_retries=self.config.max_retries_per_task,
            deadline_ms=self.config.request_deadline_ms,
        )
        await emit(
            TraceEvent(
                stage="plan",
                decision=f"{len(task_plan.tasks)}_tasks",
                score=1.0,
                evidence=task_plan.to_dict(),
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            )
        )

        # 6. execute (with Milestone 6 case-base lookup & selectable model profile)
        t0 = time.perf_counter()
        from assistant.models import resolve_model_profile

        model_profile = resolve_model_profile(
            str((request.options or {}).get("model") or "auto")
        )
        effective_options = dict(request.options or {})
        effective_options["model"] = model_profile.id
        if model_profile.force_math_steps and "show_steps" not in effective_options:
            effective_options["show_steps"] = True
        effective_sources = None if model_profile.offline_only else self.sources
        ls_req = compute_length_spec(
            request.text,
            default_max_words=self.config.max_reply_words,
            options=effective_options,
        )
        reused_case = None
        if (
            self.cache is not None
            and not request.attachments
            and "@" not in request.text
            and ls_req.mode == "auto"
            and not ls_req.detail_requested
            and routing.question_class in {"factoid", "definition"}
        ):
            reused_case = self.cache.lookup_case(request.text, routing.question_class)

        async def _on_task_done(res: object) -> None:
            if on_event is not None:
                await on_event(
                    "dag",
                    {
                        "task_id": getattr(res, "task_id", ""),
                        "source": getattr(res, "source", ""),
                        "confidence": round(float(getattr(res, "confidence", 0.0)), 4),
                        "elapsed_ms": round(float(getattr(res, "elapsed_ms", 0.0)), 3),
                    },
                )

        if reused_case is not None:
            from assistant.types import TaskResult
            reused_cites = [Citation(**c) for c in (reused_case.get("citations") or []) if isinstance(c, dict)]
            results = [
                TaskResult(
                    task_id="t1",
                    value={"kind": "case_reuse", "answer": reused_case["answer"], "hits": reused_case["hits"]},
                    confidence=reused_case["confidence"],
                    source="case_base",
                    elapsed_ms=(time.perf_counter() - t0) * 1000.0,
                    citations=reused_cites,
                )
            ]
            await _on_task_done(results[0])
        else:
            results = await execute_plan(
                task_plan,
                frame,
                lang,
                session,
                self.session_store,
                sources=effective_sources,
                attachments=request.attachments,
                options=effective_options,
                on_task_done=_on_task_done,
            )
        citations: list[Citation] = []
        for res in results:
            citations.extend(res.citations)
        exec_score = max((r.confidence for r in results), default=0.0)
        await emit(
            TraceEvent(
                stage="execute",
                decision=results[0].source if results else "none",
                score=exec_score,
                evidence={
                    "results": [
                        {
                            "task_id": r.task_id,
                            "source": r.source,
                            "confidence": round(r.confidence, 4),
                            "elapsed_ms": round(r.elapsed_ms, 3),
                        }
                        for r in results
                    ]
                },
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            )
        )

        # 7. verify
        t0 = time.perf_counter()
        verification = verify(results)
        if on_event is not None:
            await on_event(
                "gate",
                {
                    "passed": verification.passed,
                    "confidence": round(verification.confidence, 4),
                    "reasons": verification.reasons,
                },
            )
        await emit(
            TraceEvent(
                stage="verify",
                decision="pass" if verification.passed else "fail",
                score=verification.confidence,
                evidence={"reasons": verification.reasons},
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            )
        )

        # 8. realise
        t0 = time.perf_counter()
        draft = realise(verification, lang, session)
        rank_evidence: dict[str, object] = {"char_count": len(draft), "turn_count": session.turn_count}
        if verification.primary and isinstance(verification.primary.value, dict):
            cands = verification.primary.value.get("candidates")
            if cands:
                rank_evidence["candidates"] = cands
        await emit(
            TraceEvent(
                stage="realise",
                decision=(
                    "case_base_reused"
                    if reused_case is not None
                    else ("ranked_candidate_realised" if "candidates" in rank_evidence else "template_realised")
                ),
                score=verification.confidence,
                evidence=rank_evidence,
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            )
        )

        # 9. format (respects user-requested or auto-scaled length caps without slicing summary footers)
        t0 = time.perf_counter()
        primary_kind = (
            verification.primary.value.get("kind")
            if verification.primary and isinstance(verification.primary.value, dict)
            else ""
        )
        if reused_case is not None:
            final_answer = str(reused_case["answer"])
        elif primary_kind in {
            "inline_summary",
            "attachment_summary",
            "file_qa",
            "file_diff",
            "file_compare",
            "file_list",
            "composition",
            "story",
            "poem",
        }:
            final_answer = draft.strip()
        else:
            final_answer = format_reply(
                draft,
                max_words=ls_req.whole_max_words,
                hard=(ls_req.mode == "compulsory"),
            )
        await emit(
            TraceEvent(
                stage="format",
                decision="case_base_reused" if reused_case is not None else "markdown_ready",
                score=1.0,
                evidence={"word_count": len(final_answer.split()), "length_spec": ls_req.to_dict()},
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            )
        )

        total_ms = (time.perf_counter() - total_start) * 1000.0

        effective_route = (
            "files"
            if primary_kind.startswith(("file_", "attachment_"))  # type: ignore[union-attr]
            else routing.question_class
        )
        # Milestone 6: log query and persist high-confidence reusable Q/A pairs.
        if self.cache is not None and not norm.is_empty:
            self.cache.log_query(
                norm.raw.strip(),
                effective_route,
                results[0].source if results else "none",
                verification.confidence,
                total_ms,
            )
            if (
                reused_case is None
                and verification.passed
                and not request.attachments
                and "@" not in request.text
                and not str(primary_kind or "").startswith(("file_", "attachment_"))
                and ls_req.mode == "auto"
                and not ls_req.detail_requested
            ):
                self.cache.store_case(
                    norm.raw.strip(),
                    effective_route,
                    final_answer,
                    [c.to_dict() for c in citations],
                    verification.confidence,
                )

        if not norm.is_empty:
            session.last_intent = frame.intent
            self.session_store.append_turn(
                session, "user", norm.raw.strip(), frame.intent, lang.language
            )
            self.session_store.append_turn(
                session, "assistant", final_answer, effective_route, "en"
            )

        return AnswerResponse(
            answer=final_answer,
            trace=trace,
            citations=citations,
            confidence=verification.confidence,
            language=lang,
            session_id=request.session_id,
            elapsed_ms=total_ms,
            route_class=effective_route,
            thinking=build_thinking(trace),
            model=model_profile.id,
            suggestions=build_suggestions(
                question=norm.raw,
                answer=final_answer,
                route_class=effective_route,
                citations=citations,
            ),
        )
