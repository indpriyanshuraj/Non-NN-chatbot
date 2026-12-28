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
class SessionState:
    session_id: str
    last_entities: list[dict[str, Any]] = field(default_factory=list)
    last_intent: str = ""
    topic: list[str] = field(default_factory=list)
    turns: list[TurnRecord] = field(default_factory=list)
    profile: dict[str, str] = field(default_factory=dict)
    vars: dict[str, str] = field(default_factory=dict)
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
