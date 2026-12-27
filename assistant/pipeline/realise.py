"""Stage 8: Realisation baseline with opener/closer rotation (build-plan §8.9, §11.1)."""

from __future__ import annotations

from assistant.pipeline.verify import VerificationResult
from assistant.types import LanguageInfo, SessionState

_GREETINGS = (
    "Hello. The base assistant daemon is running — ask me the time or date, share your name, or inspect the live pipeline trace.",
    "Hi again. Base infrastructure is up and tracking this session; external API adapters arrive in Milestone 1.",
    "Hey there. Everything local is ready — try a memory turn (e.g. \"my name is ...\") or test language/script detection.",
)
_THANKS = (
    "You are welcome.",
    "Glad to help.",
    "Happy to help with what is wired so far.",
)
_GOODBYES = (
    "Goodbye. Your session stays in the local SQLite store until cleared.",
    "See you later.",
)


def realise(
    verification: VerificationResult,
    lang: LanguageInfo,
    session: SessionState,
) -> str:
    primary = verification.primary
    if primary is None or not isinstance(primary.value, dict):
        return "I could not produce a verified answer for that request."

    data = primary.value
    kind = data.get("kind", "unknown")

    if kind == "empty":
        return "Please type a question or message — I cannot answer an empty input."
    if kind == "too_long":
        wc = data.get("word_count", 0)
        return (
            f"Your message is {wc} words long (over the 500-word threshold). "
            "TextRank summarisation arrives in Milestone 2; for now, please shorten it to one question."
        )
    if kind == "unsupported_language":
        return (
            f"I detected `{data.get('language', 'und')}` ({data.get('script', 'Unknown')} script), "
            "which is not supported yet. Your original text was preserved without translation. "
            "If you can ask in English, I can process it with the English pipeline."
        )
    if kind == "ambiguous":
        return (
            "That reference is ambiguous because there is no recent entity in this session. "
            "Which item or topic did you mean?"
        )
    if kind == "greeting":
        idx = session.turn_count % len(_GREETINGS)
        note = ""
        if lang.romanized:
            note = f" (Detected romanized `{lang.language}` in Latin script.)"
        elif lang.mixed:
            note = " (Detected mixed-language input.)"
        return _GREETINGS[idx] + note
    if kind == "who_are_you":
        return (
            "I am a classical-NLP assistant running locally in Termux with no neural networks or LLMs. "
            "Right now the base infrastructure (9-stage trace, SQLite cache/session store, streaming HTTP daemon, and web UI) is active. "
            "Online lookup, verification, maths, and language layers are queued in `ROADMAP.md`."
        )
    if kind == "thanks":
        return _THANKS[session.turn_count % len(_THANKS)]
    if kind == "goodbye":
        return _GOODBYES[session.turn_count % len(_GOODBYES)]
    if kind == "repair":
        return "Understood — I cleared the previous intent. Please restate what you want to check."
    if kind == "profile_set":
        return f"Saved explicitly in your session profile: **{data['key']}** = `{data['value']}`."
    if kind == "memory_who_am_i":
        name = data.get("name")
        if name:
            return f"From your session profile, you told me your name is **{name}**."
        return "You have not told me your name in this session yet. I only store profile facts you state explicitly."
    if kind == "memory_profile_dump":
        profile = data.get("profile") or {}
        if not profile:
            return "I have no explicit profile facts stored for this session yet."
        parts = [f"**{k}**: {v}" for k, v in sorted(profile.items())]
        return "Here is what you explicitly told me this session:\n" + "\n".join(f"- {p}" for p in parts)
    if kind == "memory_history":
        turns = data.get("turns") or []
        if not turns:
            return "There are no earlier turns in this session yet."
        lines = [f"- **{t['role']}**: {t['text'][:120]}" for t in turns]
        return "Recent turns from this session (TextRank summary arrives in Milestone 2):\n" + "\n".join(lines)
    if kind == "local_time":
        return f"The local device time is **{data['formatted']}**."
    if kind == "local_date":
        return f"Today's local date is **{data['formatted']}** (`{data['iso']}`)."
    if kind == "not_wired":
        milestone = data.get("milestone", "a later milestone")
        src = data.get("source", "adapter")
        return (
            f"I recognised this as `{data.get('intent')}` and planned source `{src}`, "
            f"but that adapter is not wired yet — it is scheduled in **{milestone}**. "
            "I will not guess or fabricate an answer."
        )

    return (
        "I am not sure how to handle that yet. "
        "Try asking for the local time/date, telling me your name, saying hello, or checking the pipeline trace for how your input was classified."
    )
