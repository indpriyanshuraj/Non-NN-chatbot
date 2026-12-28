"""Pragmatic layer: emotion/effort lexicon, sarcasm/irony detection, hyperbole & hedging (§11.3)."""

from __future__ import annotations

import re
from assistant.nlp.symbols import extract_symbols

from dataclasses import dataclass


# Expanded NRC/WordNet-Affect-style emotion & effort lexicon.
_POSITIVE_LEX = frozenset(
    {
        "great", "fantastic", "wonderful", "awesome", "brilliant", "love", "lovely",
        "perfect", "super", "happy", "glad", "amazing", "excellent", "nice", "yay",
        "fine", "good", "helpful", "smooth", "easy", "delightful", "cheerful", "relieved", "pleased",
        "genius", "thrilled", "joy", "marvelous", "splendid", "outstanding", "classic", "charming",
        "pleasant", "favorite", "favourite", "fun", "exciting", "lucky", "blessed",
    }
)
_NEGATIVE_LEX = frozenset(
    {
        "died", "dead", "broke", "break", "broken", "crashed", "crash", "dropped",
        "drops", "corrupted", "lost", "missed", "closed", "cancelled", "canceled",
        "stuck", "forgot", "ruin", "ruined", "spilled", "failed", "fail", "failing",
        "bug", "bugs", "error", "errors", "freezes", "freeze", "froze", "exhausted",
        "drained", "frustrating", "frustrated", "pouring", "rainstorm", "waiting",
        "waited", "wrestling", "debugging", "collapse", "collapsed", "nothing",
        "wrong", "late", "slow", "terrible", "awful", "worst", "hate", "annoying",
        "tired", "burnt", "sick", "annoyed", "painful", "wasted", "ridiculous",
        "unbearable", "glitched", "glitch", "hangs", "hung", "vanished", "disappeared",
        "deleted", "wiped", "timeout", "expired", "rejected", "offline", "flooded",
        "flat", "puncture", "traffic", "delay", "delayed", "outage", "disconnected",
        "overheated", "empty", "disaster", "nightmare", "mess", "chaos", "pain",
        "headache", "useless", "hopeless",
    }
)
_EFFORT_VERBS = frozenset(
    {
        "fix", "fixing", "fixed", "spent", "worked", "working", "built", "build",
        "building", "clean", "cleaned", "debugging", "debug", "waiting", "waited",
        "planning", "planned", "trying", "tried", "wrestling", "assembling",
        "fighting", "writing", "wrote", "setting", "configuring", "reinstalled",
        "rewrote", "refactored", "hunting", "chasing", "repaired", "rebuilt",
        "studying", "studied", "preparing", "prepared", "rewriting", "migrating",
        "pushing", "deploying", "uploading", "training", "tuning", "running", "retrying",
    }
)
_BREAK_VERBS = frozenset(
    {
        "break", "broke", "broken", "crash", "crashed", "ruin", "ruined", "died",
        "dead", "lost", "corrupted", "collapsed", "failed", "dropped", "closed",
        "cancelled", "canceled", "left", "spilled", "forgot", "freezes", "froze",
        "deleted", "wiped", "expired", "timed", "disconnected", "overheated",
    }
)
_TIME_QTY_RE = re.compile(
    r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten|twenty|thirty|forty|fifty|hundred|all|\d+)\s*"
    r"(?:seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?|months?|years?|morning|afternoon|evening|night|week|day)\b",
    re.IGNORECASE,
)
_SARCASM_PHRASE_RE = re.compile(
    r"\b(?:yeah[, ]+right|as if|thanks a lot(?: for)?|just what i needed|oh joy|oh sure|slow clap|"
    r"nothing says (?:fun|relaxing|great|easy) like|must be nice|who could have guessed|"
    r"shocking|surprised nobody|genius move|way to go|best (?:day|idea|decision) ever|"
    r"love it when|just love|totally not|couldn'?t be better|real helpful|great job breaking|"
    r"classic move|of course it (?:did|broke|crashed|failed)|plot twist|what a surprise|"
    r"well that went well|nailed it)\b",
    re.IGNORECASE,
)
_HYPERBOLE_RE = re.compile(
    r"\b(?:literally dying|takes forever|millionth time|thousand times|never works|always breaks|worst thing ever|end of the world)\b",
    re.IGNORECASE,
)
_NEG_CLAUSE_RE = re.compile(
    r"\b(?:nope|nah|wrong|not quite|that'?s not|doesn'?t work|didn'?t work|still broken|still wrong)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class PragmaticReading:
    cue: str
    positive_hits: tuple[str, ...]
    negative_hits: tuple[str, ...]
    effort_hits: tuple[str, ...]
    break_hits: tuple[str, ...]
    quantity_hits: int
    confidence: float
    response: str


def analyze_pragmatics(text: str) -> PragmaticReading:
    raw = text.strip()
    low = raw.casefold()
    words = re.findall(r"[a-z]+", low)
    wset = set(words)
    pos = tuple(sorted(wset & _POSITIVE_LEX))
    neg = tuple(sorted(wset & _NEGATIVE_LEX))
    eff = tuple(sorted(wset & _EFFORT_VERBS))
    brk = tuple(sorted(wset & _BREAK_VERBS))
    qty = len(_TIME_QTY_RE.findall(raw))
    phrase_hit = _SARCASM_PHRASE_RE.search(raw)
    hyper_hit = _HYPERBOLE_RE.search(raw)
    sym = extract_symbols(raw)
    emoji_irony = sym.reaction in {"sarcasm", "anger", "reject"}
    star_praise = bool(re.search(r"\b(?:5|five|10|ten)\s*(?:stars?|/5|/10)\b", low))

    # Emoji/emoticon irony: positive words or "5 stars" paired with 😡 / 🙄 / 👎 / 🙃.
    if emoji_irony and (pos or star_praise or sym.reaction == "sarcasm"):
        cue_em = next((e.char for e in sym.emojis if e.category in {"sarcasm", "anger", "reject"}), sym.reaction or "emoji")
        return PragmaticReading(
            cue="sarcasm_emoji",
            positive_hits=pos,
            negative_hits=neg,
            effort_hits=eff,
            break_hits=brk,
            quantity_hits=qty,
            confidence=0.88,
            response=(
                f"I noticed an irony/frustration cue (`{cue_em}`) alongside positive wording — "
                "it sounds like something actually fell short. Tell me what went wrong and I'll help fix or compare options."
            ),
        )

    # Disproportion rule (build-plan §11.3): effort + break (+ quantities/time).
    short_dur_hit = re.search(
        r"\blasts?\s+(?:only\s+|barely\s+)?(?:\d+|one|two|three|four|five|six|ten|a\s+few)\s+(?:seconds?|minutes?|mins?)\b.*\b(?:when|every\s+time|just\s+as|actually\s+need)\b",
        low,
    )
    if (qty >= 2 and (eff or brk)) or (eff and brk and qty >= 1) or short_dur_hit:
        return PragmaticReading(
            cue="disproportion_effort",
            positive_hits=pos,
            negative_hits=neg,
            effort_hits=eff,
            break_hits=brk,
            quantity_hits=qty,
            confidence=0.86,
            response=(
                "Ouch — that sounds like a frustrating disproportion between the effort/time invested "
                "and how quickly things broke. Tell me what failed if you want help troubleshooting it step by step."
            ),
        )

    if phrase_hit or (pos and neg):
        cue_detail = f"phrase `{phrase_hit.group(0)}`" if phrase_hit else f"`{pos[0]}` paired with `{neg[0]}`"
        return PragmaticReading(
            cue="sarcasm_hedge",
            positive_hits=pos,
            negative_hits=neg,
            effort_hits=eff,
            break_hits=brk,
            quantity_hits=qty,
            confidence=0.82 if phrase_hit else 0.78,
            response=(
                f"I picked up a likely sarcasm/irony cue ({cue_detail}). "
                "My classical rules hedge on tone rather than assuming emotion — if something went wrong, "
                "tell me the concrete issue and I will help debug or look up a solution."
            ),
        )

    if hyper_hit:
        return PragmaticReading(
            cue="hyperbole",
            positive_hits=pos,
            negative_hits=neg,
            effort_hits=eff,
            break_hits=brk,
            quantity_hits=qty,
            confidence=0.76,
            response=(
                f"Sounds exasperating (`{hyper_hit.group(0)}` reads like emphatic hyperbole rather than literal fact). "
                "Share what keeps failing or slowing down and we can tackle it directly."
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
            confidence=0.74,
            response=(
                f"That sounds draining (`{eff[0]}` + `{neg[0]}`). "
                "Tell me what broke or what you are trying to finish and I can help break it down."
            ),
        )

    if len(words) <= 6 and _NEG_CLAUSE_RE.match(low):
        return PragmaticReading(
            cue="disagreement",
            positive_hits=pos,
            negative_hits=neg,
            effort_hits=eff,
            break_hits=brk,
            quantity_hits=qty,
            confidence=0.78,
            response=(
                "Got it — looks like my previous answer missed the mark. "
                "Tell me what you wanted instead (or rephrase with the exact topic/numbers) and I will retry."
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
            confidence=0.58,
            response="I picked up a negative cue in your message, though I am hedging on tone. Tell me what you want to solve.",
        )

    if pos:
        return PragmaticReading(
            cue="positive",
            positive_hits=pos,
            negative_hits=neg,
            effort_hits=eff,
            break_hits=brk,
            quantity_hits=qty,
            confidence=0.58,
            response="Glad things sound positive — let me know what you would like to look up, write, or calculate next.",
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
