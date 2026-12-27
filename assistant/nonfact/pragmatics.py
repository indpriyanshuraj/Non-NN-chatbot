"""Pragmatic layer: emotion/effort lexicon, sarcasm hedging, disproportion rules (§11.3)."""

from __future__ import annotations

import re
from dataclasses import dataclass

# Compact NRC/WordNet-Affect-style emotion & effort lexicon.
_POSITIVE_LEX = frozenset(
    {
        "great", "fantastic", "wonderful", "awesome", "brilliant", "love", "lovely",
        "perfect", "super", "happy", "glad", "amazing", "excellent", "nice", "yay",
        "fine", "good", "helpful", "smooth", "easy", "delightful", "cheerful", "relieved", "pleased",
    }
)
_NEGATIVE_LEX = frozenset(
    {
        "died", "dead", "broke", "break", "broken", "crashed", "crash", "dropped",
        "drops", "corrupted", "lost", "missed", "closed", "cancelled", "canceled",
        "stuck", "forgot", "ruin", "ruined", "spilled", "failed", "fail", "bug",
        "bugs", "error", "freezes", "freeze", "exhausted", "drained", "frustrating",
        "frustrated", "pouring", "rainstorm", "waiting", "waited", "wrestling",
        "debugging", "collapse", "collapsed", "nothing", "wrong", "late", "slow",
        "terrible", "awful", "worst", "hate", "annoying", "tired", "burnt", "sick",
        "annoyed", "painful", "wasted", "hopeless", "ridiculous", "unbearable", "mess",
        "glitched", "glitch", "hangs", "hung", "vanished", "wiped", "disappeared",
    }
)
_EFFORT_VERBS = frozenset(
    {
        "fix", "fixing", "fixed", "spent", "worked", "working", "built", "build",
        "building", "clean", "cleaned", "debugging", "debug", "waiting", "waited",
        "planning", "planned", "trying", "tried", "wrestling", "assembling",
        "fighting", "writing", "wrote", "setting", "configuring", "reinstalled",
        "rewrote", "refactored", "hunting", "chasing", "repaired", "rebuilt",
    }
)
_BREAK_VERBS = frozenset(
    {
        "break", "broke", "broken", "crash", "crashed", "ruin", "ruined", "died",
        "dead", "lost", "corrupted", "collapsed", "failed", "dropped", "closed",
        "cancelled", "canceled", "left", "spilled", "forgot", "freezes",
    }
)
_TIME_QTY_RE = re.compile(
    r"\b(?:one|two|three|four|five|six|ten|twenty|thirty|forty|fifty|all|\d+)\s*"
    r"(?:seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?|months?|years?|morning|afternoon|evening|night|week|day)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class PragmaticReading:
    cue: str  # "disproportion_effort", "sarcasm_hedge", "effort_frustration", "positive", "negative", "neutral"
    positive_hits: tuple[str, ...]
    negative_hits: tuple[str, ...]
    effort_hits: tuple[str, ...]
    break_hits: tuple[str, ...]
    quantity_hits: int
    confidence: float
    response: str


def analyze_pragmatics(text: str) -> PragmaticReading:
    words = re.findall(r"[a-z]+", text.casefold())
    wset = set(words)
    pos = tuple(sorted(wset & _POSITIVE_LEX))
    neg = tuple(sorted(wset & _NEGATIVE_LEX))
    eff = tuple(sorted(wset & _EFFORT_VERBS))
    brk = tuple(sorted(wset & _BREAK_VERBS))
    qty = len(_TIME_QTY_RE.findall(text))

    # Disproportion rule (build-plan §11.3): effort + break (+ quantities/time).
    if (qty >= 2 and (eff or brk)) or (eff and brk and qty >= 1):
        return PragmaticReading(
            cue="disproportion_effort",
            positive_hits=pos,
            negative_hits=neg,
            effort_hits=eff,
            break_hits=brk,
            quantity_hits=qty,
            confidence=0.84,
            response=(
                "That sounds like a frustrating disproportion between effort invested and how fast things went wrong. "
                "I noticed the effort/time cue alongside the failure — tell me what broke if you want help troubleshooting."
            ),
        )

    # Sarcasm cue: positive word juxtaposed with negative situation.
    if pos and neg:
        return PragmaticReading(
            cue="sarcasm_hedge",
            positive_hits=pos,
            negative_hits=neg,
            effort_hits=eff,
            break_hits=brk,
            quantity_hits=qty,
            confidence=0.78,
            response=(
                f"I noticed a positive word (`{pos[0]}`) paired with a negative situation (`{neg[0]}`), "
                "which can signal sarcasm. I am hedging rather than guessing the emotion — let me know if you want practical help."
            ),
        )

    if eff and neg:
        return PragmaticReading(
            cue="effort_frustration",
            positive_hits=pos,
            negative_hits=neg,
            effort_hits=eff,
            break_hits=brk,
            quantity_hits=qty,
            confidence=0.72,
            response=(
                f"That sounds draining (`{eff[0]}` + `{neg[0]}`). "
                "My pragmatic reading is limited to lexicon cues, so let me know if you want help looking up a fix."
            ),
        )

    if neg:
        return PragmaticReading(
            cue="negative",
            positive_hits=pos,
            negative_hits=neg,
            effort_hits=eff,
            break_hits=brk,
            quantity_hits=qty,
            confidence=0.55,
            response="I picked up a negative cue in your message, though I am hedging on intent. Tell me what you want to solve.",
        )

    if pos:
        return PragmaticReading(
            cue="positive",
            positive_hits=pos,
            negative_hits=neg,
            effort_hits=eff,
            break_hits=brk,
            quantity_hits=qty,
            confidence=0.55,
            response="Glad things sound positive — let me know if there is anything you want me to look up.",
        )

    return PragmaticReading(
        cue="neutral",
        positive_hits=(),
        negative_hits=(),
        effort_hits=(),
        break_hits=(),
        quantity_hits=qty,
        confidence=0.25,
        response="",
    )
