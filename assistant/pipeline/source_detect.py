"""Source topology detection, wait-mode / pending-input state machine, aspect specs & chip intents.

Strictly deterministic and network-free. Runs early in the pipeline so the
assistant knows whether a turn brings a file, inline pasted text, a deferred
"wait — I will send it later" cue, a payload fulfilling a prior waiting turn,
a follow-up chip click, or a memory mutation before hitting any external API.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field

from assistant.types import (
    AspectSpec,
    Attachment,
    DiscourseState,
    MemoryOp,
    PendingExpectation,
    SessionState,
    SourceBinding,
)

from assistant.pipeline.files import extract_file_mentions

# Explicit wait / deferred-input cues ("wait, I'll paste it next message", "hold on uploading").
_DEFERRED_WAIT_RE = re.compile(
    r"(?:\b(?:wait(?:\s+a\s+(?:sec|second|min|minute|moment|bit))?|hold\s+on|hang\s+on|one\s+sec(?:ond)?|just\s+a\s+moment)\b.*"
    r"\b(?:i(?:'ll|\s+will|\s+am\s+going\s+to)?|let\s+me|gonna)\s+(?:send|paste|share|upload|attach|give|type|drop|post)\b)"
    r"|(?:\b(?:i(?:'ll|\s+will|\s+am\s+going\s+to)|let\s+me)\s+(?:send|paste|share|upload|attach|give|provide)\s+"
    r"(?:it|that|this|the\s+(?:text|file|doc|document|passage|code|notes?|article|paragraph|content|data|message))?\s*"
    r"(?:later|next|shortly|in\s+a\s+(?:sec|second|moment|minute|bit|while)|right\s+after|soon|in\s+the\s+next\s+(?:message|turn))\b)"
    r"|(?:\bsending\s+(?:it\s+|the\s+(?:file|text|doc|document)\s+)?(?:in\s+the\s+)?next\s+(?:message|turn)\b)"
    r"|(?:\b(?:uploading|attaching|pasting)\s+(?:(?:it|that|this|the\s+(?:file|text|doc|document|notes?|passage|content|data))\s+)?(?:now|next|shortly|in\s+a\s+(?:sec|second|moment|bit))\b)"
    r"|(?:\bdon'?t\s+(?:answer|search|reply)\s+yet\b)"
    r"|(?:\bwait\s+for\s+(?:my|the)\s+(?:text|file|document|message|upload|paste|code|notes?|input)\b)",
    re.IGNORECASE,
)

# Ask-first, supply-later ("summarize the text I'm about to send", "explain the file I'll upload").
_ASK_FIRST_SUPPLY_LATER_RE = re.compile(
    r"\b(?:summarize|summarise|explain|analyze|analyse|review|check|proofread|fix|edit|rewrite|"
    r"compare|translate|read|extract|find\s+(?:the\s+)?(?:pros|cons|key\s+points?|errors?|bugs?|dates?|numbers?))\b"
    r".{0,60}?\b(?:i(?:'m|\s+am)\s+(?:about\s+to|going\s+to)|i(?:'ll|\s+will)|that\s+i(?:'ll|\s+will)|"
    r"going\s+to)\s+(?:send|paste|share|upload|attach|give|provide|post|drop)\b"
    r"|\b(?:i(?:'ll|\s+will)\s+(?:send|paste|upload|attach|share|give)\s+(?:a|the|my|some)\s+"
    r"(?:text|file|doc|document|passage|paragraph|notes?|code|article|essay|email|letter))\b.{0,45}?"
    r"\b(?:summarize|summarise|explain|review|check|analyze|analyse|read|pros|cons|key\s+points?)\b",
    re.IGNORECASE,
)

_CANCEL_PENDING_RE = re.compile(
    r"^\s*(?:never\s*mind|nevermind|cancel(?:\s+that|\s+waiting)?|forget\s+(?:it|waiting|that)|"
    r"skip\s+(?:it|that|waiting)|don'?t\s+wait|no\s+thanks|abort|stop\s+waiting)\s*[.!]*\s*$",
    re.IGNORECASE,
)

_TRIVIAL_FILE_PROMPTS = frozenset(
    {
        "", "here", "this", "attached", "file", "upload", "uploaded", "see",
        "check", "look", "here it is", "here is the file", "sending the file",
        "i attached it", "i uploaded it", "attached it", "here you go",
    }
)

_PREV_SOURCE_REF_RE = re.compile(
    r"\b(?:from|in|of|about|using)\s+(?:that|the|this)\s+(?:file|doc|document|attachment|notes?|text\s+i\s+pasted|"
    r"passage\s+i\s+(?:pasted|sent)|earlier\s+text|previous\s+text|last\s+answer|last\s+reply|"
    r"previous\s+answer|previous\s+reply|above\s+text)\b"
    r"|\b(?:what\s+you\s+just\s+(?:wrote|said|summarized|generated)|in\s+what\s+i\s+(?:just\s+)?pasted)\b",
    re.IGNORECASE,
)

_TRAILING_INSTRUCTION_RE = re.compile(
    r"^(?:please\s+)?(?:can\s+you\s+)?(?:summarize|summarise|explain|analyze|analyse|review|check|"
    r"find\s+(?:the\s+)?(?:pros|cons|advantages|disadvantages|main\s+points?|key\s+points?|summary)|"
    r"list\s+(?:the\s+)?(?:pros|cons|key\s+points?|main\s+points?)|what\s+(?:is|does|are)\s+this|"
    r"give\s+(?:me\s+)?(?:a\s+)?summary|tldr|tl;dr|rewrite\s+this|simplify\s+this|shorten\s+this)",
    re.IGNORECASE,
)

_LEADING_INSTRUCTION_RE = re.compile(
    r"^\s*(?:please\s+)?(?:can\s+you\s+)?(?:summarize|summarise|explain|analyze|analyse|review|check|"
    r"find\s+(?:the\s+)?(?:pros|cons|advantages|disadvantages|main\s+points?|key\s+points?|summary)|"
    r"list\s+(?:the\s+)?(?:pros|cons|key\s+points?|main\s+points?)|"
    r"give\s+(?:me\s+)?(?:a\s+)?summary\s+of|tldr\s+of?|tl;dr\s*:?|read\s+(?:this|the\s+following)|"
    r"rewrite|simplify|shorten)\b[^:\n]{0,60}(?::|\n)",
    re.IGNORECASE,
)

# Standalone wait / cancel symbol tokens (full emoji layer arrives in P1).
_WAIT_SYMBOLS = frozenset({"⏳", "⌛", "⏱", "⏱️"})
_CANCEL_SYMBOLS = frozenset({"🛑", "❌", "⛔", "🚫"})

# Unwired suggestions.py chips + natural paraphrases.
_CHIP_PROVENANCE_RE = re.compile(
    r"^\s*(?:where\s+did\s+you\s+(?:read|get|find)\s+that|"
    r"what(?:'s|\s+is|\s+are)\s+(?:your|the)\s+(?:source|sources|citation|citations)|"
    r"show\s+(?:me\s+)?(?:your|the)\s+(?:source|sources|citations?)|cite\s+your\s+source|sources?\??)\s*[?.!]*\s*$",
    re.IGNORECASE,
)
_CHIP_SIMPLIFY_RE = re.compile(
    r"^\s*(?:explain\s+(?:that|it|this)\s+(?:more\s+)?simply|make\s+(?:that|it|this)\s+simpler|"
    r"simpler\s+please|in\s+simple\s+words|eli5|simplify\s+(?:that|it|this)|say\s+(?:that|it)\s+simply)\s*[?.!]*\s*$",
    re.IGNORECASE,
)
_CHIP_NUMBERS_RE = re.compile(
    r"^\s*(?:explain\s+(?:the|those|these)\s+numbers|what\s+do\s+(?:the|those|these)\s+numbers\s+mean|"
    r"break\s+down\s+(?:the|those)\s+numbers)\s*[?.!]*\s*$",
    re.IGNORECASE,
)
_CHIP_STEPS_RE = re.compile(
    r"^\s*(?:walk\s+me\s+through\s+(?:the\s+)?steps|explain\s+step\s+by\s+step|"
    r"break\s+(?:that|it|this)\s+into\s+steps|show\s+(?:me\s+)?the\s+steps)\s*[?.!]*\s*$",
    re.IGNORECASE,
)

# Aspect alias map shared with P3 section-aware RAG.
ASPECT_ALIASES: dict[str, tuple[str, ...]] = {
    "pros": ("advantages", "benefits", "uses", "applications", "importance", "positive effects", "merits", "ecological role", "value"),
    "cons": ("disadvantages", "drawbacks", "risks", "limitations", "hazards", "criticism", "negative effects", "flooding", "erosion", "challenges", "damage"),
    "mechanism": ("how it works", "operation", "mechanism", "process", "cycle", "working", "principles", "formation", "production"),
    "examples": ("examples", "types", "uses", "applications", "notable", "instances", "varieties"),
    "history": ("history", "origin", "etymology", "development", "discovery", "timeline", "background"),
    "cost_scale": ("cost", "economics", "price", "efficiency", "performance", "scale", "capacity"),
    "steps": ("procedure", "steps", "method", "algorithm", "instructions"),
}

_ASPECT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("pros_and_cons", re.compile(r"\b(?:pros\s+and\s+cons|advantages\s+and\s+disadvantages|benefits\s+and\s+drawbacks|good\s+and\s+bad)\b", re.IGNORECASE)),
    ("cons", re.compile(r"\b(?:cons|disadvantages?|drawbacks?|downsides?|limitations?|risks?|hazards?|criticism|negative\s+effects?|harmful\s+effects?)\b", re.IGNORECASE)),
    ("pros", re.compile(r"\b(?:pros|advantages?|benefits?|merits?|upsides?|positive\s+effects?|importance|why\s+is\s+.+?\s+good|uses\s+of)\b", re.IGNORECASE)),
    ("mechanism", re.compile(r"\b(?:how\s+(?:does|do|is)\s+(?:it|they|this|that)\s+work|how\s+it\s+works|mechanism|operation|process\s+of)\b", re.IGNORECASE)),
    ("examples", re.compile(r"\b(?:examples?\s+of|give\s+(?:me\s+)?an?\s+example|types\s+of|instances?\s+of)\b", re.IGNORECASE)),
    ("history", re.compile(r"\b(?:history\s+of|origin\s+of|etymology|when\s+was\s+.+?\s+(?:invented|created|discovered|founded))\b", re.IGNORECASE)),
    ("cost_scale", re.compile(r"\b(?:cost|price|economics|efficiency|scale|capacity)\b", re.IGNORECASE)),
    ("expand", re.compile(r"\b(?:tell\s+(?:me\s+)?more|more\s+(?:details?|about\s+(?:it|her|him|them|this|that))|go\s+deeper|elaborate|continue|keep\s+going)\b", re.IGNORECASE)),
)

# Memory mutations: correction/supersede, temporary turn scope, selective forget, keep-except, grouped recall.
_MEM_SUPERSEDE_RE = re.compile(
    r"^\s*(?:actually|sorry|correction|update|change|instead)\s*[,:\s]+(?:my\s+)?"
    r"(?!(?:the\s+)?(?:subject|recipient|to|cc|bcc|reply[\s\-]?to|sender|from|signature|tone|draft|title)\b)"
    r"(name|city|age|school|class|grade|birthday|pet|hobby|job|role|country|email|phone|"
    r"favorite\s+\w+|favourite\s+\w+|[A-Za-z][A-Za-z0-9 _\-]{1,28})\s+(?:is(?:\s+now)?|to|=)\s+([^?.!\n]{1,80})[.!]*\s*$",
    re.IGNORECASE,
)
_MEM_TURN_SCOPE_RE = re.compile(
    r"^\s*(?:for\s+this\s+(?:question|turn|message|calculation)|temporarily|just\s+for\s+now)\s*[,:\s]+"
    r"(?:assume|let|set|suppose)?\s*([A-Za-z][A-Za-z0-9_]{0,18})\s*(?:=|is)\s*([^,;\n?!]{1,40})(?:[.,;]\s*(.+))?$",
    re.IGNORECASE,
)
_MEM_FORGET_EXCEPT_RE = re.compile(
    r"^\s*forget\s+everything(?:\s+about\s+me)?\s+(?:except|but)\s+(?:my\s+)?([^?.!\n]{1,60})[.!]*\s*$",
    re.IGNORECASE,
)
_MEM_FORGET_KEY_RE = re.compile(
    r"^\s*(?:forget|delete|remove|erase)\s+(?:my\s+|that\s+|the\s+fact\s+(?:about\s+)?|remembered\s+)?([^?.!\n]{1,50})[.!]*\s*$",
    re.IGNORECASE,
)
_MEM_LIST_RE = re.compile(
    r"^\s*(?:what\s+(?:facts?\s+)?have\s+you\s+saved|list\s+(?:all\s+)?my\s+(?:memories|saved\s+facts|facts)|show\s+(?:all\s+)?my\s+memories)\s*[?.!]*\s*$",
    re.IGNORECASE,
)


@dataclass
class SourceDetectionResult:
    input_topology: str = "plain_query"
    source_bindings: list[SourceBinding] = field(default_factory=list)
    pending_action: str = "none"  # none, wait, bind, pause, clear
    new_pending: PendingExpectation | None = None
    instruction_text: str = ""
    payload_text: str = ""
    chip_action: str = ""  # "", chip_provenance, chip_simplify, chip_explain_numbers, chip_walk_steps
    wait_reason: str = ""
    effective_text: str = ""


def _infer_pending_intent(text: str) -> tuple[str, str]:
    low = text.casefold()
    if any(w in low for w in ("summarize", "summarise", "summary", "tldr")):
        return "summarize", "overview"
    if "pros" in low and "cons" in low:
        return "analyze", "pros_and_cons"
    if "cons" in low or "disadvantage" in low or "risk" in low:
        return "analyze", "cons"
    if "pros" in low or "advantage" in low or "benefit" in low:
        return "analyze", "pros"
    if any(w in low for w in ("explain", "read", "analyze", "analyse", "review", "check")):
        return "explain", "overview"
    if any(w in low for w in ("rewrite", "proofread", "fix", "edit")):
        return "rewrite", "overview"
    return "summarize", "overview"


def _looks_like_self_contained_question(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return False
    low = stripped.casefold()
    words = stripped.split()
    if len(words) <= 10 and stripped.endswith("?"):
        return True
    if len(words) <= 8 and re.match(
        r"^(?:what|who|when|where|why|how|which|define|calculate|solve|convert|hi|hello|hey|thanks?|bye)\b",
        low,
    ):
        return True
    if re.fullmatch(r"[\d\s+\-*/^().=<>%!]+", stripped):
        return True
    return False


def _split_inline_and_query(raw: str) -> tuple[str, str, str] | None:
    """Detect query-then-inline or inline-then-query. Returns (topology, instruction, payload)."""
    text = raw.strip()
    if not text:
        return None
    # Query then inline text (colon or newline boundary with substantial payload).
    m_lead = _LEADING_INSTRUCTION_RE.match(text)
    if m_lead:
        head = m_lead.group(0).strip().rstrip(":").strip()
        body = text[m_lead.end():].strip()
        if len(body.split()) >= 12 or len(body.splitlines()) >= 2:
            return "query_then_inline_text", head, body

    # Inline text then trailing query (separated by blank line or last line/sentence).
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    if len(blocks) >= 2:
        last_block = blocks[-1]
        head_blocks = "\n\n".join(blocks[:-1]).strip()
        if (
            len(head_blocks.split()) >= 12
            and len(last_block.split()) <= 20
            and _TRAILING_INSTRUCTION_RE.search(last_block)
        ):
            return "inline_text_then_query", last_block, head_blocks
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if len(lines) >= 2:
        last_line = lines[-1]
        body = "\n".join(lines[:-1]).strip()
        if (
            len(body.split()) >= 12
            and len(last_line.split()) <= 18
            and _TRAILING_INSTRUCTION_RE.search(last_line)
        ):
            return "inline_text_then_query", last_line, body
    return None


def detect_chip_followup(raw_text: str) -> str:
    """Recognize the 4 feature-grounded suggestions.py follow-ups (plus natural paraphrases)."""
    text = raw_text.strip()
    if not text:
        return ""
    if _CHIP_PROVENANCE_RE.match(text):
        return "chip_provenance"
    if _CHIP_SIMPLIFY_RE.match(text):
        return "chip_simplify"
    if _CHIP_NUMBERS_RE.match(text):
        return "chip_explain_numbers"
    if _CHIP_STEPS_RE.match(text):
        return "chip_walk_steps"
    return ""


def detect_aspect(raw_text: str, discourse: DiscourseState) -> AspectSpec:
    """Classify the requested aspect (pros, cons, mechanism, examples, history, chip)."""
    chip = detect_chip_followup(raw_text)
    if chip == "chip_provenance":
        return AspectSpec(primary="provenance", sentence_budget=4, is_elliptical=True, resolved_from_discourse=bool(discourse.active_topic))
    if chip == "chip_simplify":
        return AspectSpec(primary="simplify", sentence_budget=3, is_elliptical=True, resolved_from_discourse=bool(discourse.active_topic))
    if chip == "chip_explain_numbers":
        return AspectSpec(primary="explain_numbers", sentence_budget=5, is_elliptical=True, resolved_from_discourse=bool(discourse.active_topic))
    if chip == "chip_walk_steps":
        return AspectSpec(primary="steps", sentence_budget=6, is_elliptical=True, resolved_from_discourse=bool(discourse.active_topic))

    text = raw_text.strip()
    matched: list[str] = []
    for name, pat in _ASPECT_PATTERNS:
        if pat.search(text):
            matched.append(name)
    primary = matched[0] if matched else "overview"
    aliases: list[str] = []
    if primary == "pros_and_cons":
        aliases = list(ASPECT_ALIASES["pros"]) + list(ASPECT_ALIASES["cons"])
    elif primary in ASPECT_ALIASES:
        aliases = list(ASPECT_ALIASES[primary])

    # Detect noun-less ellipsis ("its pros?", "and disadvantages?", "how does it work?").
    has_active = bool(discourse.active_topic and discourse.active_topic.topic)
    low = text.casefold()
    is_elliptical = bool(
        re.match(r"^(?:and\s+|what\s+about\s+)?(?:its|their|the)\s+(?:pros|cons|advantages?|disadvantages?|benefits?|drawbacks?|history|examples?|risks?)\b", low)
        or re.search(r"\b(?:how\s+does\s+it\s+work|what\s+are\s+its|explain\s+that|tell\s+me\s+more)\b", low)
        or primary in {"expand"}
    )
    budget = 6 if primary in {"mechanism", "pros_and_cons", "expand"} else (4 if primary in {"examples", "cost_scale"} else 5)
    return AspectSpec(
        primary=primary,
        secondary=matched[1:],
        section_aliases=aliases,
        sentence_budget=budget,
        is_elliptical=is_elliptical,
        resolved_from_discourse=is_elliptical and has_active,
    )


def parse_memory_ops(raw_text: str, session: SessionState) -> list[MemoryOp]:
    """Parse explicit P0 memory operations (supersede, turn-scope, selective forget, keep-except, recall)."""
    text = raw_text.strip()
    if not text:
        return []
    m_turn = _MEM_TURN_SCOPE_RE.match(text)
    if m_turn:
        key = m_turn.group(1).strip()
        val = m_turn.group(2).strip().rstrip(".,")
        cat = "math_var" if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,12}", key) and re.search(r"\d", val) else "fact"
        return [MemoryOp(op="turn_set", category=cat, key=key, value=val, scope="turn")]

    m_sup = _MEM_SUPERSEDE_RE.match(text)
    if m_sup:
        raw_key = " ".join(m_sup.group(1).strip().casefold().split()).replace("favourite", "favorite")
        val = m_sup.group(2).strip().rstrip(".,")
        if raw_key and val and raw_key not in {"this", "that", "it", "there", "here"}:
            return [MemoryOp(op="supersede", category="profile", key=raw_key, value=val, scope="persistent")]

    m_exc = _MEM_FORGET_EXCEPT_RE.match(text)
    if m_exc:
        raw_keep = m_exc.group(1).strip()
        keeps = [
            " ".join(k.strip().casefold().removeprefix("my ").split())
            for k in re.split(r"\s*(?:,|and)\s*", raw_keep)
            if k.strip()
        ]
        return [MemoryOp(op="clear_except", category="all", keep_keys=keeps)]

    m_fgt = _MEM_FORGET_KEY_RE.match(text)
    if m_fgt:
        key_txt = " ".join(m_fgt.group(1).strip().casefold().split())
        if key_txt not in {"it", "that", "this", "all variables", "variables", "vars", "all vars", "everything"}:
            # Skip single math variables already handled by var_forget in understand.py.
            if key_txt not in {k.casefold() for k in session.vars} and not key_txt.startswith("variable "):
                return [MemoryOp(op="forget", category="all", key=key_txt)]

    if _MEM_LIST_RE.match(text):
        return [MemoryOp(op="list", category="all")]

    return []


def detect_input_topology(
    raw_text: str,
    *,
    attachments: list[Attachment],
    session: SessionState,
    discourse: DiscourseState,
    persisted_file_names: set[str] | None = None,
) -> SourceDetectionResult:
    """Determine input topology, source bindings, and wait-mode transitions."""
    text = (raw_text or "").strip()
    low = text.casefold().rstrip("?.! ")
    known_names = set(persisted_file_names or set()) | {a.name for a in attachments}
    mentions = extract_file_mentions(text, known_names)
    persisted = persisted_file_names or set()
    pending = discourse.pending if (discourse.pending and discourse.pending.waiting_mode and discourse.pending.ttl_turns > 0) else None
    chip = detect_chip_followup(text)

    # 0. Explicit cancel of waiting state.
    if pending is not None and (text in _CANCEL_SYMBOLS or _CANCEL_PENDING_RE.match(text)):
        return SourceDetectionResult(
            input_topology="cancel_pending",
            pending_action="clear",
            wait_reason="user_cancelled_pending",
            effective_text=text,
        )

    # 1. Explicit chip follow-up always takes priority (never hijacked into waiting slot).
    if chip:
        bindings: list[SourceBinding] = []
        if discourse.active_topic and discourse.active_topic.last_citations:
            for c in discourse.active_topic.last_citations[:3]:
                bindings.append(
                    SourceBinding(
                        origin="prev_assistant_answer",
                        ref_id=str(c.get("title") or c.get("source") or ""),
                        role="context_only",
                        text_preview=str(c.get("snippet") or "")[:120],
                    )
                )
        return SourceDetectionResult(
            input_topology="reference_previous_source",
            source_bindings=bindings,
            pending_action="pause" if pending else "none",
            chip_action=chip,
            effective_text=text,
        )

    # 2. Fulfill active pending task ("asked first, pasted/uploaded later" OR "file first, asked later").
    if pending is not None:
        if pending.missing_slot == "clarification" and pending.bound_refs and text and not _DEFERRED_WAIT_RE.search(text):
            # Turn 1 had file_attached_only; Turn 2 provides the instruction.
            file_refs = [f"@{name}" for name in pending.bound_refs if f"@{name}" not in text]
            merged = (f"{' '.join(file_refs)} {text}").strip()
            bindings = [
                SourceBinding(origin="session_file", ref_id=name, role="primary")
                for name in pending.bound_refs
            ]
            return SourceDetectionResult(
                input_topology="file_attached_then_query",
                source_bindings=bindings,
                pending_action="bind",
                instruction_text=text,
                effective_text=merged,
            )

        has_supply_payload = bool(attachments) or bool(mentions) or (
            len(text.split()) >= 12 or len(text.splitlines()) >= 2
        )
        if pending.missing_slot in {"text", "file", "text_or_file"} and has_supply_payload and not _DEFERRED_WAIT_RE.search(text):
            if attachments:
                bindings = [
                    SourceBinding(origin="uploaded_file", ref_id=a.name, role="primary", text_preview=a.text[:140])
                    for a in attachments
                ]
                prefix = pending.instruction_summary or "summarize"
                merged = f"{' '.join('@' + a.name for a in attachments)} {prefix}"
                if text and low not in _TRIVIAL_FILE_PROMPTS:
                    merged = f"{merged}: {text}"
                return SourceDetectionResult(
                    input_topology="asked_first_text_later",
                    source_bindings=bindings,
                    pending_action="bind",
                    instruction_text=prefix,
                    payload_text="\n".join(a.text for a in attachments),
                    effective_text=merged,
                )
            if mentions:
                bindings = [SourceBinding(origin="session_file", ref_id=m, role="primary") for m in mentions]
                prefix = pending.instruction_summary or "summarize"
                return SourceDetectionResult(
                    input_topology="asked_first_text_later",
                    source_bindings=bindings,
                    pending_action="bind",
                    instruction_text=prefix,
                    effective_text=f"{text} {prefix}".strip(),
                )
            # Inline text supplied with no competing question.
            if not _looks_like_self_contained_question(text):
                bindings = [
                    SourceBinding(
                        origin="inline_text",
                        ref_id="pending_paste",
                        span=f"1-{max(1, len(text.splitlines()))}",
                        role="primary",
                        text_preview=text[:140],
                    )
                ]
                prefix = pending.instruction_summary or "summarize"
                return SourceDetectionResult(
                    input_topology="asked_first_text_later",
                    source_bindings=bindings,
                    pending_action="bind",
                    instruction_text=prefix,
                    payload_text=text,
                    effective_text=f"{prefix}:\n{text}",
                )

    # 3. Ask first, supply later ("summarize the text I'm about to send",
    # "find pros and cons from the text I will paste next") — checked BEFORE generic wait!
    if not attachments and _ASK_FIRST_SUPPLY_LATER_RE.search(text):
        want_intent, want_aspect = _infer_pending_intent(text)
        slot = "file" if re.search(r"\b(?:file|upload|attach|document|doc|pdf|docx)\b", low) else "text"
        return SourceDetectionResult(
            input_topology="asked_first_text_later",
            source_bindings=[SourceBinding(origin="pending_user_supply", ref_id=slot, role="primary")],
            pending_action="wait",
            new_pending=PendingExpectation(
                task_id=uuid.uuid4().hex[:8],
                intent=want_intent,
                aspect=want_aspect,
                missing_slot=slot,
                target_question=text,
                instruction_summary=want_intent if want_intent != "analyze" else f"find {want_aspect.replace('_', ' ')}",
                created_turn=session.turn_count,
                ttl_turns=3,
                waiting_mode=True,
            ),
            wait_reason="ask_first_supply_later",
            effective_text=text,
        )

    # 4. Deferred "wait" signal OR standalone ⏳ / ⌛.
    if text in _WAIT_SYMBOLS or (_DEFERRED_WAIT_RE.search(text) and not attachments and len(text.split()) <= 35):
        want_intent, want_aspect = _infer_pending_intent(text)
        slot = "file" if re.search(r"\b(?:upload|attach|file|doc|document|pdf|docx)\b", low) else (
            "text" if re.search(r"\b(?:paste|type|text|passage|paragraph|message)\b", low) else "text_or_file"
        )
        instr = (
            (want_intent if want_intent != "analyze" else f"find {want_aspect.replace('_', ' ')}")
            if _ASK_FIRST_SUPPLY_LATER_RE.search(text)
            else (pending.instruction_summary if pending else "")
        )
        return SourceDetectionResult(
            input_topology="deferred_wait_signal",
            source_bindings=[SourceBinding(origin="pending_user_supply", ref_id=slot, role="primary")],
            pending_action="wait",
            new_pending=PendingExpectation(
                task_id=uuid.uuid4().hex[:8],
                intent=want_intent if instr else "unknown",
                aspect=want_aspect,
                missing_slot=slot,
                target_question=text,
                instruction_summary=instr or "summarize",
                created_turn=session.turn_count,
                ttl_turns=3,
                waiting_mode=True,
            ),
            wait_reason="explicit_wait_signal",
            effective_text=text,
        )

    # 5. File attached without a real prompt → store pending clarification, never search web.
    if attachments and low in _TRIVIAL_FILE_PROMPTS:
        names = [a.name for a in attachments]
        bindings = [
            SourceBinding(origin="uploaded_file", ref_id=a.name, role="primary", text_preview=a.text[:140])
            for a in attachments
        ]
        return SourceDetectionResult(
            input_topology="file_attached_only",
            source_bindings=bindings,
            pending_action="wait",
            new_pending=PendingExpectation(
                task_id=uuid.uuid4().hex[:8],
                intent="unknown",
                missing_slot="clarification",
                target_question="",
                instruction_summary="",
                created_turn=session.turn_count,
                ttl_turns=3,
                waiting_mode=True,
                bound_refs=names,
            ),
            wait_reason="file_attached_only",
            effective_text=text,
        )

    # 6. File(s) attached or @mentioned with query (+ mixed local & external compare).
    if attachments or any(m in persisted for m in mentions):
        bindings = [
            SourceBinding(origin="uploaded_file", ref_id=a.name, role="primary", text_preview=a.text[:140])
            for a in attachments
        ]
        for m in mentions:
            if m in persisted and all(b.ref_id != m for b in bindings):
                bindings.append(SourceBinding(origin="session_file", ref_id=m, role="primary"))
        is_mixed_compare = (
            len(bindings) == 1
            and bool(re.search(r"\b(?:vs\.?|versus|compare\b.+\b(?:with|to|and))\b", low))
            and not re.search(r"\b@\S+\s+(?:vs\.?|versus|and)\s+@\S+", low)
        )
        if is_mixed_compare:
            bindings[0].role = "comparison_a"
            bindings.append(SourceBinding(origin="online_api", ref_id="comparison_target", role="comparison_b"))
            return SourceDetectionResult(
                input_topology="mixed_external_and_local",
                source_bindings=bindings,
                pending_action="pause" if pending else "none",
                effective_text=text,
            )
        return SourceDetectionResult(
            input_topology="file_attached_with_query",
            source_bindings=bindings,
            pending_action="pause" if pending else "none",
            effective_text=text,
        )

    # 7. Inline pasted text + question (either order).
    split_inline = _split_inline_and_query(text)
    if split_inline is not None:
        topo, instr, payload = split_inline
        return SourceDetectionResult(
            input_topology=topo,
            source_bindings=[
                SourceBinding(
                    origin="inline_text",
                    ref_id="inline_block",
                    span=f"1-{max(1, len(payload.splitlines()))}",
                    role="primary",
                    text_preview=payload[:140],
                )
            ],
            pending_action="pause" if pending else "none",
            instruction_text=instr,
            payload_text=payload,
            effective_text=f"{instr}:\n{payload}",
        )

    # 8. Reference to previous source ("from that file", "from your last answer").
    if _PREV_SOURCE_REF_RE.search(text):
        bindings = []
        if "file" in low or "doc" in low or "attachment" in low:
            if persisted:
                for name in sorted(persisted)[:2]:
                    bindings.append(SourceBinding(origin="session_file", ref_id=name, role="primary"))
        elif discourse.active_topic and discourse.active_topic.last_artifact:
            bindings.append(
                SourceBinding(
                    origin="prev_assistant_answer",
                    ref_id=str(discourse.active_topic.last_artifact.get("turn_id") or "last"),
                    role="primary",
                    text_preview=str(discourse.active_topic.last_artifact.get("text_preview") or "")[:140],
                )
            )
        return SourceDetectionResult(
            input_topology="reference_previous_source",
            source_bindings=bindings,
            pending_action="pause" if pending else "none",
            effective_text=text,
        )

    return SourceDetectionResult(
        input_topology="plain_query",
        pending_action="pause" if pending else "none",
        effective_text=text,
    )
