"""Pipeline orchestrator executing all 9 stages + multi-question splitting."""

from __future__ import annotations

import re
import time
from typing import Awaitable, Callable

from assistant.config import Config
from assistant.nlp.deixis import resolve_deixis
from assistant.nlp.length_control import compute_length_spec
from assistant.nlp.slots import split_multi_questions
from assistant.nlp.symbols import extract_symbols, normalize_math_symbols
from assistant.pipeline.continuity import (
    handle_chip_followup,
    handle_inline_aspect,
    handle_inline_summary,
    handle_memory_op,
    handle_symbol_reaction,
    handle_wait_or_cancel,
    update_discourse_after_turn,
)
from assistant.pipeline.execute import execute_plan
from assistant.pipeline.format import format_reply
from assistant.pipeline.language import identify_language_and_script
from assistant.pipeline.normalise import normalise
from assistant.pipeline.plan import plan as build_plan
from assistant.pipeline.realise import realise
from assistant.pipeline.route import route
from assistant.pipeline.source_detect import (
    detect_aspect,
    detect_input_topology,
    parse_memory_ops,
)
from assistant.pipeline.suggestions import build_suggestions
from assistant.pipeline.thinking import build_thinking
from assistant.pipeline.understand import understand
from assistant.pipeline.verify import verify
from assistant.sources.registry import SourceRegistry
from assistant.storage.cache import CacheStore
from assistant.storage.session import SessionStore
from assistant.types import (
    AnswerRequest,
    AnswerResponse,
    Citation,
    ControlFlowState,
    SubTaskSpec,
    TraceEvent,
    TurnIR,
)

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
        # Multi-question splitting (build-plan §14): skip for attachments, multiline pastes,
        # waiting/pending-input phrases, or chip follow-ups so continuity turns stay intact.
        raw_words = len(request.text.split())
        if (
            not request.attachments
            and 0 < raw_words <= self.config.long_input_word_threshold
        ):
            session_peek = self.session_store.load(request.session_id)
            disc_peek = self.session_store.get_discourse(request.session_id)
            sd_peek = detect_input_topology(
                request.text,
                attachments=request.attachments,
                session=session_peek,
                discourse=disc_peek,
            )
            sym_peek = extract_symbols(request.text)
            if (
                sd_peek.pending_action in {"none", "pause"}
                and not sd_peek.chip_action
                and sd_peek.input_topology == "plain_query"
                and not sym_peek.is_symbol_only
                and not parse_memory_ops(request.text, session_peek)
            ):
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

        sub_specs = [
            SubTaskSpec(id=f"q{i}", text=sq, status="pending")
            for i, sq in enumerate(sub_questions, start=1)
        ]
        for idx, (sub_q, spec) in enumerate(zip(sub_questions, sub_specs), start=1):
            spec.status = "running"

            async def _sub_trace(ev: TraceEvent, _idx: int = idx) -> None:
                tagged = TraceEvent(
                    stage=ev.stage,
                    decision=f"[q{_idx}] {ev.decision}",
                    score=ev.score,
                    evidence=ev.evidence,
                    elapsed_ms=ev.elapsed_ms,
                )
                combined_trace.append(tagged)
                if on_trace is not None:
                    await on_trace(tagged)

            sub_resp = await self._run_single(
                AnswerRequest(
                    session_id=request.session_id,
                    text=sub_q,
                    options=request.options,
                    attachments=request.attachments,
                ),
                on_trace=_sub_trace,
                on_event=on_event,
            )
            spec.route_hint = sub_resp.route_class
            spec.status = "done" if sub_resp.confidence >= 0.4 else "abstained"
            if first_lang is None:
                first_lang = sub_resp.language
            ans_body = sub_resp.answer.strip()
            # Keep structured Markdown headings clean inside multi-task replies!
            if ans_body.startswith("### "):
                answers.append(ans_body)
            else:
                label = sub_resp.route_class.replace("_", " ").title()
                answers.append(f"### {idx}. {label}\n\n{ans_body}")
            confs.append(sub_resp.confidence)
            combined_citations.extend(sub_resp.citations)

        assert first_lang is not None
        merged = format_reply("\n\n".join(answers), max_words=max(self.config.max_reply_words, 650))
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
        discourse = self.session_store.get_discourse(request.session_id)
        persisted_names = {f["name"] for f in self.session_store.list_files(request.session_id)}

        async def emit(event: TraceEvent) -> None:
            trace.append(event)
            if on_trace is not None:
                await on_trace(event)

        from assistant.models import resolve_model_profile

        model_profile = resolve_model_profile(
            str((request.options or {}).get("model") or "auto")
        )

        # Continuity P0: source topology, pending/wait slot, aspect, and memory ops.
        sd = detect_input_topology(
            request.text,
            attachments=request.attachments,
            session=session,
            discourse=discourse,
            persisted_file_names=persisted_names,
        )
        aspect = detect_aspect(sd.instruction_text or request.text, discourse)
        mem_ops = parse_memory_ops(request.text, session)
        relevant_memories = (
            self.session_store.search_memories(request.session_id, request.text, limit=8)
            if request.text.strip()
            else []
        )
        sym_signals = extract_symbols(request.text)
        # Keep passive emoji feedback even on mixed text+emoji turns.
        if sym_signals.reaction in {"confirm", "thanks", "humor", "emphasis"}:
            discourse.last_user_feedback = "positive"
        elif sym_signals.reaction in {"reject", "anger", "sarcasm"}:
            discourse.last_user_feedback = "negative"
        ir = TurnIR(
            raw_text=request.text,
            symbols=sym_signals,
            source_bindings=list(sd.source_bindings),
            input_topology=sd.input_topology,
            aspect=aspect,
            memory_ops=list(mem_ops),
            relevant_memories=relevant_memories,
            resolved_topic=discourse.active_topic.topic if (aspect.is_elliptical and discourse.active_topic) else None,
            pending_action=sd.pending_action,
            control=ControlFlowState(max_hops=3, deadline_ms=self.config.request_deadline_ms),
            effective_text=sd.effective_text or request.text,
        )

        async def record_back_route(from_stage: str, to_stage: str, reason: str, strategy: str, score: float = 0.0) -> bool:
            key = f"{to_stage}:{strategy}"
            elapsed_ms = (time.perf_counter() - total_start) * 1000.0
            if (
                ir.control.hop_count >= ir.control.max_hops
                or key in ir.control.visited_routes
                or (ir.control.deadline_ms - elapsed_ms) <= 250
            ):
                return False
            ir.control.hop_count += 1
            ir.control.visited_routes.append(key)
            ir.control.reenter_target = to_stage
            ir.control.reenter_reason = reason
            ev_data = {
                "from": from_stage,
                "to": to_stage,
                "reason": reason,
                "strategy": strategy,
                "hop": ir.control.hop_count,
                "max_hops": ir.control.max_hops,
            }
            ir.control.history.append(ev_data)
            await emit(
                TraceEvent(
                    stage=from_stage,
                    decision="back_route",
                    score=score,
                    evidence=ev_data,
                    elapsed_ms=elapsed_ms,
                )
            )
            return True

        async def finish_shortcut(
            answer_text: str,
            route_class: str,
            confidence: float,
            *,
            source_tag: str,
            decision_tag: str,
            citations: list[Citation] | None = None,
            primary_kind: str = "",
            persist_discourse_update: bool = True,
        ) -> AnswerResponse:
            cites = list(citations or [])
            lang_sc = identify_language_and_script(request.text) if request.text.strip() else identify_language_and_script("ok")
            ir.language = lang_sc
            await emit(
                TraceEvent(
                    stage="understand",
                    decision=decision_tag,
                    score=confidence,
                    evidence=ir.to_dict(),
                    elapsed_ms=(time.perf_counter() - total_start) * 1000.0,
                )
            )
            await emit(
                TraceEvent(
                    stage="route",
                    decision=route_class,
                    score=confidence,
                    evidence={"default_sources": [source_tag]},
                    elapsed_ms=0.0,
                )
            )
            await emit(
                TraceEvent(
                    stage="execute",
                    decision=source_tag,
                    score=confidence,
                    evidence={"shortcut": decision_tag},
                    elapsed_ms=0.0,
                )
            )
            await emit(
                TraceEvent(
                    stage="verify",
                    decision="pass" if confidence >= 0.6 else "abstain",
                    score=confidence,
                    evidence={"reasons": [decision_tag]},
                    elapsed_ms=0.0,
                )
            )
            final_answer = answer_text.strip()
            total_ms = (time.perf_counter() - total_start) * 1000.0
            sugs = build_suggestions(
                question=request.text,
                answer=final_answer,
                route_class=route_class,
                citations=cites,
            )
            if request.text.strip() or request.attachments:
                user_log = request.text.strip() or f"[attached: {', '.join(a.name for a in request.attachments)}]"
                session.last_intent = decision_tag
                # Sync latest discourse onto session so append_turn's save_state never clobbers pending/topics!
                session.discourse = self.session_store.get_discourse(request.session_id).to_dict()
                self.session_store.append_turn(session, "user", user_log, decision_tag, lang_sc.language)
                self.session_store.append_turn(session, "assistant", final_answer, route_class, "en")
            turn_id = session.turns[-1].turn_id if session.turns else ""
            if persist_discourse_update:
                updated_disc = update_discourse_after_turn(
                    discourse,
                    ir=ir,
                    session=session,
                    final_answer=final_answer,
                    citations=cites,
                    suggestions=sugs,
                    route_class=route_class,
                    primary_kind=primary_kind or decision_tag,
                    turn_id=turn_id,
                )
                self.session_store.save_discourse(request.session_id, updated_disc)
            return AnswerResponse(
                answer=final_answer,
                trace=trace,
                citations=cites,
                confidence=confidence,
                language=lang_sc,
                session_id=request.session_id,
                elapsed_ms=total_ms,
                route_class=route_class,
                thinking=build_thinking(trace),
                model=model_profile.id,
                suggestions=sugs,
            )

        deixis = resolve_deixis(
            request.text,
            discourse,
            session,
            persisted_file_names=sorted(persisted_names),
        )
        if deixis.has_pointer:
            ir.provenance_refs.append(deixis.to_dict())
            if deixis.resolved_label and not ir.resolved_topic:
                ir.resolved_topic = deixis.resolved_label

        # P0 Shortcut 1: explicit wait / ask-first-supply-later Turn 1 / file-attached-only / cancel.
        if sd.pending_action in {"wait", "clear"}:
            reply_txt, rc, conf = handle_wait_or_cancel(
                sd,
                attachments=request.attachments,
                session_store=self.session_store,
                session_id=request.session_id,
                discourse=discourse,
            )
            # Pending slot was just saved/cleared inside handle_wait_or_cancel; keep it intact!
            return await finish_shortcut(
                reply_txt,
                rc,
                conf,
                source_tag="discourse_pending",
                decision_tag=sd.input_topology,
                primary_kind=sd.input_topology,
                persist_discourse_update=False,
            )

        # Pointing / Deixis shortcut: ordinal drill-down ("explain the second point", "#2") or ambiguous pointer.
        if (
            deixis.has_pointer
            and not request.attachments
            and sd.pending_action not in {"wait", "clear", "bind"}
            and not sd.chip_action
            and deixis.pointer_kind in {"ordinal", "demonstrative"}
        ):
            if deixis.ambiguous:
                return await finish_shortcut(
                    deixis.clarification,
                    "ambiguous",
                    0.55,
                    source_tag="deixis_resolver",
                    decision_tag="deixis_ambiguous",
                    primary_kind="deixis_clarify",
                    persist_discourse_update=False,
                )
            if deixis.pointer_kind == "ordinal" and deixis.resolved_text:
                return await finish_shortcut(
                    f"### Pointing to {deixis.resolved_label.title()}\n\n> {deixis.resolved_text}\n\n"
                    "*Ask me to simplify it, check sources, or explore pros/cons of this specific point.*",
                    "memory",
                    0.92,
                    source_tag="deixis_resolver",
                    decision_tag="deixis_resolved",
                    primary_kind="deixis_ordinal",
                    persist_discourse_update=False,
                )

        # P1 Shortcut: standalone emoji/emoticon/symbol-only turns (never fall through to empty/unknown).
        if not request.attachments and sym_signals.is_symbol_only:
            sym_res = handle_symbol_reaction(sym_signals, discourse)
            if sym_res is not None:
                if self.cache is not None and discourse.last_user_feedback in {"positive", "negative"}:
                    self.cache.log_feedback(
                        request.session_id,
                        discourse.last_user_feedback,
                        source="emoji_reaction",
                        route_class=discourse.active_topic.last_answer_type if discourse.active_topic else "unknown",
                        query_preview=request.text,
                    )
                self.session_store.save_discourse(request.session_id, discourse)
                return await finish_shortcut(
                    sym_res[0],
                    sym_res[1],
                    sym_res[2],
                    source_tag="symbol_layer",
                    decision_tag=f"symbol_{sym_signals.reaction}",
                    primary_kind=f"symbol_{sym_signals.reaction}",
                    persist_discourse_update=False,
                )

        # P1 Shortcut: emoji/emoticon irony ("Great 😡", "5 stars 🙄") routed to pragmatics cleanly.
        if (
            not request.attachments
            and sym_signals.reaction in {"sarcasm", "anger", "reject"}
            and len(request.text.split()) <= 18
            and sd.input_topology == "plain_query"
        ):
            from assistant.nonfact.pragmatics import analyze_pragmatics

            prag = analyze_pragmatics(request.text)
            if prag.cue == "sarcasm_emoji":
                return await finish_shortcut(
                    prag.response,
                    "pragmatic",
                    prag.confidence,
                    source_tag="pragmatic_layer+symbols",
                    decision_tag="sarcasm_emoji",
                    primary_kind="pragmatic",
                )

        # P0 Shortcut 2: 4 previously unwired suggestions.py chip handlers.
        if sd.chip_action:
            if self.cache is not None:
                self.cache.log_feedback(
                    request.session_id,
                    "chip_click",
                    source=sd.chip_action,
                    route_class=discourse.active_topic.last_answer_type if discourse.active_topic else "unknown",
                    query_preview=request.text,
                )
            reply_txt, chip_cites, rc, conf = handle_chip_followup(sd.chip_action, discourse, session)
            return await finish_shortcut(
                reply_txt,
                rc,
                conf,
                source_tag="discourse_chip",
                decision_tag=sd.chip_action,
                citations=chip_cites,
                primary_kind=sd.chip_action,
            )

        # P0 Shortcut 3: structured memory mutations/recall (supersede, forget, clear_except, list).
        consume_turn_scope = False
        effective_input = request.text
        if mem_ops and sd.pending_action != "bind":
            first_op = mem_ops[0]
            if first_op.op == "turn_set":
                self.session_store.upsert_memory(
                    session.session_id,
                    category=first_op.category,
                    key=first_op.key,
                    value=first_op.value,
                    scope="turn",
                    explicit=True,
                )
                session = self.session_store.load(request.session_id)
                import re as _re

                m_trail = _re.match(
                    r"^\s*(?:for\s+this\s+(?:question|turn|message|calculation)|temporarily|just\s+for\s+now)\s*[,:\s]+"
                    r"(?:assume|let|set|suppose)?\s*[A-Za-z][A-Za-z0-9_]{0,18}\s*(?:=|is)\s*[^,;\n?!]{1,40}(?:[.,;]\s*(.+))?$",
                    request.text.strip(),
                    _re.IGNORECASE,
                )
                trailing = (m_trail.group(1) or "").strip() if m_trail else ""
                if trailing:
                    effective_input = trailing
                    consume_turn_scope = True
                else:
                    return await finish_shortcut(
                        f"Okay — for the next turn I'll temporarily assume **`{first_op.key}`** = `{first_op.value}`.",
                        "memory",
                        0.95,
                        source_tag="memory_store",
                        decision_tag="turn_scope_set",
                        primary_kind="turn_scope_set",
                    )
            else:
                reply_txt, rc, conf = handle_memory_op(first_op, self.session_store, session)
                return await finish_shortcut(
                    reply_txt,
                    rc,
                    conf,
                    source_tag="memory_store",
                    decision_tag=f"memory_{first_op.op}",
                    primary_kind=f"memory_{first_op.op}",
                )

        # DraftArtifact revision & continuation ("add cc ...", "change subject ...", "continue the email",
        # "remove ps", "make it shorter", "write a new one").
        is_repair_replay = bool((request.options or {}).get("_repair_replay"))
        if not request.attachments and not is_repair_replay and not sd.chip_action and discourse.active_draft is not None:
            from assistant.nonfact.drafts import apply_draft_revision, detect_draft_revision, render_draft

            draft_op = detect_draft_revision(request.text, discourse.active_draft)
            if draft_op is not None:
                if draft_op.op == "regenerate_new":
                    prev_d = discourse.active_draft
                    discourse.active_draft = None
                    self.session_store.save_discourse(request.session_id, discourse)
                    re_prompt = f"write a {prev_d.kind.replace('_', ' ')} about {prev_d.topic}"
                    if prev_d.to:
                        re_prompt += f" to {', '.join(prev_d.to)}"
                    if prev_d.cc:
                        re_prompt += f" cc {', '.join(prev_d.cc)}"
                    if prev_d.bcc:
                        re_prompt += f" bcc {', '.join(prev_d.bcc)}"
                    regen = await self.run(
                        AnswerRequest(
                            session_id=request.session_id,
                            text=re_prompt,
                            options={**(request.options or {}), "_repair_replay": True},
                        )
                    )
                    return AnswerResponse(
                        answer=f"*(Generated a fresh draft for **{prev_d.topic}**)*\n\n" + regen.answer,
                        trace=trace + regen.trace,
                        citations=regen.citations,
                        confidence=regen.confidence,
                        language=regen.language,
                        session_id=request.session_id,
                        elapsed_ms=(time.perf_counter() - total_start) * 1000.0,
                        route_class=regen.route_class,
                        thinking=build_thinking(trace + regen.trace),
                        model=model_profile.id,
                        suggestions=regen.suggestions,
                    )
                if draft_op.op == "list_drafts":
                    if not discourse.draft_history and discourse.active_draft is not None:
                        discourse.draft_history[f"v{discourse.active_draft.version}"] = discourse.active_draft
                    rows_md = [
                        f"- **`{k}`** — {v.kind.replace('_', ' ')} · `{v.subject}` (tone: `{v.tone}`)"
                        + (" *(active)*" if discourse.active_draft and v.version == discourse.active_draft.version else "")
                        for k, v in discourse.draft_history.items()
                    ]
                    reply_list = "### Saved Draft Versions\n\n" + ("\n".join(rows_md) if rows_md else "*No saved drafts yet.*")
                    return await finish_shortcut(
                        reply_list,
                        "composition",
                        0.95,
                        source_tag="draft_history",
                        decision_tag="draft_list",
                        primary_kind="draft_list",
                        persist_discourse_update=False,
                    )
                if draft_op.op == "diff_drafts":
                    from assistant.nonfact.coherence import diff_drafts

                    keys = list(discourse.draft_history.keys())
                    if len(draft_op.values) >= 2 and all(v in discourse.draft_history for v in draft_op.values[:2]):
                        ka, kb = draft_op.values[0], draft_op.values[1]
                    elif len(keys) >= 2:
                        ka, kb = keys[-2], keys[-1]
                    else:
                        return await finish_shortcut(
                            "Need at least two saved draft versions to compare — make an edit first (e.g. `add ... in cc` or `change subject to ...`).",
                            "composition",
                            0.80,
                            source_tag="draft_history",
                            decision_tag="draft_diff",
                            primary_kind="draft_diff",
                            persist_discourse_update=False,
                        )
                    diff_md = f"### Draft Diff (`{ka}` → `{kb}`)\n\n" + diff_drafts(
                        discourse.draft_history[ka],
                        discourse.draft_history[kb],
                        label_a=ka,
                        label_b=kb,
                    )
                    return await finish_shortcut(
                        diff_md,
                        "composition",
                        0.94,
                        source_tag="draft_history",
                        decision_tag="draft_diff",
                        primary_kind="draft_diff",
                        persist_discourse_update=False,
                    )
                if draft_op.op == "restore_draft":
                    keys = list(discourse.draft_history.keys())
                    target_k = draft_op.values[0] if draft_op.values else (keys[-2] if len(keys) >= 2 else "")
                    if not target_k or target_k not in discourse.draft_history:
                        return await finish_shortcut(
                            f"Could not find draft `{target_k or 'previous'}`. Available: {', '.join(f'`{k}`' for k in keys) or 'none'}.",
                            "composition",
                            0.72,
                            source_tag="draft_history",
                            decision_tag="draft_restore_miss",
                            primary_kind="draft_restore",
                            persist_discourse_update=False,
                        )
                    restored = discourse.draft_history[target_k]
                    discourse.active_draft = restored
                    self.session_store.save_discourse(request.session_id, discourse)
                    return await finish_shortcut(
                        f"{render_draft(restored)}\n\n*(restored draft `{target_k}`)*",
                        "composition",
                        0.94,
                        source_tag="draft_history",
                        decision_tag="draft_restore",
                        primary_kind="draft_restore",
                        persist_discourse_update=False,
                    )
                updated_draft, rev_note = apply_draft_revision(discourse.active_draft, draft_op)
                # Ensure v1 is archived before overwriting active_draft with v2+.
                prev_k = f"v{discourse.active_draft.version}"
                if prev_k not in discourse.draft_history:
                    discourse.draft_history[prev_k] = discourse.active_draft
                discourse.active_draft = updated_draft
                discourse.draft_history[f"v{updated_draft.version}"] = updated_draft
                while len(discourse.draft_history) > 4:
                    discourse.draft_history.pop(next(iter(discourse.draft_history)), None)
                self.session_store.save_discourse(request.session_id, discourse)
                rendered_draft = render_draft(updated_draft)
                meta = f"*(draft v{updated_draft.version} · {rev_note} · tone: {updated_draft.tone})*"
                return await finish_shortcut(
                    f"{rendered_draft}\n\n{meta}",
                    "composition",
                    0.92,
                    source_tag="draft_revision",
                    decision_tag=f"draft_{draft_op.op}",
                    primary_kind="draft_revision",
                    persist_discourse_update=False,
                )

        # Context Awareness & User-Correction Layer (meaning shift, fact correction,
        # wrong feedback, sticky/one-turn "instead, ...", topic switch-back, recall).
        if not request.attachments and not is_repair_replay and not sd.chip_action:
            from assistant.pipeline.repair import (
                build_replay_query,
                build_switch_back_reply,
                build_wrong_feedback_reply,
                detect_repair,
                find_matching_correction,
                format_context_status,
                format_repair_meta,
                record_correction,
                transform_last_answer,
            )

            rep = detect_repair(request.text, discourse)
            if rep is not None:
                if rep.kind == "context_status":
                    status_md = format_context_status(discourse, self.session_store, request.session_id)
                    return await finish_shortcut(
                        status_md,
                        "memory",
                        0.95,
                        source_tag="discourse_context",
                        decision_tag="context_status",
                        primary_kind="context_status",
                        persist_discourse_update=False,
                    )
                if rep.kind == "topic_switch_back":
                    sw_txt, ok_sw = build_switch_back_reply(rep.topic_target, discourse)
                    if ok_sw:
                        self.session_store.save_discourse(request.session_id, discourse)
                    return await finish_shortcut(
                        sw_txt,
                        "memory",
                        0.92 if ok_sw else 0.70,
                        source_tag="discourse_context",
                        decision_tag="topic_switch_back",
                        primary_kind="repair_topic_switch",
                        persist_discourse_update=False,
                    )
                if rep.kind == "clear_style":
                    discourse.active_style = ""
                    self.session_store.save_discourse(request.session_id, discourse)
                    return await finish_shortcut(
                        "Okay — cleared your sticky response style preference and returned to the default format.",
                        "memory",
                        0.95,
                        source_tag="discourse_context",
                        decision_tag="clear_style",
                        primary_kind="repair_clear_style",
                        persist_discourse_update=False,
                    )
                if rep.kind == "fact_correction":
                    self.session_store.upsert_memory(
                        request.session_id,
                        category="correction",
                        key=rep.corr_key,
                        value=rep.corr_value,
                        scope="persistent",
                        explicit=True,
                    )
                    record_correction(
                        discourse,
                        kind="fact_correction",
                        user_said=request.text,
                        replaced_topic=rep.old_term,
                        corrected_value=rep.corr_value,
                    )
                    self.session_store.save_discourse(request.session_id, discourse)
                    if self.cache is not None:
                        self.cache.log_feedback(
                            request.session_id,
                            "negative",
                            source="fact_correction",
                            route_class=discourse.last_route or "unknown",
                            query_preview=request.text,
                        )
                    old_note = f" (instead of `{rep.old_term}`)" if rep.old_term else ""
                    ack = (
                        f"Thanks for the correction — I saved **`{rep.corr_key}` → {rep.corr_value}**{old_note} "
                        "for this session and will recall it when you ask again. "
                        "*(User-supplied correction stored in session memory; external articles weren't overwritten.)*"
                    )
                    await emit(
                        TraceEvent(
                            stage="understand",
                            decision="repair",
                            score=0.94,
                            evidence=format_repair_meta(rep),
                            elapsed_ms=(time.perf_counter() - total_start) * 1000.0,
                        )
                    )
                    return await finish_shortcut(
                        ack,
                        "memory",
                        0.94,
                        source_tag="user_correction",
                        decision_tag="repair",
                        primary_kind="repair_fact_correction",
                        persist_discourse_update=False,
                    )
                if rep.kind == "meaning_shift":
                    replay_q = build_replay_query(rep, discourse)
                    record_correction(
                        discourse,
                        kind="meaning_shift",
                        user_said=request.text,
                        replaced_topic=rep.old_term or (discourse.active_topic.topic if discourse.active_topic else ""),
                        corrected_value=rep.replacement,
                    )
                    self.session_store.save_discourse(request.session_id, discourse)
                    if self.cache is not None:
                        self.cache.log_feedback(
                            request.session_id,
                            "negative",
                            source="meaning_shift",
                            route_class=discourse.last_route or "unknown",
                            query_preview=request.text,
                        )
                    if replay_q:
                        await emit(
                            TraceEvent(
                                stage="understand",
                                decision="repair",
                                score=0.93,
                                evidence=format_repair_meta(rep, replay_query=replay_q),
                                elapsed_ms=(time.perf_counter() - total_start) * 1000.0,
                            )
                        )
                        replayed = await self.run(
                            AnswerRequest(
                                session_id=request.session_id,
                                text=replay_q,
                                options={**(request.options or {}), "_repair_replay": True},
                            )
                        )
                        was_lbl = rep.old_term or (discourse.active_topic.topic if discourse.active_topic else "")
                        prefix = (
                            f"Got it — you meant **{rep.replacement}**"
                            + (f" instead of **{was_lbl}**" if was_lbl and was_lbl.casefold() != rep.replacement.casefold() else "")
                            + f". Re-ran as: `{replay_q}`\n\n"
                        )
                        return AnswerResponse(
                            answer=prefix + replayed.answer,
                            trace=trace + replayed.trace,
                            citations=replayed.citations,
                            confidence=replayed.confidence,
                            language=replayed.language,
                            session_id=request.session_id,
                            elapsed_ms=(time.perf_counter() - total_start) * 1000.0,
                            route_class=replayed.route_class,
                            thinking=build_thinking(trace + replayed.trace),
                            model=model_profile.id,
                            suggestions=replayed.suggestions,
                        )
                    # No prior substantive query to replay -> keep backwards-compatible repair reset reply.
                    await emit(
                        TraceEvent(
                            stage="understand",
                            decision="repair",
                            score=0.92,
                            evidence=format_repair_meta(rep),
                            elapsed_ms=(time.perf_counter() - total_start) * 1000.0,
                        )
                    )
                    return await finish_shortcut(
                        "Got it — I cleared the previous intent. Ask your question again for what you meant and I'll handle it fresh.",
                        "social",
                        0.92,
                        source_tag="template",
                        decision_tag="repair",
                        primary_kind="repair_reset",
                        persist_discourse_update=False,
                    )
                if rep.kind == "action_override":
                    if rep.sticky and rep.style:
                        discourse.active_style = rep.style
                    record_correction(
                        discourse,
                        kind="action_override",
                        user_said=request.text,
                        corrected_value=rep.style or rep.follow_up_action,
                    )
                    self.session_store.save_discourse(request.session_id, discourse)
                    if rep.no_web and rep.follow_up_action:
                        return await finish_shortcut(
                            f"Understood — I won't search Wikipedia for that. Send or attach **{rep.follow_up_action}** (e.g. paste text or `@filename`) and I'll analyze only that source.",
                            "memory",
                            0.90,
                            source_tag="discourse_context",
                            decision_tag="repair_no_web",
                            primary_kind="repair_action_override",
                            persist_discourse_update=False,
                        )
                    tr_txt, tr_rc, tr_conf = transform_last_answer(rep, discourse, session)
                    await emit(
                        TraceEvent(
                            stage="understand",
                            decision="repair",
                            score=tr_conf,
                            evidence=format_repair_meta(rep),
                            elapsed_ms=(time.perf_counter() - total_start) * 1000.0,
                        )
                    )
                    return await finish_shortcut(
                        tr_txt,
                        tr_rc,
                        tr_conf,
                        source_tag="discourse_style",
                        decision_tag="repair_action_override",
                        primary_kind="repair_action_override",
                        persist_discourse_update=False,
                    )
                if rep.kind == "wrong_feedback":
                    record_correction(discourse, kind="wrong_feedback", user_said=request.text)
                    self.session_store.save_discourse(request.session_id, discourse)
                    if self.cache is not None:
                        self.cache.log_feedback(
                            request.session_id,
                            "negative",
                            source="wrong_feedback",
                            route_class=discourse.last_route or "unknown",
                            query_preview=request.text,
                        )
                    await emit(
                        TraceEvent(
                            stage="understand",
                            decision="repair",
                            score=0.90,
                            evidence=format_repair_meta(rep),
                            elapsed_ms=(time.perf_counter() - total_start) * 1000.0,
                        )
                    )
                    return await finish_shortcut(
                        build_wrong_feedback_reply(discourse, hint=rep.follow_up_action),
                        "pragmatic",
                        0.90,
                        source_tag="discourse_context",
                        decision_tag="repair",
                        primary_kind="repair_wrong_feedback",
                        persist_discourse_update=False,
                    )
            else:
                # Check if the user is re-asking something they explicitly corrected earlier in this session.
                corr_hit = find_matching_correction(request.text, self.session_store, request.session_id)
                if corr_hit is not None:
                    ckey, cval = corr_hit
                    return await finish_shortcut(
                        f"Earlier in this session you corrected **`{ckey}`** to **{cval}**.\n\n"
                        "*(Recalled from your session corrections — say `reset` or give a new correction anytime to update it.)*",
                        "memory",
                        0.95,
                        source_tag="user_correction_recall",
                        decision_tag="correction_recall",
                        primary_kind="correction_recall",
                        persist_discourse_update=False,
                    )

        # Continuity fix 1: Missing `@filename` mentions (e.g. `@elements.json` not uploaded in this session).
        # Never strip `@` and fall through to Wikipedia ("JSONP"!).
        if not is_repair_replay:
            from assistant.pipeline.files import extract_file_mentions

            known_all = {a.name for a in request.attachments} | set(persisted_names)
            raw_mentions = extract_file_mentions(request.text, known_all)
            missing_files = [
                m for m in raw_mentions
                if m.casefold() not in {k.casefold() for k in known_all}
            ]
            if missing_files and not request.attachments:
                miss_str = ", ".join(f"`@{m}`" for m in missing_files[:4])
                return await finish_shortcut(
                    f"I couldn't find {miss_str} in this session's uploaded files, so I didn't search Wikipedia for it.\n\n"
                    "Please attach or upload the file first, then re-send your question.",
                    "files",
                    0.2,
                    source_tag="session_files_missing",
                    decision_tag="missing_file_mention",
                    primary_kind="missing_file_mention",
                    persist_discourse_update=False,
                )

        # Continuity fix 2: "Another one" / "One more" / "Give me another" right after a creative,
        # composition, or joke turn — replay a fresh variant instead of Wikipedia's "Another One" album!
        if (
            not request.attachments
            and not is_repair_replay
            and re.match(
                r"^\s*(?:another\s+one|one\s+more|give\s+me\s+another|write\s+another|make\s+another|try\s+another)(?:\s+one)?\s*[.!?]*\s*$",
                request.text,
                re.IGNORECASE,
            )
        ):
            prev_route = discourse.last_route or (discourse.active_topic.last_answer_type if discourse.active_topic else "")
            if prev_route in {"creative", "composition", "social"} and discourse.last_user_query:
                replay = await self.run(
                    AnswerRequest(
                        session_id=request.session_id,
                        text=discourse.last_user_query,
                        options={**(request.options or {}), "_repair_replay": True},
                    )
                )
                return AnswerResponse(
                    answer=replay.answer,
                    trace=trace + replay.trace,
                    citations=replay.citations,
                    confidence=replay.confidence,
                    language=replay.language,
                    session_id=request.session_id,
                    elapsed_ms=(time.perf_counter() - total_start) * 1000.0,
                    route_class=replay.route_class,
                    thinking=build_thinking(trace + replay.trace),
                    model=model_profile.id,
                    suggestions=replay.suggestions,
                )
            if discourse.active_draft is not None:
                prev_d = discourse.active_draft
                re_prompt = f"write a {prev_d.kind.replace('_', ' ')} about {prev_d.topic}"
                if prev_d.to:
                    re_prompt += f" to {', '.join(prev_d.to)}"
                replay = await self.run(
                    AnswerRequest(
                        session_id=request.session_id,
                        text=re_prompt,
                        options={**(request.options or {}), "_repair_replay": True},
                    )
                )
                return AnswerResponse(
                    answer=replay.answer,
                    trace=trace + replay.trace,
                    citations=replay.citations,
                    confidence=replay.confidence,
                    language=replay.language,
                    session_id=request.session_id,
                    elapsed_ms=(time.perf_counter() - total_start) * 1000.0,
                    route_class=replay.route_class,
                    thinking=build_thinking(trace + replay.trace),
                    model=model_profile.id,
                    suggestions=replay.suggestions,
                )

        # Continuity fix 3: Resolve bare pronoun follow-ups ("Tell more about her", "What if she would alive")
        # using built-in pronoun person/number/gender rules + 300+ name gender lexicon across active topic & stack!
        if (
            not request.attachments
            and not is_repair_replay
            and (discourse.active_topic or discourse.topic_stack)
        ):
            pron_m = re.search(
                r"\b(?:tell\s+(?:me\s+)?more\s+about|about|what\s+if|if|did|was|is)\s+(her|him|them|she|he)\b"
                r"|\b(?:tell\s+(?:me\s+)?more\s+about|about|explain)\s+(it)\b",
                effective_input,
                re.IGNORECASE,
            )
            if pron_m:
                from assistant.nlp.lexicon import resolve_pronoun_candidate

                _grp_idx = 1 if pron_m.group(1) else 2
                _bad = {"her", "him", "she", "he", "it", "its", "they", "them"}
                _cands: list[str] = []
                if discourse.active_topic and discourse.active_topic.topic:
                    _t0 = discourse.active_topic.topic.split(" — ", 1)[0].strip()
                    if _t0 and _t0.casefold() not in _bad:
                        _cands.append(_t0)
                for _tf in reversed(discourse.topic_stack):
                    _tk = _tf.topic.split(" — ", 1)[0].strip()
                    if _tk and _tk.casefold() not in _bad and _tk not in _cands:
                        _cands.append(_tk)
                _picked = resolve_pronoun_candidate(pron_m.group(_grp_idx), _cands)
                if _picked:
                    start_p, end_p = pron_m.span(_grp_idx)
                    effective_input = f"{effective_input[:start_p]}{_picked}{effective_input[end_p:]}"

        # Canonical Entity Lock (Gemini review: fixes "Mahatma Gandhi" -> "Gandhi" -> "Rahul Gandhi" drift!).
        if (
            not request.attachments
            and not is_repair_replay
            and discourse.active_topic
            and discourse.active_topic.topic
        ):
            _canon_ent = discourse.active_topic.topic.split(" — ", 1)[0].strip()
            _canon_words = _canon_ent.split()
            if len(_canon_words) >= 2 and all(w[:1].isupper() for w in _canon_words[:2]):
                _surname = _canon_words[-1]
                # Rewrite bare surname ONLY when full canonical entity isn't already present
                # and no other capitalized first name precedes it (e.g. don't rewrite "Rahul Gandhi"!).
                if (
                    len(_surname) >= 4
                    and _canon_ent.casefold() not in effective_input.casefold()
                    and re.search(rf"\b(?:of|about|for|on|did|was|is)\s+{re.escape(_surname)}\b", effective_input, re.IGNORECASE)
                    and not re.search(rf"\b[A-Z][a-z]{{2,}}\s+{re.escape(_surname)}\b", effective_input)
                ):
                    effective_input = re.sub(
                        rf"\b{re.escape(_surname)}\b",
                        _canon_ent,
                        effective_input,
                        count=1,
                        flags=re.IGNORECASE,
                    )

        # P3: Aspect-aware section RAG ("pros of rain", "cons", "mechanism", "tell me more")
        # checks cached article_sections (even offline!) and on-demand Wikipedia parse sections
        # before falling through to generic factoid/weather routes.
        if (
            self.cache is not None
            and not request.attachments
            and sd.input_topology in {"plain_query", "reference_previous_source"}
            and not sd.chip_action
            and aspect.primary in {"pros", "cons", "pros_and_cons", "mechanism", "examples", "history", "cost_scale", "expand"}
        ):
            from assistant.pipeline.rag import retrieve_aspect_answer

            active_topic_name = discourse.active_topic.topic if discourse.active_topic else ""
            seen_h = set(discourse.active_topic.unread_sentence_hashes) if discourse.active_topic else set()
            rag_res = await retrieve_aspect_answer(
                effective_input,
                aspect,
                cache=self.cache,
                sources=None if model_profile.offline_only else self.sources,
                active_topic=active_topic_name,
                seen_hashes=seen_h if aspect.primary == "expand" else None,
            )
            if rag_res is not None:
                if discourse.active_topic is not None and discourse.active_topic.topic.casefold() == rag_res.topic.casefold():
                    discourse.active_topic.available_headings = list(dict.fromkeys(
                        discourse.active_topic.available_headings + rag_res.available_headings
                    ))[:24]
                    discourse.active_topic.covered_sections = list(dict.fromkeys(
                        discourse.active_topic.covered_sections + rag_res.matched_headings
                    ))[:24]
                    discourse.active_topic.unread_sentence_hashes = list(dict.fromkeys(
                        discourse.active_topic.unread_sentence_hashes + rag_res.used_sentence_hashes
                    ))[-120:]
                else:
                    from assistant.types import TopicFrame

                    discourse.active_topic = TopicFrame(
                        topic=rag_res.topic,
                        source_title=rag_res.topic,
                        available_headings=rag_res.available_headings[:24],
                        covered_sections=rag_res.matched_headings[:24],
                        unread_sentence_hashes=rag_res.used_sentence_hashes[-120:],
                        last_answer_type=rag_res.aspect,
                        last_citations=[c.to_dict() for c in rag_res.citations[:6]],
                    )
                ir.resolved_topic = rag_res.topic
                self.session_store.save_discourse(request.session_id, discourse)
                return await finish_shortcut(
                    rag_res.answer,
                    "factoid",
                    rag_res.confidence,
                    source_tag=rag_res.source,
                    decision_tag=f"aspect_rag_{rag_res.aspect}",
                    citations=rag_res.citations,
                    primary_kind=f"aspect_rag_{rag_res.aspect}",
                )

        # P0 Binding: Turn 2 fulfilled a pending waiting task (ask-first/paste-later or file-first/ask-later).
        if sd.pending_action == "bind":
            discourse.pending = None
            self.session_store.save_discourse(request.session_id, discourse)
            effective_input = sd.effective_text or request.text
            await record_back_route(
                "understand",
                "understand",
                "pending_task_merge",
                "pending_bind",
                score=1.0,
            )
            await emit(
                TraceEvent(
                    stage="understand",
                    decision="pending_fulfilled",
                    score=1.0,
                    evidence={
                        "topology": sd.input_topology,
                        "bound_sources": [b.to_dict() for b in sd.source_bindings],
                        "instruction": sd.instruction_text[:120],
                    },
                    elapsed_ms=(time.perf_counter() - total_start) * 1000.0,
                )
            )
            if sd.payload_text and not request.attachments and "@" not in sd.effective_text:
                if aspect.primary in {"pros", "cons", "pros_and_cons"}:
                    asp_res = handle_inline_aspect(sd.payload_text, sd.instruction_text, aspect.primary)
                    if asp_res is not None:
                        return await finish_shortcut(
                            asp_res[0],
                            "memory",
                            asp_res[1],
                            source_tag="inline_aspect",
                            decision_tag=f"pending_inline_{aspect.primary}",
                            primary_kind="inline_summary",
                        )
                sum_txt, sum_conf = handle_inline_summary(
                    sd.payload_text,
                    instruction=sd.instruction_text or (discourse.active_topic.last_answer_type if discourse.active_topic else ""),
                    auto_bound=True,
                )
                return await finish_shortcut(
                    sum_txt,
                    "memory",
                    sum_conf,
                    source_tag="local_textrank",
                    decision_tag="pending_inline_summary",
                    primary_kind="inline_summary",
                )
        elif sd.input_topology in {"inline_text_then_query", "query_then_inline_text"} and sd.payload_text:
            effective_input = sd.effective_text
            if aspect.primary in {"pros", "cons", "pros_and_cons"}:
                asp_res = handle_inline_aspect(sd.payload_text, sd.instruction_text, aspect.primary)
                if asp_res is not None:
                    return await finish_shortcut(
                        asp_res[0],
                        "memory",
                        asp_res[1],
                        source_tag="inline_aspect",
                        decision_tag=f"inline_{aspect.primary}",
                        primary_kind="inline_summary",
                    )
            sum_txt, sum_conf = handle_inline_summary(
                sd.payload_text,
                instruction=sd.instruction_text or request.text,
                auto_bound=False,
            )
            return await finish_shortcut(
                sum_txt,
                "memory",
                sum_conf,
                source_tag="local_textrank",
                decision_tag="inline_summary",
                primary_kind="inline_summary",
            )

        # P0/Reasoning shortcut: counterfactual ("what happens if...") and decision ("should I X or Y?")
        # questions MUST run deep_reason() with clean concept extraction rather than letting raw
        # Wikipedia search match filler verbs like "disappeared" ("List of people who disappeared...").
        if (
            not request.attachments
            and sd.input_topology == "plain_query"
            and not sd.chip_action
            and len(effective_input.split()) >= 4
        ):
            from assistant.nlp.frames import extract_compositional_frame as _early_frame
            from assistant.pipeline.reasoning import classify_reasoning_mode as _early_rm, deep_reason as _early_dr
            from assistant.pipeline.understand import understand as _peek_understand

            _early_f = _early_frame(effective_input)
            _early_mode = _early_rm(effective_input)
            if _early_mode in {"counterfactual", "decision", "temporal", "spatial"} or any(
                r in _early_f.required_reasoning for r in ("temporal", "spatial")
            ):
                _early_norm = normalise(effective_input, long_word_threshold=self.config.long_input_word_threshold)
                _early_lang = identify_language_and_script(_early_norm.raw)
                _early_frame_sem = _peek_understand(_early_norm, _early_lang, session)
                if _early_frame_sem.intent not in {"abstain_honest", "computation", "creative", "composition", "comparison"}:
                    _r_res = await _early_dr(
                        _early_norm.raw,
                        session=session,
                        session_store=self.session_store,
                        cache=self.cache,
                        discourse=discourse,
                        sources=None if model_profile.offline_only else self.sources,
                    )
                    # Only intercept temporal/spatial early when we actually derived a grounded answer.
                    if _early_mode in {"counterfactual", "decision"} or _r_res.grounded:
                        await emit(
                            TraceEvent(
                                stage="execute",
                                decision="deep_reasoning",
                                score=_r_res.confidence,
                                evidence={
                                    "mode": _r_res.mode,
                                    "frame": _r_res.frame,
                                    "answer_status": _r_res.answer_status,
                                    "concepts": _r_res.concepts,
                                    "rules_fired": _r_res.rules_fired,
                                    "evidence_sources": _r_res.evidence_sources,
                                    "grounded": _r_res.grounded,
                                },
                                elapsed_ms=(time.perf_counter() - total_start) * 1000.0,
                            )
                        )
                        return await finish_shortcut(
                            _r_res.answer,
                            "reasoning",
                            _r_res.confidence,
                            source_tag="deep_reasoning",
                            decision_tag="deep_reasoning",
                            citations=_r_res.citations,
                            primary_kind=f"reasoning_{_r_res.mode}",
                        )

        # Normalize "hello alice@gmail.com" / greeting with email/handle before reasoning or Wikipedia!
        if (
            not request.attachments
            and "@" in effective_input
            and re.match(r"^\s*(?:hi|hello|hey|namaste|good\s+(?:morning|afternoon|evening))\b", effective_input, re.IGNORECASE)
            and len(effective_input.split()) <= 5
            and "?" not in effective_input
            and not re.search(r"\b(?:weather|time|date|define|solve|calculate|summarize|who|what|when|where|why|how)\b", effective_input, re.IGNORECASE)
        ):
            return await finish_shortcut(
                "Hello! What can I help you look up, calculate, write, or analyze today?",
                "social",
                0.94,
                source_tag="template",
                decision_tag="greeting",
                primary_kind="greeting",
                persist_discourse_update=False,
            )

        # Normalize Unicode math operators cleanly for pure math turns while keeping raw text intact.
        if sym_signals.operators and re.search(r"\d", effective_input):
            cand_math = normalize_math_symbols(effective_input)
            if not re.search(r"\b(?:what is the|who|when|where|explain|write|summarize)\b", effective_input, re.IGNORECASE):
                effective_input = cand_math

        # 1. normalise
        t0 = time.perf_counter()
        norm = normalise(effective_input, long_word_threshold=self.config.long_input_word_threshold)
        ir.clean_text = norm.cleaned
        ir.sentences = list(norm.sentences)
        ir.tokens = list(norm.tokens)
        ir.symbols = sym_signals
        await emit(
            TraceEvent(
                stage="normalise",
                decision="empty" if norm.is_empty else ("too_long" if norm.is_too_long else "normalised"),
                score=0.0 if norm.is_empty else 1.0,
                evidence={
                    "word_count": norm.word_count,
                    "sentence_count": len(norm.sentences),
                    "tokens_preview": norm.tokens[:12],
                    "input_topology": ir.input_topology,
                    "symbols": sym_signals.to_dict(),
                },
                elapsed_ms=(time.perf_counter() - t0) * 1000.0,
            )
        )

        # 2. identify_language_and_script
        t0 = time.perf_counter()
        lang = identify_language_and_script(norm.raw)
        ir.language = lang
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

        # 3–7. Bounded re-entrant loop: understand → route → plan → execute → verify (P2).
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

        # Keep loop variables clearly bound for stages 8–9.
        loop_norm = norm
        skip_understand = False
        reused_case = None
        results: list = []
        citations: list[Citation] = []

        while True:
            if not skip_understand:
                t0 = time.perf_counter()
                frame = understand(loop_norm, lang, session)
                ir.frame = frame
                await emit(
                    TraceEvent(
                        stage="understand",
                        decision=frame.intent,
                        score=frame.confidence,
                        evidence={**frame.to_dict(), "turn_ir": ir.to_dict()},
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
            skip_understand = False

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
            reused_case = None
            if (
                self.cache is not None
                and ir.control.hop_count == 0
                and not request.attachments
                and "@" not in request.text
                and sd.input_topology == "plain_query"
                and sd.pending_action not in {"bind", "wait", "clear"}
                and not consume_turn_scope
                and ls_req.mode == "auto"
                and not ls_req.detail_requested
                and routing.question_class in {"factoid", "definition"}
            ):
                reused_case = self.cache.lookup_case(request.text, routing.question_class)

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
            citations = []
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

            if verification.passed or frame.intent in {"abstain_honest", "empty", "too_long", "unsupported_language"}:
                break

            # Back-route 1: verify → understand for unresolved elliptical follow-up against active_topic.
            active_topic = discourse.active_topic.topic.strip() if discourse.active_topic else ""
            if (
                active_topic
                and ir.aspect.is_elliptical
                and ir.aspect.primary == "overview"
                and active_topic.casefold() not in loop_norm.raw.casefold()
                and effective_sources is not None
                and await record_back_route(
                    "verify",
                    "understand",
                    "unresolved_ellipsis_retry",
                    "ellipsis_retry",
                    score=verification.confidence,
                )
            ):
                loop_norm = normalise(
                    f"{active_topic} {loop_norm.raw}",
                    long_word_threshold=self.config.long_input_word_threshold,
                )
                ir.resolved_topic = active_topic
                continue

            # Back-route 2: verify → plan with aspect/topic query expansion on retrieval miss.
            # ONLY substitute active_topic when the question is genuinely elliptical ("its pros?");
            # never overwrite an explicitly named topic like "Tell advantage of Minecraft"!
            if (
                effective_sources is not None
                and (
                    routing.question_class in {"factoid", "definition", "procedural"}
                    or ir.aspect.primary != "overview"
                )
                and any(r in verification.reasons for r in ("retrieval_miss", "honest_abstain"))
            ):
                fallback_q = ""
                if ir.aspect.is_elliptical and active_topic and ir.aspect.primary in {"pros", "cons", "pros_and_cons", "mechanism", "examples", "history", "cost_scale"}:
                    fallback_q = f"{active_topic} {' '.join(ir.aspect.section_aliases[:2])}".strip()
                elif ir.aspect.section_aliases and frame.target:
                    cleaned_t = re.sub(
                        r"^(?:tell|give|list|show|what\s+are(?:\s+the)?)\s+(?:me\s+)?",
                        "",
                        frame.target,
                        flags=re.IGNORECASE,
                    )
                    cleaned_t = re.sub(
                        r"\b(?:pros|cons|advantages?|disadvantages?|benefits?|drawbacks?)\s+(?:of|for)\b",
                        "",
                        cleaned_t,
                        flags=re.IGNORECASE,
                    ).strip(" ?.")
                    fallback_q = f"{cleaned_t or frame.target} {ir.aspect.section_aliases[0]}".strip()
                if (
                    fallback_q
                    and fallback_q.casefold() != frame.target.casefold()
                    and await record_back_route(
                        "verify",
                        "plan",
                        "retrieval_miss_aspect_fallback",
                        "aspect_fallback",
                        score=verification.confidence,
                    )
                ):
                    frame.target = fallback_q
                    frame.intent = "factoid"
                    routing = route(frame)
                    skip_understand = True
                    continue

            break

        # 8. Deep reasoning fallback (replaces canned "not sure how to handle that" wall).
        # Fires when verification failed on non-safety/non-empty turns that are either
        # unknown/ambiguous OR carry an explicit reasoning cue (causal/counterfactual/decision/
        # relation/quantitative/problem_solving) — never overrides honest safety/factoid abstentions!
        from assistant.pipeline.reasoning import classify_reasoning_mode as _classify_rm

        _rm_mode = _classify_rm(norm.raw) if (not verification.passed and norm.word_count >= 2) else "general_synthesis"
        if (
            not verification.passed
            and frame.intent not in {"abstain_honest", "empty", "too_long", "unsupported_language", "ambiguous", "contradictory_constraints"}
            and (
                routing.question_class in {"unknown", "ambiguous"}
                or _rm_mode != "general_synthesis"
            )
            and not reused_case
            and norm.word_count >= 2
        ):
            from assistant.pipeline.reasoning import deep_reason

            t_r = time.perf_counter()
            reason_res = await deep_reason(
                norm.raw,
                session=session,
                session_store=self.session_store,
                cache=self.cache,
                discourse=discourse,
                sources=effective_sources,
            )
            await emit(
                TraceEvent(
                    stage="execute",
                    decision="deep_reasoning",
                    score=reason_res.confidence,
                    evidence={
                        "mode": reason_res.mode,
                        "frame": reason_res.frame,
                        "answer_status": reason_res.answer_status,
                        "concepts": reason_res.concepts,
                        "sub_goals": reason_res.sub_goals,
                        "evidence_sources": reason_res.evidence_sources,
                        "rules_fired": reason_res.rules_fired,
                        "derived_count": len(reason_res.derived_facts),
                        "grounded": reason_res.grounded,
                    },
                    elapsed_ms=(time.perf_counter() - t_r) * 1000.0,
                )
            )
            final_answer = reason_res.answer
            citations = list(reason_res.citations) or citations
            total_ms = (time.perf_counter() - total_start) * 1000.0
            if routing.question_class in {"unknown", "ambiguous"} and not reason_res.grounded:
                effective_route = routing.question_class
            elif routing.question_class == "comparison":
                effective_route = "comparison"
            else:
                effective_route = "reasoning"
            sugs = build_suggestions(
                question=norm.raw,
                answer=final_answer,
                route_class=effective_route,
                citations=citations,
                available_headings=discourse.active_topic.available_headings if discourse.active_topic else None,
                covered_sections=discourse.active_topic.covered_sections if discourse.active_topic else None,
                topic=discourse.active_topic.topic if discourse.active_topic else "",
            )
            if not norm.is_empty:
                session.last_intent = f"reasoning:{reason_res.mode}"
                session.discourse = self.session_store.get_discourse(request.session_id).to_dict()
                self.session_store.append_turn(
                    session, "user", request.text.strip() or norm.raw.strip(), f"reasoning:{reason_res.mode}", lang.language
                )
                self.session_store.append_turn(
                    session, "assistant", final_answer, effective_route, "en"
                )
            if consume_turn_scope:
                self.session_store.decay_turn_memories(request.session_id)
            latest_disc = self.session_store.get_discourse(request.session_id)
            turn_id = session.turns[-1].turn_id if session.turns else ""
            updated_disc = update_discourse_after_turn(
                latest_disc,
                ir=ir,
                session=session,
                final_answer=final_answer,
                citations=citations,
                suggestions=sugs,
                route_class=effective_route,
                primary_kind=f"reasoning_{reason_res.mode}",
                turn_id=turn_id,
            )
            self.session_store.save_discourse(request.session_id, updated_disc)
            return AnswerResponse(
                answer=final_answer,
                trace=trace,
                citations=citations,
                confidence=reason_res.confidence,
                language=lang,
                session_id=request.session_id,
                elapsed_ms=total_ms,
                route_class=effective_route,
                thinking=build_thinking(trace),
                model=model_profile.id,
                suggestions=sugs,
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
            # Preserve any discourse updates written during execute_plan (e.g. recent_creative_keys).
            session.discourse = self.session_store.get_discourse(request.session_id).to_dict()
            self.session_store.append_turn(
                session, "user", request.text.strip() or norm.raw.strip(), frame.intent, lang.language
            )
            self.session_store.append_turn(
                session, "assistant", final_answer, effective_route, "en"
            )

        if consume_turn_scope:
            self.session_store.decay_turn_memories(request.session_id)

        latest_disc = self.session_store.get_discourse(request.session_id)
        if latest_disc.active_style and effective_route not in {"social", "memory", "files", "computation", "ambiguous"}:
            from assistant.pipeline.repair import apply_sticky_style

            final_answer = apply_sticky_style(final_answer, latest_disc.active_style)
        # Guard against stale suggestion chips (Gemini review: never bleed previous turn's
        # `active_topic` headings onto a brand-new entity like "Mahatma Gandhi"!).
        _prev_topic = latest_disc.active_topic.topic.strip() if latest_disc.active_topic else ""
        _cite_blob = " ".join(c.title for c in citations).casefold()
        _topic_matches_turn = bool(
            _prev_topic
            and (
                (_prev_topic.casefold() in _cite_blob)
                or (_prev_topic.casefold() in norm.raw.casefold())
                or (ir.resolved_topic and ir.resolved_topic.casefold() == _prev_topic.casefold())
            )
        )
        sugs = build_suggestions(
            question=norm.raw,
            answer=final_answer,
            route_class=effective_route,
            citations=citations,
            available_headings=(
                latest_disc.active_topic.available_headings
                if (_topic_matches_turn and latest_disc.active_topic)
                else None
            ),
            covered_sections=(
                latest_disc.active_topic.covered_sections
                if (_topic_matches_turn and latest_disc.active_topic)
                else None
            ),
            topic=_prev_topic if _topic_matches_turn else "",
        )
        # Re-read discourse so creative keys persisted during execute_plan are never clobbered.
        turn_id = session.turns[-1].turn_id if session.turns else ""
        latest_disc.last_answer_status = verification.answer_status

        # Phase C: Live 2-slice DBN, factored POMDP belief update, ToolBudgetMDP telemetry,
        # and narrow 1D scalar Kalman smoothing for explicit user word-count targets.
        from assistant.pipeline.dialogue_bayes import (
            Dialogue2TBN,
            DialoguePOMDP,
            ScalarKalmanFilter,
            ToolBudgetMDP,
        )

        bs = dict(latest_disc.bayes_state or {})
        dbn_prev = bs.get("dbn") or {}
        dbn = Dialogue2TBN(
            topic_continuity=float(dbn_prev.get("topic_continuity", 0.5)),
            draft_active=float(dbn_prev.get("draft_active", 0.0)),
            user_frustration=float(dbn_prev.get("user_frustration", 0.05)),
            pending_mode=float(dbn_prev.get("pending_mode", 0.0)),
        )
        dbn_out = dbn.step(
            has_topic_overlap=bool(latest_disc.active_topic and latest_disc.active_topic.topic and latest_disc.active_topic.topic.casefold() in norm.raw.casefold()),
            is_draft_turn=(effective_route == "composition"),
            is_draft_revision=str(primary_kind or "").startswith("draft_"),
            negative_signal=(latest_disc.last_user_feedback == "negative"),
            positive_signal=(latest_disc.last_user_feedback == "positive"),
            waiting_signal=(latest_disc.pending is not None),
            pending_fulfilled=(ir.pending_action == "bind"),
        )
        pomdp_prev = bs.get("pomdp")
        pomdp = DialoguePOMDP(belief=dict(pomdp_prev)) if isinstance(pomdp_prev, dict) and pomdp_prev else DialoguePOMDP()
        lik = {
            "answer_direct": 0.85 if verification.passed and effective_route not in {"composition", "ambiguous", "files"} else 0.15,
            "revise_draft": 0.85 if (effective_route == "composition" or dbn_out["draft_active"] > 0.65) else 0.10,
            "clarify_meaning": 0.85 if effective_route == "ambiguous" else 0.08,
            "wait_for_source": 0.90 if latest_disc.pending is not None else 0.05,
            "use_file": 0.90 if effective_route == "files" else 0.08,
            "abstain": 0.85 if verification.confidence < 0.4 else 0.08,
        }
        pomdp_belief = pomdp.update(lik)
        pomdp_act, pomdp_ev, _ = pomdp.choose_action()

        kf_prev = bs.get("kalman_length") or {}
        kf = ScalarKalmanFilter(
            estimate=float(kf_prev.get("estimate", 180.0)),
            variance=float(kf_prev.get("variance", 2500.0)),
        )
        if ls_req.mode != "auto" and ls_req.whole_max_words > 0:
            est_len, sd_len = kf.update(float(ls_req.whole_max_words))
        else:
            est_len, sd_len = round(kf.estimate, 2), round(kf.variance ** 0.5, 2)

        mdp_tool = ToolBudgetMDP.select_tool(
            remaining_hops=max(0, 3 - len(ir.control.history)),
            remaining_ms=max(0.0, float(self.config.request_deadline_ms) - total_ms),
            has_files=bool(request.attachments or persisted_names),
            offline_only=model_profile.offline_only,
            aspect_query=(aspect.primary != "overview"),
            local_hit_confidence=verification.confidence if citations else 0.0,
        )
        latest_disc.bayes_state = {
            "dbn": dbn_out,
            "pomdp": {k: round(v, 4) for k, v in pomdp_belief.items()},
            "pomdp_action": pomdp_act,
            "pomdp_ev": pomdp_ev,
            "mdp_next_tool": mdp_tool,
            "kalman_length": {"estimate": est_len, "variance": round(kf.variance, 2), "sd": sd_len},
        }
        # Attach Bayes telemetry to the existing `format` stage event to preserve the 9-stage trace invariant.
        bayes_ev = {
            "dbn": dbn_out,
            "pomdp_action": pomdp_act,
            "pomdp_ev": pomdp_ev,
            "mdp_next_tool": mdp_tool,
            "preferred_length_est": est_len,
            "preferred_length_sd": sd_len,
        }
        for ev in reversed(trace):
            if ev.stage == "format":
                ev.evidence["dialogue_bayes"] = bayes_ev
                break

        updated_disc = update_discourse_after_turn(
            latest_disc,
            ir=ir,
            session=session,
            final_answer=final_answer,
            citations=citations,
            suggestions=sugs,
            route_class=effective_route,
            primary_kind=str(primary_kind or ""),
            turn_id=turn_id,
        )
        self.session_store.save_discourse(request.session_id, updated_disc)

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
            suggestions=sugs,
        )
