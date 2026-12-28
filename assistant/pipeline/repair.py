"""Context awareness, user-correction & repair subsystem.

Handles real conversational correction turns transparently without neural networks:
- `meaning_shift`: "No, I meant JavaScript, not Java" -> rewrites & re-runs previous query
- `fact_correction`: "You're wrong, the capital of Australia is Canberra" -> stores in SQLite memory
- `wrong_feedback`: "That's wrong" / "Incorrect" -> logs negative feedback & context-aware recovery
- `action_override`: "Instead, explain it simply" / "From now on be concise" -> transforms or sets sticky style
- `topic_switch_back`: "Go back to the previous topic" / "Back to Rain" -> restores topic_stack frame
- `context_status`: "What did I correct?" / "What are we talking about?" -> inspects live context state
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from assistant.pipeline.continuity import _SIMPLE_WORD_REPLACEMENTS, _last_artifact_text, _strip_md_noise
from assistant.storage.session import SessionStore
from assistant.types import DiscourseState, SessionState

_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
_FENCED_BLOCK_RE = re.compile(r"(```[\s\S]*?```|\$\$[\s\S]*?\$\$)")

# 1. Explicit context inspection / correction recall / topic switch-back
_CONTEXT_STATUS_RE = re.compile(
    r"^\s*(?:what\s+(?:did\s+i\s+correct|corrections?\s+(?:have\s+i\s+made|did\s+i\s+give|are\s+saved)|"
    r"are\s+we\s+talking\s+about|is\s+(?:our|the)\s+(?:current\s+)?topic|"
    r"context\s+do\s+you\s+have|style\s+(?:are\s+you\s+using|is\s+active))|"
    r"show\s+(?:me\s+)?(?:my\s+)?(?:corrections|current\s+context))\s*[?.!]*\s*$",
    re.IGNORECASE,
)
_BACK_TOPIC_RE = re.compile(
    r"^\s*(?:go\s+back|switch\s+back|return|back)\s+to\s+(?:the\s+)?(?:(previous|last|earlier)\s+topic|([^?.!\n]{2,45}))\s*[?.!]*\s*$",
    re.IGNORECASE,
)

# 2. Sticky or one-turn action / format override ("instead, ...")
_CLEAR_STYLE_RE = re.compile(
    r"^\s*(?:reset|clear|remove|drop)\s+(?:the\s+)?(?:style|format|response)\s*(?:preference|mode)?\s*[.!]*\s*$",
    re.IGNORECASE,
)
_STYLE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("concise", re.compile(r"\b(?:shorter|concise|brief|tldr|compact|fewer\s+words|summary\s+only)\b", re.IGNORECASE)),
    ("detailed", re.compile(r"\b(?:more\s+detail(?:ed)?|detailed|thorough|in[\s\-]depth|longer|comprehensive)\b", re.IGNORECASE)),
    ("simple", re.compile(r"\b(?:simpler|simple|plain\s+(?:english|words)|eli5|easy\s+(?:words|terms)|like\s+i(?:'m|\s+am)\s+5)\b", re.IGNORECASE)),
    ("steps", re.compile(r"\b(?:step[\s\-]*by[\s\-]*step|show\s+(?:the\s+)?steps|walk\s+me\s+through)\b", re.IGNORECASE)),
    ("bullets", re.compile(r"\b(?:bullet\s*points?|bullets|as\s+a\s+list)\b", re.IGNORECASE)),
    ("paragraphs", re.compile(r"\b(?:paragraphs?|prose|conversational|no\s+bullets|not\s+bullets)\b", re.IGNORECASE)),
)
_STICKY_HINT_RE = re.compile(
    r"\b(?:from\s+now\s+on|always|next\s+time|keep\s+(?:your\s+)?(?:answers?|replies?)|prefer\s+to\s+be|default\s+to)\b",
    re.IGNORECASE,
)
_INSTEAD_PREFIX_RE = re.compile(
    r"^\s*(?:instead(?:\s+of\s+that)?|actually|no\s*,?\s*instead|don'?t\s+(?:do|use|search)\s+[^,;.!?]{2,35}[,;]?)\s*[,:\s]+(.+)$",
    re.IGNORECASE,
)
_INSTEAD_SEARCH_GUARD_RE = re.compile(
    r"\bdon'?t\s+(?:search|use)\s+(?:wikipedia|the\s+web|online)(?:\s*[,;]\s*(?:use\s+(.+))?)?",
    re.IGNORECASE,
)

# 3. Fact correction ("You're wrong, X is Y" / "Actually X happened in 1969, not 1968")
_WRONG_PREFIX_RE = re.compile(
    r"^\s*(?:you(?:'re|\s+are)\s+(?:wrong|incorrect|mistaken)|that(?:'s|\s+is)\s+(?:wrong|incorrect|false|inaccurate|not\s+right)|"
    r"wrong(?:\s+answer)?|incorrect|no\s*[,!—\-]+)\s*[,!—\-:\s]*(.+)?$",
    re.IGNORECASE,
)
_CORR_KV_RE = re.compile(
    r"^(?:actually\s+)?(?:the\s+)?([A-Za-z][A-Za-z0-9\s'\-]{2,48}?)\s+"
    r"(?:is|was|are|were|happened\s+in|equals?|=)\s+([^,;.!?\n]{1,70}?)"
    r"(?:[,\s]+not\s+([^.!?\n]{1,40}))?\s*[.!]*\s*$",
    re.IGNORECASE,
)
_CORR_IT_IS_RE = re.compile(
    r"^(?:actually\s+)?it\s+(?:should\s+be|is|was)\s+([^,;.!?\n]{1,70}?)(?:[,\s]+not\s+([^.!?\n]{1,40}))?\s*[.!]*\s*$",
    re.IGNORECASE,
)

# 4. Meaning shift ("No, I meant JavaScript, not Java" / "I was asking about TCP")
_MEANING_SHIFT_RE = re.compile(
    r"^\s*(?:(?:no|actually|sorry)\s*[,:\s]+)?(?:i\s+meant|i\s+was\s+asking\s+about|i(?:'m|\s+am)\s+talking\s+about|no\s*,\s*i\s+said)\s+(.+?)(?:[,\s]+not\s+([^.!?\n]{1,45}))?\s*[.!]*\s*$",
    re.IGNORECASE,
)
_NOT_X_MEANT_Y_RE = re.compile(
    r"^\s*not\s+([^,;.!?\n]{1,40}?)\s*[,;]\s*(?:i\s+meant\s+|use\s+)?([^.!?\n]{1,45})\s*[.!]*\s*$",
    re.IGNORECASE,
)
_GENERIC_MEANT_RE = re.compile(
    r"^(?:the\s+other\s+one|something\s+else|another\s+one|that\s+one|this\s+one|it|the\s+first\s+one|the\s+second\s+one)$",
    re.IGNORECASE,
)

_BARE_WRONG_RE = re.compile(
    r"^\s*(?:you(?:'re|\s+are)\s+(?:wrong|incorrect|mistaken)|"
    r"that(?:'s|\s+is)\s+(?:wrong|incorrect|not\s+what\s+i\s+asked|not\s+right|false|inaccurate|bad)|"
    r"wrong(?:\s+answer)?|incorrect|not\s+what\s+i\s+(?:asked|meant|wanted)|"
    r"that\s+didn'?t\s+answer\s+(?:my\s+question|it)|try\s+again)\s*[.!?]*\s*$",
    re.IGNORECASE,
)


@dataclass
class RepairSignal:
    kind: str  # meaning_shift | fact_correction | wrong_feedback | action_override | topic_switch_back | context_status | clear_style
    replacement: str = ""
    old_term: str = ""
    corr_key: str = ""
    corr_value: str = ""
    style: str = ""
    sticky: bool = False
    follow_up_action: str = ""
    topic_target: str = ""
    no_web: bool = False


def _detect_style_name(text: str) -> str:
    for name, pat in _STYLE_PATTERNS:
        if pat.search(text):
            return name
    return ""


def _is_memory_attr_correction(text: str) -> bool:
    """Leave 'actually my city is Surat' to source_detect.py's memory_ops supersede."""
    return bool(
        re.match(
            r"^\s*(?:actually|sorry|correction|update|change|instead)\s*[,:\s]+my\s+",
            text,
            re.IGNORECASE,
        )
    )


def detect_repair(text: str, discourse: DiscourseState) -> RepairSignal | None:
    """Classify user correction, intent-shift, format override, or context-recall turns."""
    raw = (text or "").strip()
    if not raw or _is_memory_attr_correction(raw):
        return None

    # 1. Context status & correction recall
    if _CONTEXT_STATUS_RE.match(raw):
        return RepairSignal(kind="context_status")

    # 2. Topic switch-back
    m_back = _BACK_TOPIC_RE.match(raw)
    if m_back:
        want_prev = bool(m_back.group(1))
        target = "" if want_prev else (m_back.group(2) or "").strip()
        return RepairSignal(kind="topic_switch_back", topic_target=target)

    # 3. Clear sticky style preference
    if _CLEAR_STYLE_RE.match(raw):
        return RepairSignal(kind="clear_style")

    # 4. Sticky preference ("from now on be concise", "always show steps")
    if _STICKY_HINT_RE.search(raw):
        st = _detect_style_name(raw)
        if st:
            return RepairSignal(kind="action_override", style=st, sticky=True, follow_up_action=raw)

    # 5. "Instead, ..." / "Don't search Wikipedia, use ..."
    m_noweb = _INSTEAD_SEARCH_GUARD_RE.search(raw)
    if m_noweb:
        return RepairSignal(
            kind="action_override",
            no_web=True,
            follow_up_action=(m_noweb.group(1) or "").strip(),
        )
    m_inst = _INSTEAD_PREFIX_RE.match(raw)
    if m_inst and raw.casefold().startswith(("instead", "no, instead", "no instead", "don't", "dont")):
        tail = m_inst.group(1).strip()
        st = _detect_style_name(tail)
        return RepairSignal(
            kind="action_override",
            style=st,
            sticky=bool(_STICKY_HINT_RE.search(tail)),
            follow_up_action=tail,
        )

    # 6. "Not X, I meant Y" / "No, I meant Y (not X)" / "I was asking about Y"
    m_nx = _NOT_X_MEANT_Y_RE.match(raw)
    if m_nx:
        return RepairSignal(
            kind="meaning_shift",
            old_term=m_nx.group(1).strip(" '\"."),
            replacement=m_nx.group(2).strip(" '\"."),
        )
    m_ms = _MEANING_SHIFT_RE.match(raw)
    if m_ms:
        repl = re.sub(r"^(?:the\s+)?", "", m_ms.group(1).strip(" '\".")) if not m_ms.group(1).casefold().startswith("the other") else m_ms.group(1).strip()
        old_t = (m_ms.group(2) or "").strip(" '\".")
        return RepairSignal(
            kind="meaning_shift",
            old_term=old_t,
            replacement=repl,
        )

    # 7. Bare negative / wrong feedback
    if _BARE_WRONG_RE.match(raw):
        return RepairSignal(kind="wrong_feedback")

    # 8. "You're wrong, X is Y" / "Wrong, it should be 42"
    m_wp = _WRONG_PREFIX_RE.match(raw)
    if m_wp and m_wp.group(1):
        body = m_wp.group(1).strip()
        m_it = _CORR_IT_IS_RE.match(body)
        if m_it and discourse.active_topic and discourse.active_topic.topic:
            return RepairSignal(
                kind="fact_correction",
                corr_key=discourse.active_topic.topic.strip(),
                corr_value=m_it.group(1).strip(),
                old_term=(m_it.group(2) or "").strip(),
            )
        m_kv = _CORR_KV_RE.match(body)
        if m_kv:
            k_cand = m_kv.group(1).strip()
            v_cand = m_kv.group(2).strip()
            if k_cand.casefold() not in {"i", "we", "you", "it", "this", "that"} and len(k_cand.split()) <= 8:
                return RepairSignal(
                    kind="fact_correction",
                    corr_key=k_cand,
                    corr_value=v_cand,
                    old_term=(m_kv.group(3) or "").strip(),
                )
        # "You're wrong, check Python instead" -> treat as wrong_feedback with guidance hint
        return RepairSignal(kind="wrong_feedback", follow_up_action=body)

    # 9. Standalone "be simpler" / "answer in paragraphs" / "make it shorter"
    if len(raw.split()) <= 7 and re.search(
        r"^(?:be|make\s+it|keep\s+it|answer\s+in|use|switch\s+to|try|give\s+(?:me\s+)?)\b",
        raw,
        re.IGNORECASE,
    ):
        st = _detect_style_name(raw)
        if st and (discourse.active_topic or discourse.last_user_query):
            return RepairSignal(kind="action_override", style=st, follow_up_action=raw)

    return None


def build_replay_query(signal: RepairSignal, discourse: DiscourseState) -> str | None:
    """Substitute the corrected topic/entity into the previous substantive query."""
    repl = signal.replacement.strip()
    if not repl or _GENERIC_MEANT_RE.match(repl):
        return None
    prev_q = (discourse.last_user_query or "").strip()
    if not prev_q:
        return None

    old_candidates: list[str] = []
    if signal.old_term:
        old_candidates.append(signal.old_term)
    if discourse.active_topic and discourse.active_topic.topic:
        old_candidates.append(discourse.active_topic.topic.split(" — ", 1)[0].strip())

    for old in old_candidates:
        if len(old) >= 2:
            pat = re.compile(rf"\b{re.escape(old)}\b", re.IGNORECASE)
            if pat.search(prev_q):
                return pat.sub(repl, prev_q, count=1)

    # If the previous query was a short bare lookup or unmatchable phrasing, ask directly about `repl`.
    if len(prev_q.split()) <= 6:
        return repl
    return None


def apply_sticky_style(answer: str, style: str) -> str:
    """Apply session-sticky output style safely while preserving code/LaTeX/Mermaid blocks."""
    if not style or not answer.strip():
        return answer
    parts = _FENCED_BLOCK_RE.split(answer)
    out: list[str] = []
    for i, chunk in enumerate(parts):
        if i % 2 == 1:  # fenced code / LaTeX block — leave untouched
            out.append(chunk)
            continue
        txt = chunk
        if style == "simple":
            for pat, rep in _SIMPLE_WORD_REPLACEMENTS:
                txt = pat.sub(rep, txt)
        elif style == "concise":
            plain = [ln.strip() for ln in txt.splitlines() if ln.strip() and not ln.strip().startswith("*(")]
            if len(plain) > 2:
                joined = " ".join(plain)
                sents = [s.strip() for s in _SENT_SPLIT_RE.split(joined) if s.strip()]
                txt = " ".join(sents[:2]) if len(sents) > 2 else joined
        elif style == "bullets":
            plain_str = _strip_md_noise(txt)
            sents = [s.strip() for s in _SENT_SPLIT_RE.split(plain_str) if len(s.strip()) >= 12]
            if len(sents) >= 2 and "\n- " not in txt:
                txt = "\n".join(f"- {s}" for s in sents[:8])
        elif style == "paragraphs":
            lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
            bullet_lines = [re.sub(r"^[-*•]\s+", "", ln) for ln in lines if re.match(r"^[-*•]\s+", ln)]
            if len(bullet_lines) >= 2 and len(bullet_lines) >= len(lines) - 2:
                headings = [ln for ln in lines if ln.startswith("#")]
                paras = [" ".join(bullet_lines[j : j + 2]) for j in range(0, len(bullet_lines), 2)]
                txt = ("\n\n".join(headings[:1]) + "\n\n" if headings else "") + "\n\n".join(paras)
        out.append(txt)
    return "".join(out).strip()


def transform_last_answer(
    signal: RepairSignal,
    discourse: DiscourseState,
    session: SessionState,
) -> tuple[str, str, float]:
    """Immediately transform the previous assistant answer for `instead, ...` requests."""
    art_text, _ = _last_artifact_text(discourse, session)
    if not art_text:
        return (
            "I don't have a previous answer yet to adjust — send your question and I'll follow that preference.",
            "memory",
            0.78,
        )
    if signal.style in {"concise", "simple", "bullets", "paragraphs"}:
        transformed = apply_sticky_style(art_text, signal.style)
        note = " *(saved for future replies too)*" if signal.sticky else ""
        return (f"{transformed}\n\n*(adjusted style: `{signal.style}`{note})*", "memory", 0.90)
    if signal.style == "steps":
        plain = _strip_md_noise(art_text)
        sents = [s.strip() for s in _SENT_SPLIT_RE.split(plain) if len(s.strip()) >= 10]
        if sents:
            numbered = "\n".join(f"{idx}. {s}" for idx, s in enumerate(sents[:8], start=1))
            note = " *(saved for future replies too)*" if signal.sticky else ""
            return (f"### Step-by-Step Breakdown\n\n{numbered}{note}", "memory", 0.88)
    return (
        f"Got it — next time I'll follow **`{signal.follow_up_action or signal.style}`**. Tell me the exact question or paste your notes if you'd like me to re-run it now.",
        "memory",
        0.84,
    )


def format_context_status(discourse: DiscourseState, session_store: SessionStore, session_id: str) -> str:
    lines = ["### Current Conversation Context"]
    if discourse.active_topic and discourse.active_topic.topic:
        lines.append(f"- **Active topic:** **{discourse.active_topic.topic}** (`{discourse.active_topic.last_answer_type}`)")
    else:
        lines.append("- **Active topic:** *none yet*")
    if discourse.topic_stack:
        stack_names = ", ".join(f"`{t.topic}`" for t in reversed(discourse.topic_stack[-4:]) if t.topic)
        if stack_names:
            lines.append(f"- **Previous topics:** {stack_names} *(say \"back to <topic>\")*")
    if discourse.active_style:
        lines.append(f"- **Sticky style:** `{discourse.active_style}` *(say \"reset style\" to clear)*")
    if discourse.pending is not None:
        lines.append(f"- **Waiting for:** `{discourse.pending.missing_slot}` ({discourse.pending.instruction_summary or 'pending task'})")
    if discourse.last_user_query:
        lines.append(f"- **Last question:** `{discourse.last_user_query[:100]}`")

    mems = session_store.list_memories(session_id, category="correction")
    if mems:
        lines.append("\n**Saved session corrections:**")
        for m in mems[-6:]:
            lines.append(f"- **`{m.key}`** → **{m.value}**")
    elif discourse.corrections:
        lines.append("\n**Recent feedback/corrections:**")
        for c in discourse.corrections[-4:]:
            lines.append(f"- `{c.get('kind', 'feedback')}`: {c.get('user_said', '')[:90]}")
    else:
        lines.append("- **Corrections saved:** *none yet*")
    return "\n".join(lines)


def find_matching_correction(
    query: str,
    session_store: SessionStore,
    session_id: str,
) -> tuple[str, str] | None:
    """Recall a user-supplied session correction when the user re-asks that topic/fact."""
    low_q = query.strip().casefold()
    if not low_q or len(low_q) < 4:
        return None
    if not re.match(r"^(?:what|who|when|where|which|tell\s+me|capital\s+of)\b", low_q):
        return None
    try:
        mems = session_store.list_memories(session_id, category="correction")
    except Exception:
        return None
    for m in reversed(mems):
        k = m.key.strip().casefold()
        if len(k) >= 4 and k in low_q:
            return (m.key, m.value)
    return None


def record_correction(
    discourse: DiscourseState,
    *,
    kind: str,
    user_said: str,
    replaced_topic: str = "",
    corrected_value: str = "",
) -> None:
    prev_art = ""
    if discourse.active_topic and isinstance(discourse.active_topic.last_artifact, dict):
        prev_art = str(discourse.active_topic.last_artifact.get("text_preview") or "")[:140]
    discourse.corrections = (
        discourse.corrections
        + [
            {
                "kind": kind,
                "user_said": user_said[:160],
                "replaced_topic": replaced_topic[:80],
                "corrected_value": corrected_value[:120],
                "bad_reply_preview": prev_art,
            }
        ]
    )[-12:]
    discourse.last_user_feedback = "negative"


def build_wrong_feedback_reply(discourse: DiscourseState, hint: str = "") -> str:
    topic = discourse.active_topic.topic if (discourse.active_topic and discourse.active_topic.topic) else ""
    route = discourse.last_route or "previous turn"
    status = discourse.last_answer_status
    head = (
        f"Sorry — my previous reply about **{topic}**"
        if topic
        else "Sorry — my previous reply"
    )
    meta = f" (`{route}`" + (f", status `{status}`" if status else "") + ")"
    lines = [f"{head}{meta} missed the mark. I logged that feedback for this session."]
    if hint:
        lines.append(f"If you want me to act on **`{hint}`**, try saying it as a direct question or use one of these:")
    else:
        lines.append("Tell me how you'd like to fix it — I'll act on it right away:")
    lines.extend(
        [
            "- **Clarify meaning:** `No, I meant <correct topic>` (I'll re-run your last question)",
            "- **Correct a fact:** `You're wrong, <subject> is <right value>` (I'll remember it in this session)",
            "- **Change approach:** `Instead, explain it simply` / `Instead, show the steps` / `From now on be concise`",
            "- **Switch source:** `Don't search Wikipedia, use my notes` or paste/upload `@filename`",
        ]
    )
    return "\n".join(lines)


def build_switch_back_reply(target: str, discourse: DiscourseState) -> tuple[str, bool]:
    """Pop/restore a previous TopicFrame from discourse.topic_stack."""
    stack = list(discourse.topic_stack)
    if not stack:
        return ("There's no earlier topic in this session's stack yet.", False)
    chosen_idx = len(stack) - 1
    if target:
        t_low = target.casefold()
        found = next((i for i in range(len(stack) - 1, -1, -1) if t_low in stack[i].topic.casefold()), None)
        if found is None:
            names = ", ".join(f"`{t.topic}`" for t in stack[-4:] if t.topic)
            return (f"I didn't find **`{target}`** in recent topics ({names}).", False)
        chosen_idx = found

    chosen = stack.pop(chosen_idx)
    if discourse.active_topic and discourse.active_topic.topic and discourse.active_topic.topic != chosen.topic:
        stack.append(discourse.active_topic)
    discourse.topic_stack = stack[-5:]
    discourse.active_topic = chosen
    return (
        f"Switched back to **{chosen.topic}**. You can ask follow-ups like *its pros*, *tell me more*, *sources*, or *explain it simply*.",
        True,
    )


def format_repair_meta(signal: RepairSignal, *, replay_query: str = "") -> dict[str, Any]:
    return {
        "kind": signal.kind,
        "replacement": signal.replacement,
        "old_term": signal.old_term,
        "corr_key": signal.corr_key,
        "style": signal.style,
        "sticky": signal.sticky,
        "replay_query": replay_query,
    }
