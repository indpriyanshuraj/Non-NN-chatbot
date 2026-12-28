"""Shared typed data structures for the pipeline and HTTP protocol."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


PIPELINE_STAGES: tuple[str, ...] = (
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

QUESTION_CLASSES: tuple[str, ...] = (
    "social",
    "factoid",
    "definition",
    "live_data",
    "place",
    "computation",
    "comparison",
    "memory",
    "pragmatic",
    "creative",
    "procedural",
    "ambiguous",
    "unknown",
)


@dataclass
class TraceEvent:
    """Real intermediate decision emitted by a pipeline stage (build-plan §8)."""

    stage: str
    decision: str
    score: float
    evidence: dict[str, Any] = field(default_factory=dict)
    elapsed_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage": self.stage,
            "decision": self.decision,
            "score": round(self.score, 4),
            "evidence": self.evidence,
            "elapsed_ms": round(self.elapsed_ms, 3),
        }


@dataclass
class LanguageSpan:
    text: str
    language: str
    script: str
    confidence: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "language": self.language,
            "script": self.script,
            "confidence": round(self.confidence, 4),
        }


@dataclass
class LanguageInfo:
    """Language and script metadata preserved across the whole turn (build-plan §13.3)."""

    language: str = "und"
    script: str = "Unknown"
    romanized: bool = False
    mixed: bool = False
    spans: list[LanguageSpan] = field(default_factory=list)
    confidence: float = 0.0
    abstained: bool = True
    supported: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "language": self.language,
            "script": self.script,
            "romanized": self.romanized,
            "mixed": self.mixed,
            "spans": [s.to_dict() for s in self.spans],
            "confidence": round(self.confidence, 4),
            "abstained": self.abstained,
            "supported": self.supported,
        }


@dataclass
class SemanticFrame:
    intent: str = "unknown"
    target: str = ""
    constraint: dict[str, Any] = field(default_factory=dict)
    outcome: str = ""
    entities: list[str] = field(default_factory=list)
    unknown_words: list[str] = field(default_factory=list)
    confidence: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "intent": self.intent,
            "target": self.target,
            "constraint": self.constraint,
            "outcome": self.outcome,
            "entities": self.entities,
            "unknown_words": self.unknown_words,
            "confidence": round(self.confidence, 4),
        }


@dataclass
class TaskNode:
    id: str
    type: str  # retrieve, api, compute, rule, ask_user, realise
    args: dict[str, Any] = field(default_factory=dict)
    depends_on: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type,
            "args": self.args,
            "depends_on": self.depends_on,
        }


@dataclass
class TaskPlan:
    tasks: list[TaskNode] = field(default_factory=list)
    max_tasks: int = 5
    max_retries: int = 2
    deadline_ms: int = 4000

    def to_dict(self) -> dict[str, Any]:
        return {
            "tasks": [t.to_dict() for t in self.tasks],
            "budget": {
                "max_tasks": self.max_tasks,
                "max_retries": self.max_retries,
                "deadline_ms": self.deadline_ms,
            },
        }


@dataclass
class TaskResult:
    task_id: str
    value: Any
    confidence: float
    source: str
    elapsed_ms: float
    citations: list["Citation"] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "value": self.value,
            "confidence": round(self.confidence, 4),
            "source": self.source,
            "elapsed_ms": round(self.elapsed_ms, 3),
            "citations": [c.to_dict() for c in self.citations],
        }


@dataclass
class Citation:
    source: str
    title: str
    url: str = ""
    snippet: str = ""
    stale: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "title": self.title,
            "url": self.url,
            "snippet": self.snippet,
            "stale": self.stale,
        }


@dataclass
class TurnRecord:
    role: str
    text: str
    intent: str
    language: str
    timestamp: int
    turn_id: str = ""
    parent_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "role": self.role,
            "text": self.text,
            "intent": self.intent,
            "language": self.language,
            "timestamp": self.timestamp,
            "turn_id": self.turn_id,
            "parent_id": self.parent_id,
        }


@dataclass
class EmojiSignal:
    """Single emoji or emoticon token with semantic polarity metadata."""

    char: str
    category: str = "neutral"  # confirm, reject, thanks, humor, anger, sadness, thinking, question, emphasis, cancel, wait, sarcasm
    polarity: float = 0.0
    count: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "char": self.char,
            "category": self.category,
            "polarity": round(self.polarity, 3),
            "count": self.count,
        }


@dataclass
class SymbolSignals:
    """Structured emoji, emoticon, operator, currency, unit and marker cues."""

    emojis: list[EmojiSignal] = field(default_factory=list)
    emoticons: list[str] = field(default_factory=list)
    reaction: str | None = None
    operators: list[str] = field(default_factory=list)
    currencies: list[str] = field(default_factory=list)
    units: list[str] = field(default_factory=list)
    markers: list[str] = field(default_factory=list)
    sentiment_hint: float = 0.0
    is_symbol_only: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "emojis": [e.to_dict() for e in self.emojis],
            "emoticons": list(self.emoticons),
            "reaction": self.reaction,
            "operators": list(self.operators),
            "currencies": list(self.currencies),
            "units": list(self.units),
            "markers": list(self.markers),
            "sentiment_hint": round(self.sentiment_hint, 3),
            "is_symbol_only": self.is_symbol_only,
        }


@dataclass
class SourceBinding:
    """Where a turn's input content comes from, with span/provenance details."""

    origin: str  # inline_text, uploaded_file, session_file, prev_turn_text, prev_assistant_answer, pending_user_supply, local_memory, local_cache_section, online_api
    ref_id: str = ""
    span: str = ""
    role: str = "primary"  # primary, secondary, comparison_a, comparison_b, context_only
    text_preview: str = ""
    confidence: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "origin": self.origin,
            "ref_id": self.ref_id,
            "span": self.span,
            "role": self.role,
            "text_preview": self.text_preview[:160],
            "confidence": round(self.confidence, 4),
        }


@dataclass
class AspectSpec:
    """Fine-grained requested aspect for section-aware RAG & follow-up routing."""

    primary: str = "overview"
    secondary: list[str] = field(default_factory=list)
    section_aliases: list[str] = field(default_factory=list)
    sentence_budget: int = 5
    is_elliptical: bool = False
    resolved_from_discourse: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "primary": self.primary,
            "secondary": list(self.secondary),
            "section_aliases": list(self.section_aliases),
            "sentence_budget": self.sentence_budget,
            "is_elliptical": self.is_elliptical,
            "resolved_from_discourse": self.resolved_from_discourse,
        }


@dataclass
class MemoryRecord:
    """Structured, scoped, auditable memory item."""

    id: str
    category: str  # profile, fact, preference, correction, math_var, artifact, creative_seen, feedback_hint
    key: str
    value: str
    scope: str = "persistent"  # turn, session, persistent
    explicit: bool = True
    confidence: float = 1.0
    created_at: int = 0
    updated_at: int = 0
    expires_at: int | None = None
    pinned: bool = False
    supersedes: str | None = None
    source_turn_id: str = ""
    active: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "category": self.category,
            "key": self.key,
            "value": self.value,
            "scope": self.scope,
            "explicit": self.explicit,
            "confidence": round(self.confidence, 4),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "expires_at": self.expires_at,
            "pinned": self.pinned,
            "supersedes": self.supersedes,
            "source_turn_id": self.source_turn_id,
            "active": self.active,
        }


@dataclass
class MemoryOp:
    """Requested memory mutation/query parsed from a turn."""

    op: str  # set, supersede, forget, clear_except, list, turn_set
    category: str = "profile"
    key: str = ""
    value: str = ""
    scope: str = "persistent"
    keep_keys: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "op": self.op,
            "category": self.category,
            "key": self.key,
            "value": self.value,
            "scope": self.scope,
            "keep_keys": list(self.keep_keys),
        }


@dataclass
class PendingExpectation:
    """Deferred input / wait-mode slot awaiting user text, file, or clarification."""

    task_id: str
    intent: str = "unknown"
    aspect: str = "overview"
    missing_slot: str = "text_or_file"  # text, file, text_or_file, clarification, confirmation
    target_question: str = ""
    instruction_summary: str = ""
    created_turn: int = 0
    ttl_turns: int = 3
    waiting_mode: bool = True
    bound_refs: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "intent": self.intent,
            "aspect": self.aspect,
            "missing_slot": self.missing_slot,
            "target_question": self.target_question,
            "instruction_summary": self.instruction_summary,
            "created_turn": self.created_turn,
            "ttl_turns": self.ttl_turns,
            "waiting_mode": self.waiting_mode,
            "bound_refs": list(self.bound_refs),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PendingExpectation":
        return cls(
            task_id=str(data.get("task_id") or ""),
            intent=str(data.get("intent") or "unknown"),
            aspect=str(data.get("aspect") or "overview"),
            missing_slot=str(data.get("missing_slot") or "text_or_file"),
            target_question=str(data.get("target_question") or ""),
            instruction_summary=str(data.get("instruction_summary") or ""),
            created_turn=int(data.get("created_turn") or 0),
            ttl_turns=int(data["ttl_turns"]) if data.get("ttl_turns") is not None else 3,
            waiting_mode=bool(data.get("waiting_mode", True)),
            bound_refs=[str(x) for x in (data.get("bound_refs") or [])],
        )


@dataclass
class TopicFrame:
    """Persisted topic context enabling elliptical follow-ups and provenance recall."""

    topic: str
    entity_type: str = "unknown"
    source_title: str = ""
    source_url: str = ""
    available_headings: list[str] = field(default_factory=list)
    covered_sections: list[str] = field(default_factory=list)
    unread_sentence_hashes: list[str] = field(default_factory=list)
    last_answer_type: str = "overview"
    last_citations: list[dict[str, Any]] = field(default_factory=list)
    last_artifact: dict[str, Any] | None = None
    open_questions: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "topic": self.topic,
            "entity_type": self.entity_type,
            "source_title": self.source_title,
            "source_url": self.source_url,
            "available_headings": list(self.available_headings),
            "covered_sections": list(self.covered_sections),
            "unread_sentence_hashes": list(self.unread_sentence_hashes),
            "last_answer_type": self.last_answer_type,
            "last_citations": list(self.last_citations),
            "last_artifact": dict(self.last_artifact) if isinstance(self.last_artifact, dict) else None,
            "open_questions": list(self.open_questions),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TopicFrame":
        art = data.get("last_artifact")
        return cls(
            topic=str(data.get("topic") or ""),
            entity_type=str(data.get("entity_type") or "unknown"),
            source_title=str(data.get("source_title") or ""),
            source_url=str(data.get("source_url") or ""),
            available_headings=[str(x) for x in (data.get("available_headings") or [])],
            covered_sections=[str(x) for x in (data.get("covered_sections") or [])],
            unread_sentence_hashes=[str(x) for x in (data.get("unread_sentence_hashes") or [])],
            last_answer_type=str(data.get("last_answer_type") or "overview"),
            last_citations=[dict(c) for c in (data.get("last_citations") or []) if isinstance(c, dict)],
            last_artifact=dict(art) if isinstance(art, dict) else None,
            open_questions=[str(x) for x in (data.get("open_questions") or [])],
        )


@dataclass
class SubTaskSpec:
    """One decomposed sub-task within a compound turn."""

    id: str
    text: str
    route_hint: str = ""
    aspect_hint: str = "overview"
    depends_on: list[str] = field(default_factory=list)
    source_bindings: list[SourceBinding] = field(default_factory=list)
    status: str = "pending"  # pending, running, done, failed, abstained

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "text": self.text,
            "route_hint": self.route_hint,
            "aspect_hint": self.aspect_hint,
            "depends_on": list(self.depends_on),
            "source_bindings": [b.to_dict() for b in self.source_bindings],
            "status": self.status,
        }


@dataclass
class ControlFlowState:
    """Bounded re-entrant pipeline routing state."""

    hop_count: int = 0
    max_hops: int = 3
    visited_routes: list[str] = field(default_factory=list)
    reenter_target: str | None = None
    reenter_reason: str = ""
    deadline_ms: int = 10000
    history: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "hop_count": self.hop_count,
            "max_hops": self.max_hops,
            "visited_routes": list(self.visited_routes),
            "reenter_target": self.reenter_target,
            "reenter_reason": self.reenter_reason,
            "deadline_ms": self.deadline_ms,
            "history": list(self.history),
        }


@dataclass
class DraftArtifact:
    """Persisted stateful composition draft (email, letter, SMS, essay, report, etc.)."""

    kind: str
    topic: str
    goal: str = "general_update"
    to: list[str] = field(default_factory=list)
    cc: list[str] = field(default_factory=list)
    bcc: list[str] = field(default_factory=list)
    reply_to: str = ""
    sender: str = ""
    subject: str = ""
    date: str = ""
    tone: str = "clear"
    includes: list[str] = field(default_factory=list)
    excludes: list[str] = field(default_factory=list)
    body_paragraphs: list[str] = field(default_factory=list)
    version: int = 1
    grounded: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "topic": self.topic,
            "goal": self.goal,
            "to": list(self.to),
            "cc": list(self.cc),
            "bcc": list(self.bcc),
            "reply_to": self.reply_to,
            "sender": self.sender,
            "subject": self.subject,
            "date": self.date,
            "tone": self.tone,
            "includes": list(self.includes),
            "excludes": list(self.excludes),
            "body_paragraphs": list(self.body_paragraphs),
            "version": self.version,
            "grounded": self.grounded,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DraftArtifact":
        return cls(
            kind=str(data.get("kind") or "email"),
            topic=str(data.get("topic") or ""),
            goal=str(data.get("goal") or "general_update"),
            to=[str(x) for x in (data.get("to") or []) if str(x).strip()],
            cc=[str(x) for x in (data.get("cc") or []) if str(x).strip()],
            bcc=[str(x) for x in (data.get("bcc") or []) if str(x).strip()],
            reply_to=str(data.get("reply_to") or ""),
            sender=str(data.get("sender") or ""),
            subject=str(data.get("subject") or ""),
            date=str(data.get("date") or ""),
            tone=str(data.get("tone") or "clear"),
            includes=[str(x) for x in (data.get("includes") or [])],
            excludes=[str(x) for x in (data.get("excludes") or [])],
            body_paragraphs=[str(x) for x in (data.get("body_paragraphs") or [])],
            version=int(data.get("version") or 1),
            grounded=bool(data.get("grounded", False)),
        )


@dataclass
class DiscourseState:
    """Session-persisted continuity state (topic stack, wait slot, artifacts, creative dedupe)."""

    active_topic: TopicFrame | None = None
    topic_stack: list[TopicFrame] = field(default_factory=list)
    pending: PendingExpectation | None = None
    recent_creative_keys: list[str] = field(default_factory=list)
    last_suggestions: list[str] = field(default_factory=list)
    last_user_feedback: str | None = None
    active_style: str = ""
    corrections: list[dict[str, str]] = field(default_factory=list)
    last_user_query: str = ""
    last_route: str = ""
    last_answer_status: str = ""
    active_draft: DraftArtifact | None = None
    draft_history: dict[str, DraftArtifact] = field(default_factory=dict)
    bayes_state: dict[str, Any] = field(default_factory=dict)
    recent_names: list[str] = field(default_factory=list)
    updated_at: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "active_topic": self.active_topic.to_dict() if self.active_topic else None,
            "topic_stack": [t.to_dict() for t in self.topic_stack[-5:]],
            "pending": self.pending.to_dict() if self.pending else None,
            "recent_creative_keys": list(self.recent_creative_keys[-36:]),
            "last_suggestions": list(self.last_suggestions[:6]),
            "last_user_feedback": self.last_user_feedback,
            "active_style": self.active_style,
            "corrections": [dict(c) for c in self.corrections[-12:]],
            "last_user_query": self.last_user_query[:300],
            "last_route": self.last_route,
            "last_answer_status": self.last_answer_status,
            "active_draft": self.active_draft.to_dict() if self.active_draft else None,
            "draft_history": {
                k: v.to_dict() for k, v in list(self.draft_history.items())[-4:]
            },
            "bayes_state": dict(self.bayes_state),
            "recent_names": list(self.recent_names[-24:]),
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "DiscourseState":
        if not isinstance(data, dict) or not data:
            return cls()
        active_raw = data.get("active_topic")
        pend_raw = data.get("pending")
        draft_raw = data.get("active_draft")
        hist_raw = data.get("draft_history") or {}
        bayes_raw = data.get("bayes_state")
        return cls(
            active_topic=TopicFrame.from_dict(active_raw) if isinstance(active_raw, dict) else None,
            topic_stack=[
                TopicFrame.from_dict(t)
                for t in (data.get("topic_stack") or [])
                if isinstance(t, dict)
            ][-5:],
            pending=PendingExpectation.from_dict(pend_raw) if isinstance(pend_raw, dict) else None,
            recent_creative_keys=[str(x) for x in (data.get("recent_creative_keys") or [])][-36:],
            last_suggestions=[str(x) for x in (data.get("last_suggestions") or [])][:6],
            last_user_feedback=str(data["last_user_feedback"]) if data.get("last_user_feedback") else None,
            active_style=str(data.get("active_style") or ""),
            corrections=[
                {str(k): str(v) for k, v in c.items()}
                for c in (data.get("corrections") or [])
                if isinstance(c, dict)
            ][-12:],
            last_user_query=str(data.get("last_user_query") or "")[:300],
            last_route=str(data.get("last_route") or ""),
            last_answer_status=str(data.get("last_answer_status") or ""),
            active_draft=DraftArtifact.from_dict(draft_raw) if isinstance(draft_raw, dict) else None,
            draft_history={
                str(k): DraftArtifact.from_dict(v)
                for k, v in list(hist_raw.items())[-4:]
                if isinstance(v, dict)
            } if isinstance(hist_raw, dict) else {},
            bayes_state=dict(bayes_raw) if isinstance(bayes_raw, dict) else {},
            recent_names=[str(x) for x in (data.get("recent_names") or [])][-24:],
            updated_at=int(data.get("updated_at") or 0),
        )


@dataclass
class TurnIR:
    """Unified typed intermediate representation carried across every pipeline stage."""

    raw_text: str
    clean_text: str = ""
    sentences: list[str] = field(default_factory=list)
    tokens: list[str] = field(default_factory=list)
    language: LanguageInfo = field(default_factory=LanguageInfo)
    symbols: SymbolSignals = field(default_factory=SymbolSignals)
    source_bindings: list[SourceBinding] = field(default_factory=list)
    input_topology: str = "plain_query"
    aspect: AspectSpec = field(default_factory=AspectSpec)
    memory_ops: list[MemoryOp] = field(default_factory=list)
    relevant_memories: list[MemoryRecord] = field(default_factory=list)
    resolved_topic: str | None = None
    frame: SemanticFrame = field(default_factory=SemanticFrame)
    sub_tasks: list[SubTaskSpec] = field(default_factory=list)
    pending_action: str = "none"  # none, wait, bind, pause, clear
    control: ControlFlowState = field(default_factory=ControlFlowState)
    provenance_refs: list[dict[str, Any]] = field(default_factory=list)
    effective_text: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "input_topology": self.input_topology,
            "pending_action": self.pending_action,
            "resolved_topic": self.resolved_topic,
            "aspect": self.aspect.to_dict(),
            "source_bindings": [b.to_dict() for b in self.source_bindings],
            "memory_ops": [m.to_dict() for m in self.memory_ops],
            "relevant_memory_count": len(self.relevant_memories),
            "symbols_reaction": self.symbols.reaction,
            "sub_task_count": len(self.sub_tasks),
            "hop_count": self.control.hop_count,
        }


@dataclass
class SessionState:
    session_id: str
    last_entities: list[dict[str, Any]] = field(default_factory=list)
    last_intent: str = ""
    topic: list[str] = field(default_factory=list)
    turns: list[TurnRecord] = field(default_factory=list)
    profile: dict[str, str] = field(default_factory=dict)
    vars: dict[str, str] = field(default_factory=dict)
    discourse: dict[str, Any] = field(default_factory=dict)
    turn_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "last_entities": self.last_entities,
            "last_intent": self.last_intent,
            "topic": self.topic,
            "turns": [t.to_dict() for t in self.turns],
            "profile": self.profile,
            "vars": self.vars,
            "discourse": self.discourse,
            "turn_count": self.turn_count,
        }


@dataclass
class Attachment:
    name: str
    mime: str = "text/plain"
    size: int = 0
    text: str = ""


@dataclass
class AnswerRequest:
    session_id: str
    text: str
    options: dict[str, Any] = field(default_factory=dict)
    attachments: list[Attachment] = field(default_factory=list)


@dataclass
class AnswerResponse:
    answer: str
    trace: list[TraceEvent]
    citations: list[Citation]
    confidence: float
    language: LanguageInfo
    session_id: str
    elapsed_ms: float
    route_class: str = "unknown"
    thinking: list[str] = field(default_factory=list)
    model: str = "auto"
    suggestions: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "answer": self.answer,
            "thinking": list(self.thinking),
            "suggestions": list(self.suggestions),
            "trace": [e.to_dict() for e in self.trace],
            "citations": [c.to_dict() for c in self.citations],
            "confidence": round(self.confidence, 4),
            "language": self.language.to_dict(),
            "session_id": self.session_id,
            "elapsed_ms": round(self.elapsed_ms, 3),
            "route_class": self.route_class,
            "model": self.model,
        }
