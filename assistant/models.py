"""Selectable classical (non-neural) server reasoning profiles for UI & CLI model selection.

Every option is strictly non-neural and runs on the local Python server, toggling real
pipeline behavior (LM fluency ranking, online search-again, maths step verbosity,
verification strictness, or strict offline-only mode).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ModelProfile:
    id: str
    name: str
    short: str
    description: str
    use_lm: bool = True
    search_again: bool = True
    force_math_steps: bool = False
    strict_verify: bool = False
    offline_only: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "short": self.short,
            "description": self.description,
            "use_lm": self.use_lm,
            "search_again": self.search_again,
            "force_math_steps": self.force_math_steps,
            "strict_verify": self.strict_verify,
            "offline_only": self.offline_only,
        }


DEFAULT_MODEL_ID = "auto"

MODEL_PROFILES: tuple[ModelProfile, ...] = (
    ModelProfile(
        id="auto",
        name="Auto (Full Classical)",
        short="Auto",
        description="Full 9-stage pipeline with PPM-D + Kneser-Ney + PPMI+SVD, CMUdict, Safe AST/SymPy, and live online adapters.",
    ),
    ModelProfile(
        id="creative-lm",
        name="Creative Storyteller (LM-Ranked)",
        short="Creative",
        description="Prioritizes PPM-D & Kneser-Ney fluency ranking, 6 story archetypes, anti-repetition memory, and secondary Wikipedia subtopic searches.",
        use_lm=True,
        search_again=True,
    ),
    ModelProfile(
        id="maths-tutor",
        name="Maths Tutor (Step-by-Step)",
        short="Maths",
        description="Shows step-by-step ICSE Class 3 & Safe AST working (column, distributive, long division, LCM, cross-multiply, unitary, check).",
        force_math_steps=True,
    ),
    ModelProfile(
        id="strict-verified",
        name="Strict Verified (High Precision)",
        short="Strict",
        description="Prefers exact cited facts and stricter verification gating; avoids speculative expansion.",
        strict_verify=True,
    ),
    ModelProfile(
        id="fast-classical",
        name="Fast Classical (Minimal)",
        short="Fast",
        description="Low-latency rules, FTS5, and Safe AST maths without LM rescoring or secondary web searches.",
        use_lm=False,
        search_again=False,
    ),
    ModelProfile(
        id="offline-only",
        name="Offline Local Only",
        short="Offline",
        description="Uses local cache, FTS5, classical models, maths, and tools only — zero outbound HTTP calls.",
        offline_only=True,
        search_again=False,
    ),
)

_BY_ID: dict[str, ModelProfile] = {m.id: m for m in MODEL_PROFILES}


def resolve_model_profile(model_id: str | None) -> ModelProfile:
    key = str(model_id or DEFAULT_MODEL_ID).strip().casefold()
    return _BY_ID.get(key, _BY_ID[DEFAULT_MODEL_ID])


def list_model_profiles() -> dict[str, Any]:
    return {
        "default": DEFAULT_MODEL_ID,
        "models": [m.to_dict() for m in MODEL_PROFILES],
    }
