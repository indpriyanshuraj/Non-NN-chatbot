"""Continuity helpers (P0): wait-mode replies, chip follow-up handlers, memory ops & discourse updates."""

from __future__ import annotations

import re
from typing import Any

from assistant.nlp.textrank import summarize_text
from assistant.pipeline.source_detect import SourceDetectionResult
from assistant.storage.session import SessionStore
from assistant.types import (
    Attachment,
    Citation,
    DiscourseState,
    MemoryOp,
    SessionState,
    TopicFrame,
    TurnIR,
)

_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
_NUM_UNIT_RE = re.compile(
    r"(?:[$€£¥₹]\s*\d[\d,]*(?:\.\d+)?|\d[\d,]*(?:\.\d+)?\s*(?:%|°[CFK]|km/h|m/s|km|cm|mm|kg|mg|lb|miles?|years?|months?|days?|hours?|minutes?|seconds?|million|billion|trillion)?)",
    re.IGNORECASE,
)
_SIMPLE_WORD_REPLACEMENTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\butilizes\b", re.IGNORECASE), "uses"),
    (re.compile(r"\butilized\b", re.IGNORECASE), "used"),
    (re.compile(r"\butilize\b", re.IGNORECASE), "use"),
    (re.compile(r"\bapproximately\b", re.IGNORECASE), "about"),
    (re.compile(r"\bdemonstrates?\b", re.IGNORECASE), "shows"),
    (re.compile(r"\bsignificantly\b", re.IGNORECASE), "strongly"),
    (re.compile(r"\bnevertheless\b", re.IGNORECASE), "still"),
    (re.compile(r"\bconsequently\b", re.IGNORECASE), "so"),
    (re.compile(r"\bsubsequently\b", re.IGNORECASE), "later"),
    (re.compile(r"\bcommences?\b", re.IGNORECASE), "starts"),
    (re.compile(r"\bfacilitates?\b", re.IGNORECASE), "helps"),
    (re.compile(r"\bnumerous\b", re.IGNORECASE), "many"),
    (re.compile(r"\bfundamental\b", re.IGNORECASE), "basic"),
    (re.compile(r"\bprimary\b", re.IGNORECASE), "main"),
    (re.compile(r"\bprior to\b", re.IGNORECASE), "before"),
    (re.compile(r"\bin order to\b", re.IGNORECASE), "to"),
)


def _last_artifact_text(discourse: DiscourseState, session: SessionState) -> tuple[str, list[dict[str, Any]]]:
    if discourse.active_topic and discourse.active_topic.last_artifact:
        art = discourse.active_topic.last_artifact
        txt = str(art.get("text_preview") or "").strip()
        if txt:
            return txt, list(discourse.active_topic.last_citations or [])
    for t in reversed(session.turns):
        if t.role == "assistant" and t.text.strip():
            return t.text.strip(), []
    return "", []


def _strip_md_noise(text: str) -> str:
    clean = re.sub(r"\n\s*\*\((?:summary|limit|file FTS5)\s*[·:].*\)\*\s*$", "", text, flags=re.IGNORECASE)
    clean = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", clean)
    clean = re.sub(r"[*_`>#]+", "", clean)
    return re.sub(r"\s+", " ", clean).strip()


def handle_wait_or_cancel(
    sd: SourceDetectionResult,
    *,
    attachments: list[Attachment],
    session_store: SessionStore,
    session_id: str,
    discourse: DiscourseState,
) -> tuple[str, str, float]:
    """Handle wait-mode, ask-first-supply-later Turn 1, file-attached-only, and cancel."""
    if sd.pending_action == "clear":
        discourse.pending = None
        session_store.save_discourse(session_id, discourse)
        return (
            "Okay, I cancelled the pending request and I am no longer waiting for a file or pasted text.",
            "memory",
            0.96,
        )

    if sd.input_topology == "file_attached_only":
        saved_notes: list[str] = []
        for att in attachments:
            try:
                info = session_store.upsert_file(
                    session_id,
                    att.name,
                    att.text,
                    mime=att.mime or "text/plain",
                    size=att.size or len(att.text.encode("utf-8")),
                )
                saved_notes.append(f"`{info['name']}` ({info['clean_words']} words)")
            except ValueError:
                saved_notes.append(f"`{att.name}` ({len(att.text.split())} words)")
        discourse.pending = sd.new_pending
        session_store.save_discourse(session_id, discourse)
        file_list = ", ".join(saved_notes) if saved_notes else "your file"
        return (
            f"I received and saved {file_list}. What would you like me to do with it?\n\n"
            "- Summarize it\n- Find pros, cons, or key points\n- Answer a specific question about it",
            "files",
            0.95,
        )

    if sd.input_topology == "asked_first_text_later" and sd.new_pending is not None:
        discourse.pending = sd.new_pending
        session_store.save_discourse(session_id, discourse)
        slot_label = "file" if sd.new_pending.missing_slot == "file" else "text"
        task_label = sd.new_pending.instruction_summary or "process it"
        return (
            f"Got it — go ahead and send the **{slot_label}** in your next message. "
            f"I'll wait without searching the web and **{task_label}** as soon as you share it.",
            "memory",
            0.95,
        )

    # deferred_wait_signal ("wait, let me paste it", standalone ⏳)
    discourse.pending = sd.new_pending
    session_store.save_discourse(session_id, discourse)
    slot_hint = {
        "file": "the file",
        "text": "the text",
    }.get(sd.new_pending.missing_slot if sd.new_pending else "text_or_file", "your text or file")
    return (
        f"Sure, I'll wait for {slot_hint}. Paste or upload it when you're ready — "
        "say **cancel** anytime if you change your mind.",
        "memory",
        0.96,
    )


def handle_chip_followup(
    chip_action: str,
    discourse: DiscourseState,
    session: SessionState,
) -> tuple[str, list[Citation], str, float]:
    """Execute the 4 previously unwired suggestions.py follow-up chips."""
    art_text, cites_raw = _last_artifact_text(discourse, session)
    cites = [Citation(**c) for c in cites_raw if isinstance(c, dict) and c.get("source")]

    if chip_action == "chip_provenance":
        if not cites_raw:
            if art_text:
                return (
                    "My last reply came from local reasoning, tools, or your session state — no external article citations were attached.",
                    [],
                    "memory",
                    0.85,
                )
            return ("I don't have a previous answer with sources in this session yet.", [], "memory", 0.70)
        lines: list[str] = []
        for idx, c in enumerate(cites_raw[:6], start=1):
            title = str(c.get("title") or c.get("source") or "Source")
            src = str(c.get("source") or "unknown")
            url = str(c.get("url") or "").strip()
            snip = str(c.get("snippet") or "").strip().replace("\n", " ")[:140]
            stale_note = " *(served from stale cache)*" if c.get("stale") else ""
            if url:
                line = f"{idx}. [{title}]({url}) (`{src}`){stale_note}"
            else:
                line = f"{idx}. **{title}** (`{src}`){stale_note}"
            if snip:
                line += f"\n   > {snip}"
            lines.append(line)
        return "Here is where my last answer came from:\n\n" + "\n".join(lines), cites, "memory", 0.94

    if not art_text:
        return ("Ask a question first and I'll be happy to break it down for you.", [], "memory", 0.65)

    clean = _strip_md_noise(art_text)

    if chip_action == "chip_simplify":
        for pat, repl in _SIMPLE_WORD_REPLACEMENTS:
            clean = pat.sub(repl, clean)
        sents = summarize_text(clean, top_k=3) if len(clean.split()) > 35 else [s.strip() for s in _SENT_SPLIT_RE.split(clean) if s.strip()][:3]
        if not sents:
            sents = [clean]
        shortened: list[str] = []
        for s in sents[:3]:
            # Break long clauses on semicolons / em-dashes for easier reading.
            s = re.sub(r"\s*[;—]\s*", ". ", s).strip()
            shortened.append(s)
        return "In simpler words:\n\n" + " ".join(shortened), cites, "memory", 0.90

    if chip_action == "chip_explain_numbers":
        # Strip leading markdown bullet prefixes so we never print "- **2** — - The atomic mass...".
        clean_lines = [re.sub(r"^\s*(?:[-*+]|\d+[.)])\s+", "", ln).strip() for ln in clean.splitlines() if ln.strip()]
        sents = [s.strip() for s in _SENT_SPLIT_RE.split(" ".join(clean_lines)) if s.strip()]
        hits: list[str] = []
        for s in sents:
            s_clean = re.sub(r"^\s*[-*+]\s+", "", s).strip()
            matches = [m.group(0).strip() for m in _NUM_UNIT_RE.finditer(s_clean) if any(ch.isdigit() for ch in m.group(0))]
            if matches:
                uniq = list(dict.fromkeys(matches))[:4]
                hits.append(f"- **{', '.join(uniq)}** — {s_clean}")
            if len(hits) >= 6:
                break
        if not hits:
            return ("There weren't any specific numbers in my previous answer to break down.", [], "memory", 0.78)
        return "Here is what those numbers refer to:\n\n" + "\n".join(hits), cites, "memory", 0.90

    if chip_action == "chip_walk_steps":
        # Prefer existing bulleted/numbered lines if present; otherwise split into ordered sentences.
        raw_lines = [ln.strip(" -*\t") for ln in art_text.splitlines() if ln.strip() and not ln.strip().startswith("*(")]
        items = raw_lines if len(raw_lines) >= 2 else [s.strip() for s in _SENT_SPLIT_RE.split(clean) if s.strip()]
        items = [re.sub(r"^\d+[.)]\s*", "", it).strip() for it in items if it.strip()][:8]
        if not items:
            return ("I couldn't split my last answer into clear steps.", [], "memory", 0.70)
        numbered = "\n".join(f"{idx}. {step}" for idx, step in enumerate(items, start=1))
        return "Step by step:\n\n" + numbered, cites, "memory", 0.90

    return ("", [], "memory", 0.0)


def handle_memory_op(
    op: MemoryOp,
    session_store: SessionStore,
    session: SessionState,
) -> tuple[str, str, float]:
    """Execute P0 structured memory mutations/queries (supersede, forget, clear_except, list)."""
    if op.op == "supersede":
        rec, prev = session_store.upsert_memory(
            session.session_id,
            category=op.category,
            key=op.key,
            value=op.value,
            scope=op.scope,
            explicit=True,
            pinned=op.key.casefold() in {"name", "city"},
        )
        updated = session_store.load(session.session_id)
        session.profile = updated.profile
        session.vars = updated.vars
        if prev is not None:
            return (
                f"Updated **{rec.key}** from `{prev.value}` to **`{rec.value}`** (previous value archived).",
                "memory",
                0.96,
            )
        return (
            f"Saved **{rec.key}** = **`{rec.value}`** explicitly in your session memory.",
            "memory",
            0.95,
        )

    if op.op == "forget":
        removed = session_store.forget_memory(session.session_id, op.key)
        updated = session_store.load(session.session_id)
        session.profile = updated.profile
        session.vars = updated.vars
        if not removed:
            return (f"I didn't find any saved memory matching **{op.key}**.", "memory", 0.80)
        names = ", ".join(f"**{r.key}**" for r in removed)
        return (f"Forgot {names} from your session memory.", "memory", 0.95)

    if op.op == "clear_except":
        count = session_store.clear_memories(
            session.session_id,
            keep_keys=set(op.keep_keys),
        )
        updated = session_store.load(session.session_id)
        session.profile = updated.profile
        session.vars = updated.vars
        kept = ", ".join(f"**{k}**" for k in op.keep_keys) if op.keep_keys else "nothing"
        return (f"Cleared **{count}** saved memory item(s), keeping {kept}.", "memory", 0.95)

    if op.op == "list":
        items = session_store.list_memories(session.session_id, active_only=True)
        if not items:
            return ("I have no saved memories for this session yet.", "memory", 0.90)
        by_cat: dict[str, list[str]] = {}
        for r in items:
            by_cat.setdefault(r.category, []).append(f"**{r.key}**: `{r.value}` ({r.scope})")
        sections = [
            f"- **{cat}**: " + "; ".join(vals)
            for cat, vals in sorted(by_cat.items())
        ]
        return "Here is everything saved in this session's memory:\n\n" + "\n".join(sections), "memory", 0.95

    return ("", "memory", 0.0)


def handle_inline_aspect(
    payload: str,
    instruction: str,
    aspect_primary: str,
) -> tuple[str, float] | None:
    """Quick aspect extraction from inline pasted text (pros, cons, key points) without web lookup."""
    if aspect_primary not in {"pros", "cons", "pros_and_cons"}:
        return None
    sents = [s.strip() for s in _SENT_SPLIT_RE.split(re.sub(r"\s+", " ", payload).strip()) if s.strip()]
    pro_terms = ("benefit", "advantage", "help", "improve", "good", "essential", "useful", "support", "fast", "safe", "reduce", "save", "clean", "growth", "profit", "strong")
    con_terms = ("risk", "drawback", "problem", "harm", "flood", "damage", "cost", "slow", "limit", "danger", "issue", "loss", "threat", "fail", "negative", "worse", "difficult", "expensive")
    pros = [s for s in sents if any(t in s.casefold() for t in pro_terms)]
    cons = [s for s in sents if any(t in s.casefold() for t in con_terms)]
    parts: list[str] = []
    if aspect_primary in {"pros", "pros_and_cons"}:
        if pros:
            parts.append("**Pros / positives found in your text:**\n" + "\n".join(f"- {s}" for s in pros[:5]))
        else:
            parts.append("**Pros / positives:** No explicit positive/benefit sentences stood out in the pasted text.")
    if aspect_primary in {"cons", "pros_and_cons"}:
        if cons:
            parts.append("**Cons / risks found in your text:**\n" + "\n".join(f"- {s}" for s in cons[:5]))
        else:
            parts.append("**Cons / risks:** No explicit drawback/risk sentences stood out in the pasted text.")
    return "\n\n".join(parts), 0.88


def handle_inline_summary(payload: str, *, instruction: str = "", auto_bound: bool = False) -> tuple[str, float]:
    """Summarize supplied inline text aiming close to the user's requested word target."""
    from assistant.nlp.length_control import compute_length_spec, select_to_word_target

    cleaned = re.sub(r"\s+", " ", payload).strip()
    words = len(cleaned.split())
    ls = compute_length_spec(instruction or "", source_words=words)
    target = (
        int(sum(ls.approx_band_words) / 2)
        if ls.approx_band_words
        else (ls.whole_max_words if ls.mode != "auto" else min(words, max(60, round(words * 0.45))))
    )
    body, meta = select_to_word_target(
        cleaned,
        target,
        hard_cap=ls.whole_max_words if ls.mode != "auto" else None,
        mode=ls.mode,
    )
    if not body:
        body = cleaned
    short_note = f" · {meta['shortfall_note']}" if meta.get("shortfall_note") else ""
    note = " *(bound to pending request)*" if auto_bound else ""
    return (
        f"### Summary\n\n{body}\n\n*(summary · {meta['selected_words']}/{words}w · {ls.mode} target {meta['target_words']}w{short_note})*{note}",
        0.91,
    )


def handle_symbol_reaction(
    symbols: Any,
    discourse: DiscourseState,
) -> tuple[str, str, float] | None:
    """Handle standalone emoji/emoticon/punctuation turns and record feedback polarity."""
    reaction = getattr(symbols, "reaction", None)
    is_sym_only = bool(getattr(symbols, "is_symbol_only", False))
    if not is_sym_only or not reaction:
        return None

    if reaction in {"confirm", "thanks", "humor", "emphasis"}:
        discourse.last_user_feedback = "positive"
        if reaction == "confirm":
            return ("Glad that helped! Let me know what you'd like to do next.", "social", 0.94)
        if reaction == "thanks":
            return ("You're welcome! Happy to help anytime.", "social", 0.94)
        if reaction == "humor":
            return ("Glad you enjoyed that! Want another joke or something else?", "social", 0.92)
        return ("Thanks! Ready whenever you want to explore further.", "social", 0.92)

    if reaction == "reject":
        discourse.last_user_feedback = "negative"
        return (
            "Got it — looks like that missed the mark. Tell me what was wrong or what aspect you want (e.g. simpler explanation, steps, or a different source) and I'll try again.",
            "pragmatic",
            0.90,
        )
    if reaction == "anger":
        discourse.last_user_feedback = "negative"
        return (
            "That looks frustrating — sorry if something broke or missed what you needed. Tell me the concrete issue and I'll help solve it directly.",
            "pragmatic",
            0.90,
        )
    if reaction == "sadness":
        discourse.last_user_feedback = "negative"
        return (
            "I hear you — sorry things feel rough right now. Let me know if there's something practical I can help with.",
            "pragmatic",
            0.88,
        )
    if reaction in {"thinking", "question"}:
        if discourse.active_topic and discourse.active_topic.topic:
            return (
                f"Want me to clarify my last reply about **{discourse.active_topic.topic}**? You can ask me to *explain that more simply*, *walk through the steps*, or *show sources*.",
                "social",
                0.88,
            )
        return ("What would you like me to clarify or look up?", "ambiguous", 0.85)
    return None


def update_discourse_after_turn(
    discourse: DiscourseState,
    *,
    ir: TurnIR,
    session: SessionState,
    final_answer: str,
    citations: list[Citation],
    suggestions: list[str],
    route_class: str,
    primary_kind: str,
    turn_id: str = "",
) -> DiscourseState:
    """Persist topic frame, last artifact, citations, suggestions, and pending TTL decay."""
    # Decrement TTL on paused pending expectation; expire cleanly at 0.
    if ir.pending_action == "bind":
        discourse.pending = None
    elif ir.pending_action == "pause" and discourse.pending is not None:
        discourse.pending.ttl_turns -= 1
        if discourse.pending.ttl_turns <= 0:
            discourse.pending = None

    # Keep substantive last_artifact intact when a chip merely inspects/re-presents it.
    if (
        ir.input_topology == "reference_previous_source"
        and ir.aspect.primary in {"provenance", "simplify", "explain_numbers", "steps"}
        and discourse.active_topic is not None
        and discourse.active_topic.last_artifact is not None
    ):
        discourse.last_suggestions = list(suggestions[:6])
        return discourse

    # Update active TopicFrame only when turn carries meaningful substantive output.
    if route_class not in {"social", "ambiguous"} and final_answer.strip():
        if route_class not in {"memory", "composition"} and not primary_kind.startswith(("repair_", "context_status", "symbol_", "deixis_", "draft_")):
            discourse.last_user_query = ir.raw_text.strip()[:300]
            discourse.last_route = route_class
        topic_name = ""
        if primary_kind.startswith("aspect_rag_") and ir.resolved_topic:
            topic_name = ir.resolved_topic
        if not topic_name and session.last_entities:
            topic_name = str(session.last_entities[0].get("name") or "").strip()
        if not topic_name and citations:
            topic_name = str(citations[0].title or "").strip()
        if not topic_name and ir.resolved_topic:
            topic_name = ir.resolved_topic
        if not topic_name and ir.frame.target:
            topic_name = ir.frame.target[:60]

        cite_dicts = [c.to_dict() for c in citations[:6]]
        # Keep existing citations when a chip re-formats the previous answer without adding new sources.
        if not cite_dicts and ir.input_topology == "reference_previous_source" and discourse.active_topic:
            cite_dicts = list(discourse.active_topic.last_citations)

        prev_topic = discourse.active_topic
        frame_obj = TopicFrame(
            topic=topic_name or (prev_topic.topic if prev_topic else ""),
            entity_type=str(session.last_entities[0].get("type") or "unknown") if session.last_entities else (prev_topic.entity_type if prev_topic else "unknown"),
            source_title=str(citations[0].title) if citations else (prev_topic.source_title if prev_topic and ir.aspect.is_elliptical else ""),
            source_url=str(citations[0].url) if citations else (prev_topic.source_url if prev_topic and ir.aspect.is_elliptical else ""),
            available_headings=list(prev_topic.available_headings) if prev_topic and prev_topic.topic == topic_name else [],
            covered_sections=list(prev_topic.covered_sections) if prev_topic and prev_topic.topic == topic_name else [],
            unread_sentence_hashes=list(prev_topic.unread_sentence_hashes) if prev_topic and prev_topic.topic == topic_name else [],
            last_answer_type=ir.aspect.primary or route_class,
            last_citations=cite_dicts,
            last_artifact={
                "kind": primary_kind or route_class,
                "title": topic_name,
                "text_preview": final_answer[:4000],
                "turn_id": turn_id,
            },
        )
        if prev_topic and prev_topic.topic and prev_topic.topic != frame_obj.topic:
            discourse.topic_stack = [t for t in discourse.topic_stack if t.topic != prev_topic.topic][-4:] + [prev_topic]
        discourse.active_topic = frame_obj

    discourse.last_suggestions = list(suggestions[:6])
    return discourse
