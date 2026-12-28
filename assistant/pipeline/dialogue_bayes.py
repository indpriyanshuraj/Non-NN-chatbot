"""Phase C discrete probabilistic dialogue control & narrow 1D Kalman telemetry.

- `Dialogue2TBN`: tiny 4-node Two-Slice Dynamic Bayesian Network updated via exact forward filtering.
- `DialoguePOMDP`: factored belief-state POMDP (Young, Gasic, Thomson & Williams 2013) selecting
  expected-utility dialogue actions under uncertainty.
- `ToolBudgetMDP`: small value-based planner choosing retrieval/reasoning steps within hop/deadline budgets.
- `ScalarKalmanFilter`: 1D continuous Gaussian filter ONLY for continuous scalar preferences
  (e.g., smoothed preferred answer word length `mu +/- sigma` — NEVER used for discrete intents/topics!).
"""

from __future__ import annotations

from dataclasses import dataclass, field


def _clamp01(x: float) -> float:
    return max(0.0, min(1.0, x))


@dataclass
class Dialogue2TBN:
    """Tiny 4-variable factored 2-slice Dynamic Bayesian Network over turn transitions."""

    topic_continuity: float = 0.5
    draft_active: float = 0.0
    user_frustration: float = 0.05
    pending_mode: float = 0.0

    def step(
        self,
        *,
        has_topic_overlap: bool = False,
        is_draft_turn: bool = False,
        is_draft_revision: bool = False,
        negative_signal: bool = False,
        positive_signal: bool = False,
        waiting_signal: bool = False,
        pending_fulfilled: bool = False,
    ) -> dict[str, float]:
        """Exact binary-HMM forward filtering step per factored latent variable."""
        def _filter(prior: float, p_stay_on: float, p_turn_on: float, p_obs_given_on: float, p_obs_given_off: float) -> float:
            pred = prior * p_stay_on + (1.0 - prior) * p_turn_on
            num = pred * p_obs_given_on
            den = num + (1.0 - pred) * p_obs_given_off
            return _clamp01(num / den if den > 1e-12 else pred)

        self.topic_continuity = _filter(
            self.topic_continuity,
            0.78,
            0.22,
            0.88 if has_topic_overlap else 0.25,
            0.20 if has_topic_overlap else 0.72,
        )
        self.draft_active = _filter(
            self.draft_active,
            0.88 if not pending_fulfilled else 0.50,
            0.10,
            0.96 if (is_draft_turn or is_draft_revision) else 0.35,
            0.05 if (is_draft_turn or is_draft_revision) else 0.65,
        )
        obs_fr_on = 0.90 if negative_signal else (0.10 if positive_signal else 0.30)
        obs_fr_off = 0.12 if negative_signal else (0.75 if positive_signal else 0.65)
        self.user_frustration = _filter(self.user_frustration, 0.62, 0.06, obs_fr_on, obs_fr_off)

        obs_pd_on = 0.95 if waiting_signal else (0.04 if pending_fulfilled else 0.45)
        obs_pd_off = 0.08 if waiting_signal else (0.90 if pending_fulfilled else 0.55)
        self.pending_mode = _filter(self.pending_mode, 0.80, 0.04, obs_pd_on, obs_pd_off)
        return self.to_dict()

    def to_dict(self) -> dict[str, float]:
        return {
            "topic_continuity": round(self.topic_continuity, 4),
            "draft_active": round(self.draft_active, 4),
            "user_frustration": round(self.user_frustration, 4),
            "pending_mode": round(self.pending_mode, 4),
        }


HYPOTHESES: tuple[str, ...] = (
    "answer_direct",
    "revise_draft",
    "clarify_meaning",
    "wait_for_source",
    "use_file",
    "abstain",
)

# Utility matrix R[action][true_state]
_UTILITY_MATRIX: dict[str, dict[str, float]] = {
    "answer_direct": {
        "answer_direct": 10.0,
        "revise_draft": -4.0,
        "clarify_meaning": -6.0,
        "wait_for_source": -8.0,
        "use_file": -5.0,
        "abstain": -15.0,
    },
    "revise_draft": {
        "answer_direct": -4.0,
        "revise_draft": 9.5,
        "clarify_meaning": -3.0,
        "wait_for_source": -5.0,
        "use_file": -4.0,
        "abstain": -8.0,
    },
    "clarify_meaning": {
        "answer_direct": -3.0,
        "revise_draft": -2.0,
        "clarify_meaning": 7.0,
        "wait_for_source": 0.0,
        "use_file": -2.0,
        "abstain": 1.0,
    },
    "wait_for_source": {
        "answer_direct": -7.0,
        "revise_draft": -5.0,
        "clarify_meaning": -1.0,
        "wait_for_source": 8.5,
        "use_file": -2.0,
        "abstain": 0.0,
    },
    "use_file": {
        "answer_direct": -3.0,
        "revise_draft": -4.0,
        "clarify_meaning": -2.0,
        "wait_for_source": -2.0,
        "use_file": 9.5,
        "abstain": -6.0,
    },
    "abstain": {
        "answer_direct": -4.0,
        "revise_draft": -4.0,
        "clarify_meaning": -1.0,
        "wait_for_source": -1.0,
        "use_file": -3.0,
        "abstain": 4.0,
    },
}


@dataclass
class DialoguePOMDP:
    """Factored belief-state POMDP choosing maximum expected-utility dialogue action."""

    belief: dict[str, float] = field(
        default_factory=lambda: {h: 1.0 / len(HYPOTHESES) for h in HYPOTHESES}
    )

    def update(self, likelihoods: dict[str, float]) -> dict[str, float]:
        raw = {
            h: max(1e-6, self.belief.get(h, 1.0 / len(HYPOTHESES))) * max(1e-6, likelihoods.get(h, 0.1))
            for h in HYPOTHESES
        }
        z = sum(raw.values())
        self.belief = {h: v / z for h, v in raw.items()}
        return dict(self.belief)

    def choose_action(self) -> tuple[str, float, dict[str, float]]:
        ev_map: dict[str, float] = {}
        for action, row in _UTILITY_MATRIX.items():
            ev_map[action] = round(
                sum(self.belief.get(state, 0.0) * row[state] for state in HYPOTHESES),
                4,
            )
        best_action = max(ev_map, key=lambda a: ev_map[a])
        return best_action, ev_map[best_action], ev_map


class ToolBudgetMDP:
    """Lightweight MDP choosing the highest net-value tool under remaining hop & time budgets."""

    @staticmethod
    def select_tool(
        *,
        remaining_hops: int,
        remaining_ms: float,
        has_files: bool = False,
        offline_only: bool = False,
        aspect_query: bool = False,
        local_hit_confidence: float = 0.0,
    ) -> str:
        if remaining_hops <= 0 or remaining_ms < 80.0:
            return "abstain"
        if has_files and local_hit_confidence >= 0.45:
            return "session_files"
        if local_hit_confidence >= 0.80:
            return "cache_local"
        if aspect_query:
            return "article_sections"

        candidates: dict[str, float] = {
            "cache_local": local_hit_confidence * 10.0 - 0.2,
            "deep_reason": 4.2 - 1.2 / max(1.0, remaining_ms / 250.0),
            "ask_user": 1.8,
        }
        if not offline_only and remaining_ms >= 600.0:
            candidates["wikipedia_live"] = 6.8 - 1.5 / max(1.0, remaining_ms / 600.0)
            candidates["wikidata"] = 5.8 - 1.0 / max(1.0, remaining_ms / 600.0)
        return max(candidates, key=lambda k: candidates[k])


@dataclass
class ScalarKalmanFilter:
    """1D scalar Kalman filter strictly for continuous telemetry (e.g., preferred word count)."""

    estimate: float = 180.0
    variance: float = 2500.0
    process_noise: float = 25.0
    measurement_noise: float = 400.0

    def update(self, measurement: float) -> tuple[float, float]:
        # Predict
        pred_var = self.variance + self.process_noise
        # Update
        gain = pred_var / (pred_var + self.measurement_noise)
        self.estimate = self.estimate + gain * (measurement - self.estimate)
        self.variance = (1.0 - gain) * pred_var
        return round(self.estimate, 2), round(self.variance ** 0.5, 2)
