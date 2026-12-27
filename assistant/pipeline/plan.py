"""Stage 5: Task DAG planning (build-plan §8.5)."""

from __future__ import annotations

from assistant.pipeline.route import RouteDecision
from assistant.types import SemanticFrame, TaskNode, TaskPlan


def plan(
    frame: SemanticFrame,
    decision: RouteDecision,
    *,
    max_tasks: int = 5,
    max_retries: int = 2,
    deadline_ms: int = 4000,
) -> TaskPlan:
    intent = frame.intent
    tasks: list[TaskNode] = []

    if intent in {"empty", "too_long", "ambiguous", "contradictory_constraints", "unsupported_language"}:
        tasks.append(
            TaskNode(
                id="t1",
                type="ask_user",
                args={"intent": intent, "constraint": frame.constraint},
            )
        )
    elif intent in {
        "greeting",
        "who_are_you",
        "thanks",
        "goodbye",
        "smalltalk",
        "repair",
        "profile_set",
        "memory_who_am_i",
        "memory_attr_get",
        "memory_profile_dump",
        "memory_history",
        "var_list",
        "var_clear",
        "var_forget",
        "local_time",
        "local_date",
        "local_datetime",
        "summarize_inline",
        "summarize_last",
        "pragmatic",
    }:
        tasks.append(
            TaskNode(
                id="t1",
                type="compute" if intent.startswith("local_") else "rule",
                args={"intent": intent, "target": frame.target, "constraint": frame.constraint},
            )
        )
    elif intent == "comparison":
        pair = frame.constraint.get("comparison_pair") or []
        left = str(pair[0]) if len(pair) == 2 else frame.target
        right = str(pair[1]) if len(pair) == 2 else frame.target
        tasks.append(
            TaskNode(
                id="t1",
                type="retrieve",
                args={"source": "wikipedia", "query": left, "branch": "a"},
            )
        )
        tasks.append(
            TaskNode(
                id="t2",
                type="retrieve",
                args={"source": "wikipedia", "query": right, "branch": "b"},
            )
        )
        tasks.append(
            TaskNode(
                id="t3",
                type="realise",
                args={"template": "comparison"},
                depends_on=["t1", "t2"],
            )
        )
    elif intent == "unknown":
        tasks.append(TaskNode(id="t1", type="ask_user", args={"intent": "unknown"}))
    else:
        source = decision.default_sources[0] if decision.default_sources else "none"
        task_type = "compute" if intent == "computation" else "api"
        tasks.append(
            TaskNode(
                id="t1",
                type=task_type,
                args={"source": source, "intent": intent, "query": frame.target},
            )
        )

    if len(tasks) < max_tasks and tasks[-1].type != "realise":
        last_id = tasks[-1].id
        tasks.append(
            TaskNode(
                id=f"t{len(tasks) + 1}",
                type="realise",
                args={"intent": intent, "route_class": decision.question_class},
                depends_on=[last_id],
            )
        )

    return TaskPlan(
        tasks=tasks[:max_tasks],
        max_tasks=max_tasks,
        max_retries=max_retries,
        deadline_ms=deadline_ms,
    )
