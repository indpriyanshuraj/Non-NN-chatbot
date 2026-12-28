"""Communicative NLG & stateful DraftArtifact revision engine (Reiter & Dale + classical DST).

Separates interpersonal speech acts (email, letter, SMS, invitation, notice) from
encyclopedic explanation genres (essay, article, report, speech) so an email about
"rain delay" communicates naturally instead of pasting a Wikipedia definition of rain.
Also supports `To`, `Cc`, `Bcc`, `Reply-To`, multi-recipient lists, continuation, and
targeted draft revisions persisted across turns in `DiscourseState.active_draft`.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass
from typing import Any

from assistant.nlp.length_control import cap_text_words
from assistant.types import DraftArtifact

_EMAIL_ADDR_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_SPLIT_RECIP_RE = re.compile(r"\s*(?:,|;|\band\b)\s*", re.IGNORECASE)

INTERPERSONAL_KINDS = frozenset(
    {"email", "formal_letter", "informal_letter", "message_sms", "invitation", "notice", "diary_entry"}
)

_SPEECH_ACT_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("leave", re.compile(r"\b(?:leave|absent|sick|unwell|fever|ill|day\s+off|cannot\s+attend|can'?t\s+come|miss\s+class|miss\s+work)\b", re.IGNORECASE)),
    ("apology", re.compile(r"\b(?:sorry|apolog(?:y|ize|ise)|regret|missed\s+deadline|late\s+reply|mistake)\b", re.IGNORECASE)),
    ("delay_update", re.compile(r"\b(?:delay(?:ed)?|postponed?|reschedul(?:e|ed)|late|stuck|disrupt(?:ion|ed)?|outage|blocked)\b", re.IGNORECASE)),
    ("invite", re.compile(r"\b(?:invit(?:e|ation|ing)|join\s+us|birthday|party|wedding|meetup|event|celebrat(?:e|ion))\b", re.IGNORECASE)),
    ("thank", re.compile(r"\b(?:thank(?:s|ing|\s+you)|grateful|appreciat(?:e|ion)|kindness|support)\b", re.IGNORECASE)),
    ("complaint", re.compile(r"\b(?:complaint|complain|broken|defective|issue|problem|refund|damaged|poor\s+service|leak|pothole)\b", re.IGNORECASE)),
    ("reminder", re.compile(r"\b(?:remind(?:er|ing|ed|s)?|don'?t\s+forget|due\s+date|upcoming|tomorrow|deadline\s+is)\b", re.IGNORECASE)),
    ("follow_up", re.compile(r"\b(?:follow[\s\-]?up|checking\s+in|any\s+update|status\s+update|waiting\s+for|reply\s+pending)\b", re.IGNORECASE)),
    ("congratulate", re.compile(r"\b(?:congrat(?:s|ulations?)|proud\s+of|promotion|won\b|passed|achievement)\b", re.IGNORECASE)),
    ("request", re.compile(r"\b(?:request|asking|permission|approve|approval|send\s+me|share|need\s+your|help\s+with|apply|application)\b", re.IGNORECASE)),
)


@dataclass
class DraftRevisionOp:
    op: str  # add_cc | remove_cc | set_cc | add_bcc | remove_bcc | set_bcc | add_to | set_to | set_subject | set_sender | set_reply_to | set_tone | include_part | exclude_part | append_paragraph | continue_draft | revise_length | regenerate_new
    values: list[str]
    raw_value: str = ""
    target_words: int = 0


def parse_recipient_list(raw: str) -> list[str]:
    """Parse single or comma/'and'-separated emails, names, or roles cleanly."""
    clean = (raw or "").strip(" .,;")
    if not clean:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for part in _SPLIT_RECIP_RE.split(clean):
        item = part.strip(" .,;<>'\"")
        if not item:
            continue
        em = _EMAIL_ADDR_RE.search(item)
        val = em.group(0) if em else (
            item.title() if item.islower() and "@" not in item and len(item.split()) <= 3 else item
        )
        key = val.casefold()
        if key not in seen:
            seen.add(key)
            out.append(val)
    return out


def extract_email_headers(raw_text: str) -> dict[str, Any]:
    """Extract `to`, `cc`, `bcc`, `reply_to`, `from`, `subject` robustly from natural phrasing."""
    stop_lookahead = r"(?=\s+(?:cc|bcc|to|from|subject|reply[\s\-]?to|about|on|for|regarding|with|without|no|in|tone|asking|requesting|inviting|thanking)\s*[:=]?|[;\n]|$)"
    out: dict[str, Any] = {"to": [], "cc": [], "bcc": [], "reply_to": "", "from": "", "subject": ""}

    m_to_colon = re.search(r"\bto\s*:\s*(.+?)(?=\s+(?:cc|bcc|from|subject|reply[\s\-]?to|about|regarding|with|without|tone)\s*:|[;\n]|$)", raw_text, re.IGNORECASE)
    if m_to_colon:
        out["to"] = parse_recipient_list(m_to_colon.group(1))
    else:
        m_to_nat = re.search(
            rf"\b(?:letter|email|mail|message|sms|whatsapp|invitation|note)\s+to\s+(?:my\s+|the\s+)?(.+?){stop_lookahead}",
            raw_text,
            re.IGNORECASE,
        )
        if m_to_nat:
            out["to"] = parse_recipient_list(m_to_nat.group(1))

    m_cc_pre = re.search(r"\b(?:add|put|include|copy)\s+([^,;\n]+?)\s+(?:in|to|on)\s+cc\b", raw_text, re.IGNORECASE)
    if m_cc_pre:
        out["cc"] = parse_recipient_list(m_cc_pre.group(1))
    else:
        m_cc = re.search(r"\bcc\s*[:=]?\s*(?!in\b|and\b|or\b)(.+?)(?=\s+(?:bcc|to|from|subject|reply[\s\-]?to|about|regarding|with|without|tone|in\s+\d+)\b|[;\n]|$)", raw_text, re.IGNORECASE)
        if m_cc and not re.search(r"\b(?:include|with|add)\s+(?:a\s+)?cc\s*$", m_cc.group(0), re.IGNORECASE):
            cand = m_cc.group(1).strip()
            if cand and cand.casefold() not in {"a", "field", "line", "section"}:
                out["cc"] = parse_recipient_list(cand)

    m_bcc_pre = re.search(r"\b(?:add|put|include|copy)\s+([^,;\n]+?)\s+(?:in|to|on)\s+bcc\b", raw_text, re.IGNORECASE)
    if m_bcc_pre:
        out["bcc"] = parse_recipient_list(m_bcc_pre.group(1))
    else:
        m_bcc = re.search(r"\bbcc\s*[:=]?\s*(?!in\b|and\b|or\b)(.+?)(?=\s+(?:cc|to|from|subject|reply[\s\-]?to|about|regarding|with|without|tone|in\s+\d+)\b|[;\n]|$)", raw_text, re.IGNORECASE)
        if m_bcc:
            cand = m_bcc.group(1).strip()
            if cand and cand.casefold() not in {"a", "field", "line", "section"}:
                out["bcc"] = parse_recipient_list(cand)

    m_rt = re.search(r"\breply[\s\-]?to\s*[:=]\s*([^\s,;\n]+)", raw_text, re.IGNORECASE)
    if m_rt:
        out["reply_to"] = m_rt.group(1).strip(" .,;")

    m_from = re.search(r"\bfrom\s*:\s*([^;\n]+?)(?=\s+(?:to|cc|bcc|subject|about|tone)\s*:|[;\n]|$)", raw_text, re.IGNORECASE)
    if m_from:
        out["from"] = m_from.group(1).strip(" .,;")

    m_subj = re.search(r"\bsubject\s*:\s*([^,;\n]+?)(?=\s+(?:to|cc|bcc|from|with|without|tone)\s*:|\s+(?:about|regarding)\s+|[,;\n]|$)", raw_text, re.IGNORECASE)
    if m_subj:
        out["subject"] = m_subj.group(1).strip(" .,;")

    # Linear-Chain CRF fallback (Phase B) when regex misses recipients on unusual phrasings.
    if (not out["to"] or not out["cc"] or not out["bcc"]) and re.search(r"@|\b(?:cc|bcc|email|mail|sms|message)\b", raw_text, re.IGNORECASE):
        try:
            from assistant.nlp.crf_slots import get_crf_slot_tagger

            for sp in get_crf_slot_tagger().extract_spans(raw_text):
                if sp.label == "RECIP" and not out["to"]:
                    out["to"].extend(parse_recipient_list(sp.text))
                elif sp.label == "CC" and not out["cc"]:
                    out["cc"].extend(parse_recipient_list(sp.text))
                elif sp.label == "BCC" and not out["bcc"]:
                    out["bcc"].extend(parse_recipient_list(sp.text))
        except Exception:
            pass
    return out


def detect_speech_act(raw_text: str, kind: str, topic: str) -> str:
    """Identify the communicative purpose (Speech Act) instead of assuming 'explain topic'."""
    if kind == "invitation":
        return "invite"
    if kind == "diary_entry":
        return "reflect"
    combined = f"{raw_text} {topic}"
    for goal, pat in _SPEECH_ACT_RULES:
        if pat.search(combined):
            return goal
    return "general_update"


def clean_interpersonal_topic(topic: str) -> str:
    """Strip redundant speech-act verbs ('reminding for pending KYC' -> 'pending KYC')."""
    t = topic.strip(" .,;:")
    t = re.sub(
        r"^(?:reminding|reminder|asking|requesting|thanking|apologizing|apologising|"
        r"informing|updating|following\s+up|inviting|complaining)\s+(?:you\s+)?(?:for|about|of|on|regarding)\s+",
        "",
        t,
        flags=re.IGNORECASE,
    ).strip(" .,;:")
    return t or topic.strip(" .,;:")


def _format_email_greeting(to_label: str) -> str:
    if "@" not in to_label:
        return to_label.strip(" .,")
    local = to_label.split("@", 1)[0].strip(" ._-+")
    local = re.sub(r"[._\-+]+", " ", local).strip()
    return local.title() if local else "there"


def build_contextual_subject(topic: str, goal: str) -> str:
    t = clean_interpersonal_topic(topic)
    t_cap = (t[:1].upper() + t[1:]) if t else "Quick Update"
    prefix_map = {
        "leave": f"Leave Request — {t_cap}",
        "apology": f"Apologies Regarding {t_cap}",
        "delay_update": f"Schedule Update: {t_cap}",
        "invite": f"Invitation: {t_cap}",
        "thank": f"Thank You — {t_cap}",
        "complaint": f"Concern Regarding {t_cap}",
        "reminder": f"Reminder: {t_cap}",
        "follow_up": f"Follow-Up: {t_cap}",
        "congratulate": f"Congratulations on {t_cap}!",
        "request": f"Request Regarding {t_cap}",
    }
    return prefix_map.get(goal, f"Update on {t_cap}")


def compose_interpersonal_body(
    *,
    kind: str,
    topic: str,
    goal: str,
    tone: str,
    to_label: str,
    includes: set[str],
    rng: random.Random,
) -> list[str]:
    """Generate pragmatic, situation-aware paragraphs without Wikipedia definition dumps."""
    t_low = clean_interpersonal_topic(topic).rstrip(".") or "this matter"
    if goal == "leave":
        t_low = re.sub(r"^(?:leave|absent)\s+(?:due\s+to|because\s+of|for|on)\s+", "", t_low, flags=re.IGNORECASE).strip() or t_low
    elif goal == "delay_update":
        t_low = re.sub(r"^(?:delay|postponement)\s+(?:due\s+to|because\s+of|for)\s+", "", t_low, flags=re.IGNORECASE).strip() or t_low
    formal = tone in {"formal", "academic", "professional", "urgent"} or kind in {"formal_letter", "notice"}

    if kind == "message_sms":
        sms_map = {
            "leave": f"Hi {to_label}, I won't be able to make it because of {t_low}. I'll catch up as soon as I'm back.",
            "delay_update": f"Hey {to_label}, quick heads-up — things are running slightly behind due to {t_low}. I'll keep you posted.",
            "apology": f"Hi {to_label}, sorry about {t_low}. I'm sorting it out now and will update you shortly.",
            "invite": f"Hey {to_label}! Would love for you to join us for {t_low}. Let me know if you can make it!",
            "thank": f"Hi {to_label}, thank you so much for your help with {t_low} — I really appreciate it!",
            "reminder": f"Hi {to_label}, just a quick reminder about {t_low}. Ping me if anything changed.",
            "follow_up": f"Hey {to_label}, checking in on {t_low} — any update when you get a minute?",
            "congratulate": f"Huge congrats on {t_low}, {to_label}! So well deserved!",
            "request": f"Hi {to_label}, could you please help me with {t_low} when you have a moment?",
            "complaint": f"Hi {to_label}, flagging a quick issue with {t_low} — could we get this looked into soon?",
        }
        return [sms_map.get(goal, f"Hi {to_label}, quick note regarding {t_low}. Let me know a good time to connect.")]

    if kind == "diary_entry":
        openers = [
            f"Today kept circling back to **{t_low}**, and writing it down makes it easier to sort out what I actually felt.",
            f"Looking back over the day, **{t_low}** changed the whole pace of things more than I expected.",
        ]
        mids = [
            f"At first I reacted quickly to how {t_low} unfolded, though stepping back for a quiet hour helped me see it clearly.",
            f"Little moments around {t_low} stayed in my mind—what worked, what felt rushed, and what I would handle differently next time.",
        ]
        closes = [
            "Tomorrow I want to move steadily instead of stressing over every detail at once.",
            "Closing the notebook tonight feeling a bit lighter and ready for a fresh start.",
        ]
        return [rng.choice(openers), rng.choice(mids), rng.choice(closes)]

    # Email, formal_letter, informal_letter, invitation, notice
    goal_blocks: dict[str, tuple[list[str], list[str]]] = {
        "leave": (
            [
                f"I am writing to request leave due to **{t_low}**, which prevents me from attending as scheduled.",
                f"I wanted to let you know early that I will need to step away because of **{t_low}**.",
            ],
            [
                "I will ensure pending items are handed over clearly and catch up on anything missed upon returning.",
                "Please let me know if you need any interim updates or documentation before then.",
            ],
        ),
        "delay_update": (
            [
                f"I am reaching out to share a brief schedule update: our timeline is temporarily affected by **{t_low}**.",
                f"Due to **{t_low}**, there may be a short delay in completing the next milestone as originally planned.",
            ],
            [
                "Work is still moving where possible, and I will share a revised ETA as soon as conditions clear.",
                "Thank you for your patience while we adjust the schedule safely.",
            ],
        ),
        "apology": (
            [
                f"I sincerely apologize for the inconvenience caused by **{t_low}**." if formal else f"I'm really sorry about **{t_low}**.",
            ],
            [
                "I am taking concrete steps to resolve it promptly and prevent the same issue from happening again.",
                "Please let me know if there is anything else I can do to make this right.",
            ],
        ),
        "request": (
            [
                f"I am writing to formally request your support and review regarding **{t_low}**." if formal else f"I wanted to reach out and ask for your help with **{t_low}**.",
            ],
            [
                "If approved or convenient, please confirm the preferred next step and any details you need from my side.",
                "Sharing your availability or feedback would help keep everything moving smoothly.",
            ],
        ),
        "invite": (
            [
                f"You are warmly invited to join us for **{t_low}** — it would mean a lot to have you there.",
            ],
            [
                "Please RSVP when convenient so we can finalize seating, timing, and arrangements comfortably.",
            ],
        ),
        "thank": (
            [
                f"I wanted to send a heartfelt thank-you for your help and thoughtfulness with **{t_low}**.",
            ],
            [
                "Your support made a genuine difference, and I truly appreciate the time you took.",
            ],
        ),
        "complaint": (
            [
                f"I am writing to raise a formal concern regarding **{t_low}**, which needs timely attention." if formal else f"I wanted to flag an ongoing issue regarding **{t_low}**.",
            ],
            [
                "Could you please look into this and confirm what corrective action and timeframe we can expect?",
            ],
        ),
        "reminder": (
            [
                f"This is a friendly reminder regarding **{t_low}** coming up soon.",
            ],
            [
                "Please review the details ahead of time and reply if anything needs adjustment.",
            ],
        ),
        "follow_up": (
            [
                f"I am following up on **{t_low}** to check on current status and next steps.",
            ],
            [
                "Whenever you have a moment, a brief update would be very helpful so we can plan accordingly.",
            ],
        ),
        "congratulate": (
            [
                f"Warmest congratulations on **{t_low}**! It is great to see your hard work pay off.",
            ],
            [
                "Wishing you continued momentum and success in everything ahead.",
            ],
        ),
        "general_update": (
            [
                f"I am writing to share a quick update and coordinate next steps regarding **{t_low}**." if formal else f"Just checking in to share a quick update on **{t_low}**.",
            ],
            [
                "Please share your thoughts or confirm how you would like to proceed when convenient.",
            ],
        ),
    }
    first_pool, second_pool = goal_blocks.get(goal, goal_blocks["general_update"])
    paras = [rng.choice(first_pool), rng.choice(second_pool)]
    if "bullet points" in includes or "examples" in includes:
        paras.append(
            "\n".join(
                [
                    f"- **Context:** brief impact of {t_low} on current plans",
                    "- **Action needed:** confirm preferred next step or approval",
                    "- **Timing:** share any schedule change or target date",
                ]
            )
        )
    if "deadline" in includes:
        paras.append("Please reply *before the deadline* so we can lock in the plan on time.")
    return paras


def render_draft(draft: DraftArtifact) -> str:
    """Render a `DraftArtifact` into crisp, properly headed Markdown."""
    parts: list[str] = []
    exc = set(draft.excludes)
    inc = set(draft.includes)
    to_label = ", ".join(draft.to) if draft.to else (
        "The Principal" if draft.kind == "formal_letter" else ("Team" if draft.kind == "email" else "Friend")
    )

    if draft.kind == "email":
        if draft.to and "header" not in exc:
            parts.append(f"**To:** {', '.join(draft.to)}")
        if draft.cc and "cc" not in exc:
            parts.append(f"**Cc:** {', '.join(draft.cc)}")
        elif "cc" in inc and "cc" not in exc:
            parts.append("**Cc:** [Recipient email]")
        if draft.bcc and "bcc" not in exc:
            parts.append(f"**Bcc:** {', '.join(draft.bcc)}")
        if draft.reply_to and "header" not in exc:
            parts.append(f"**Reply-To:** {draft.reply_to}")
        if "subject" not in exc:
            parts.append(f"**Subject:** {draft.subject}")
        if "date" in inc and "date" not in exc:
            parts.append(f"**Date:** {draft.date}")
        if "salutation" not in exc:
            greet = _format_email_greeting(to_label)
            parts.append(f"Dear {greet},")
        parts.extend(draft.body_paragraphs)
        if "signature" not in exc:
            close = "Best regards," if draft.tone in {"formal", "professional", "urgent", "clear"} else "Warmly,"
            parts.append(f"{close}\n{draft.sender}")
        if "ps" in inc and "ps" not in exc:
            parts.append(f"*P.S.* Feel free to forward this note if anyone else should review **{draft.topic}**.")
    elif draft.kind == "formal_letter":
        if "address" not in exc:
            parts.append("[Sender's Address]\n[City, PIN]")
        if "date" not in exc:
            parts.append(f"**Date:** {draft.date}")
        parts.append(f"**To:**\n{to_label}\n[Organization / Institution]")
        if draft.cc:
            parts.append(f"**Cc:** {', '.join(draft.cc)}")
        if "subject" not in exc:
            parts.append(f"**Subject:** {draft.subject}")
        if "salutation" not in exc:
            parts.append("Respected Sir/Madam,")
        parts.extend(draft.body_paragraphs)
        if "signature" not in exc:
            parts.append(f"Yours sincerely,\n{draft.sender}")
    elif draft.kind == "informal_letter":
        if "address" not in exc:
            parts.append("[Your Area]\n[Your City]")
        if "date" not in exc:
            parts.append(f"**Date:** {draft.date}")
        if "salutation" not in exc:
            parts.append(f"Dear {to_label},")
        parts.extend(draft.body_paragraphs)
        if "signature" not in exc:
            parts.append(f"Warmly,\n{draft.sender}")
        if "ps" in inc and "ps" not in exc:
            parts.append("*P.S.* Give my regards to everyone at home!")
    elif draft.kind == "message_sms":
        parts.extend(draft.body_paragraphs)
        if "signature" not in exc and draft.sender and draft.sender != "Your Name":
            parts[-1] = f"{parts[-1]} — {draft.sender}"
    elif draft.kind == "diary_entry":
        if "date" not in exc:
            parts.append(f"**Date:** {draft.date}")
        if "salutation" not in exc:
            parts.append("Dear Diary,")
        parts.extend(draft.body_paragraphs)
        if "signature" not in exc:
            parts.append(f"— {draft.sender}")
    elif draft.kind == "notice":
        parts.append("**NOTICE**")
        if "date" not in exc:
            parts.append(f"**Date:** {draft.date}")
        if "title" not in exc:
            parts.append(f"**{draft.subject.upper()}**")
        parts.extend(draft.body_paragraphs)
        if "signature" not in exc:
            parts.append(f"{draft.sender}\n[Designation]")
    elif draft.kind == "invitation":
        if "title" not in exc:
            parts.append(f"**Invitation: {draft.subject}**")
        if "date" not in exc:
            parts.append(f"**Date:** {draft.date} | **Time:** [Time] | **Venue:** [Venue]")
        parts.extend(draft.body_paragraphs)
        if "signature" not in exc:
            parts.append(f"Warm regards,\n{draft.sender}")
    else:
        if "title" not in exc:
            parts.append(f"### {draft.kind.replace('_', ' ').title()}: {draft.subject}")
        parts.extend(draft.body_paragraphs)

    return "\n\n".join(p.strip() for p in parts if p.strip())


def detect_draft_revision(text: str, draft: DraftArtifact | None) -> DraftRevisionOp | None:
    """Detect modification/continuation turns targeting an active persisted `DraftArtifact`."""
    if draft is None:
        return None
    raw = (text or "").strip()
    if not raw:
        return None
    low = raw.casefold()

    # 1. Explicit fresh regeneration
    if re.search(r"\b(?:write|generate|draft|make|start)\s+(?:a\s+)?(?:new|fresh|different|another)\s+(?:one|version|draft|email|letter|essay|message|story)|^start\s+over\b|^regenerate\b", low):
        return DraftRevisionOp(op="regenerate_new", values=[])

    # 2. Header mutations: Cc, Bcc, To, Reply-To, Subject, Sender
    m_rm_cc = re.match(r"^\s*(?:remove|delete|drop)\s+cc(?:\s+(.+))?$", raw, re.IGNORECASE)
    if m_rm_cc:
        return DraftRevisionOp(op="remove_cc", values=parse_recipient_list(m_rm_cc.group(1) or ""))
    m_add_cc = re.match(r"^\s*(?:add|put|include|copy)\s+(.+?)\s+(?:in|to|on)\s+cc$|^\s*(?:also\s+cc|cc)\s*[:=]?\s+(.+)$", raw, re.IGNORECASE)
    if m_add_cc:
        val = (m_add_cc.group(1) or m_add_cc.group(2) or "").strip()
        if val and re.search(r"@|[A-Za-z]{2,}", val) and val.casefold() not in {"a", "field", "cc"}:
            return DraftRevisionOp(op="add_cc", values=parse_recipient_list(val))

    m_rm_bcc = re.match(r"^\s*(?:remove|delete|drop)\s+bcc(?:\s+(.+))?$", raw, re.IGNORECASE)
    if m_rm_bcc:
        return DraftRevisionOp(op="remove_bcc", values=parse_recipient_list(m_rm_bcc.group(1) or ""))
    m_add_bcc = re.match(r"^\s*(?:add|put|include)\s+(.+?)\s+(?:in|to|on)\s+bcc$|^\s*(?:also\s+bcc|bcc)\s*[:=]?\s+(.+)$", raw, re.IGNORECASE)
    if m_add_bcc:
        val = (m_add_bcc.group(1) or m_add_bcc.group(2) or "").strip()
        if val:
            return DraftRevisionOp(op="add_bcc", values=parse_recipient_list(val))

    m_set_to = re.match(r"^\s*(?:change|set|update)\s+(?:the\s+)?(?:to|recipient)\s+(?:to\s+)?(.+)$", raw, re.IGNORECASE)
    if m_set_to:
        return DraftRevisionOp(op="set_to", values=parse_recipient_list(m_set_to.group(1)))
    m_add_to = re.match(r"^\s*(?:add|include)\s+(.+?)\s+to\s+(?:the\s+)?recipients?$|^\s*also\s+send\s+to\s+(.+)$", raw, re.IGNORECASE)
    if m_add_to:
        val = (m_add_to.group(1) or m_add_to.group(2) or "").strip()
        return DraftRevisionOp(op="add_to", values=parse_recipient_list(val))

    m_subj = re.match(r"^\s*(?:change|set|update)\s+(?:the\s+)?subject\s+(?:to\s+|[:=]\s*)(.+)$", raw, re.IGNORECASE)
    if m_subj:
        return DraftRevisionOp(op="set_subject", values=[], raw_value=m_subj.group(1).strip(" .\"'"))

    m_snd = re.match(r"^\s*(?:change|set|update)\s+(?:the\s+)?(?:sender|from|signature|name)\s+(?:to\s+|[:=]\s*)(.+)$", raw, re.IGNORECASE)
    if m_snd:
        return DraftRevisionOp(op="set_sender", values=[], raw_value=m_snd.group(1).strip(" .\"'"))

    m_rt = re.match(r"^\s*(?:set|add)\s+reply[\s\-]?to\s+(?:to\s+|[:=]\s*)?(\S+)$", raw, re.IGNORECASE)
    if m_rt:
        return DraftRevisionOp(op="set_reply_to", values=[], raw_value=m_rt.group(1).strip(" ."))

    # 3. Tone tweak
    m_tone = re.match(r"^\s*(?:make\s+it|change\s+tone\s+to|rewrite\s+(?:it\s+)?(?:more\s+|in\s+a\s+)?)\s*(formal|informal|friendly|polite|persuasive|urgent|apologetic|professional|warm)\b", raw, re.IGNORECASE)
    if m_tone:
        return DraftRevisionOp(op="set_tone", values=[], raw_value=m_tone.group(1).casefold())

    # 4. Include / exclude structural parts
    m_exc = re.match(r"^\s*(?:remove|omit|skip|drop|without)\s+(?:the\s+)?(ps|p\.s\.|subject|date|address|signature|salutation|greeting|bullet points|bullets)\s*[.!]*$", raw, re.IGNORECASE)
    if m_exc:
        part = m_exc.group(1).casefold().replace("p.s.", "ps").replace("greeting", "salutation").replace("bullets", "bullet points")
        return DraftRevisionOp(op="exclude_part", values=[part])
    m_inc = re.match(r"^\s*(?:add|include)\s+(?:a\s+|the\s+)?(ps|p\.s\.|deadline|bullet points|bullets|date|subject|cc)\s*[.!]*$", raw, re.IGNORECASE)
    if m_inc:
        part = m_inc.group(1).casefold().replace("p.s.", "ps").replace("bullets", "bullet points")
        return DraftRevisionOp(op="include_part", values=[part])

    # 5. Append custom paragraph / detail
    m_app = re.match(
        r"^\s*(?:add\s+(?:a\s+)?(?:paragraph|line|sentence|note|point)\s+(?:about|saying|that|mentioning)\s+|mention\s+(?:that\s+)?|also\s+(?:mention|add|say)\s+(?:that\s+)?)(.+)$",
        raw,
        re.IGNORECASE,
    )
    if m_app:
        detail = m_app.group(1).strip().rstrip(".")
        return DraftRevisionOp(op="append_paragraph", values=[], raw_value=detail)

    # 6. Continue / expand active draft
    if re.match(r"^\s*(?:continue|keep\s+going|go\s+on|extend|expand)(?:\s+(?:the\s+|this\s+)?(?:email|letter|draft|essay|message|writing|it))?\s*[.!]*$", raw, re.IGNORECASE):
        return DraftRevisionOp(op="continue_draft", values=[])

    # 7. Length adjustment
    m_len = re.search(r"\b(?:make\s+it|trim\s+to|shorten\s+to|expand\s+to)\s+(?:about\s+|under\s+)?(\d+)\s+words?\b", low)
    if m_len:
        return DraftRevisionOp(op="revise_length", values=[], target_words=int(m_len.group(1)))
    if re.match(r"^\s*(?:make\s+it\s+(?:shorter|brief|concise)|shorten\s+it)\s*[.!]*$", raw, re.IGNORECASE):
        return DraftRevisionOp(op="revise_length", values=[], target_words=70)

    # 8. Multi-draft inspection, diffing & version restore ("list drafts", "diff drafts", "restore draft v1")
    if re.match(r"^\s*(?:list|show)\s+(?:all\s+)?(?:my\s+)?drafts?\s*[?.!]*$", raw, re.IGNORECASE):
        return DraftRevisionOp(op="list_drafts", values=[])
    m_diff = re.match(
        r"^\s*(?:diff|compare)\s+(?:drafts?|versions?)(?:\s+(v\d+)\s+(?:and|vs\.?|with)\s+(v\d+))?\s*[?.!]*$",
        raw,
        re.IGNORECASE,
    )
    if m_diff:
        vals = [g.lower() for g in m_diff.groups() if g]
        return DraftRevisionOp(op="diff_drafts", values=vals)
    m_rest = re.match(
        r"^\s*(?:restore|switch\s+to|revert\s+to)\s+(?:the\s+)?(?:(previous|last)\s+draft|draft\s+(v\d+))\s*[?.!]*$",
        raw,
        re.IGNORECASE,
    )
    if m_rest:
        ver = "" if m_rest.group(1) else m_rest.group(2).lower()
        return DraftRevisionOp(op="restore_draft", values=[ver] if ver else [])

    return None


def apply_draft_revision(draft: DraftArtifact, op: DraftRevisionOp) -> tuple[DraftArtifact, str]:
    """Apply a deterministic DST revision operator and return `(updated_draft, note)`."""
    updated = DraftArtifact.from_dict(draft.to_dict())
    updated.version += 1
    note = f"updated draft v{updated.version}"

    if op.op == "add_cc":
        existing = {x.casefold() for x in updated.cc}
        updated.cc.extend(x for x in op.values if x.casefold() not in existing)
        if "cc" in updated.excludes:
            updated.excludes.remove("cc")
        note = f"added Cc: {', '.join(op.values)}"
    elif op.op == "remove_cc":
        if not op.values:
            updated.cc = []
            note = "cleared Cc"
        else:
            rm = {x.casefold() for x in op.values}
            updated.cc = [x for x in updated.cc if x.casefold() not in rm]
            note = f"removed from Cc: {', '.join(op.values)}"
    elif op.op == "add_bcc":
        existing = {x.casefold() for x in updated.bcc}
        updated.bcc.extend(x for x in op.values if x.casefold() not in existing)
        if "bcc" in updated.excludes:
            updated.excludes.remove("bcc")
        note = f"added Bcc: {', '.join(op.values)}"
    elif op.op == "remove_bcc":
        if not op.values:
            updated.bcc = []
            note = "cleared Bcc"
        else:
            rm = {x.casefold() for x in op.values}
            updated.bcc = [x for x in updated.bcc if x.casefold() not in rm]
            note = f"removed from Bcc: {', '.join(op.values)}"
    elif op.op == "set_to":
        updated.to = list(op.values)
        note = f"updated To: {', '.join(op.values)}"
    elif op.op == "add_to":
        existing = {x.casefold() for x in updated.to}
        updated.to.extend(x for x in op.values if x.casefold() not in existing)
        note = f"added recipient(s): {', '.join(op.values)}"
    elif op.op == "set_subject":
        updated.subject = op.raw_value
        note = f"updated subject to `{op.raw_value}`"
    elif op.op == "set_sender":
        updated.sender = op.raw_value
        note = f"updated sender to `{op.raw_value}`"
    elif op.op == "set_reply_to":
        updated.reply_to = op.raw_value
        note = f"set Reply-To to `{op.raw_value}`"
    elif op.op == "set_tone":
        updated.tone = op.raw_value
        note = f"shifted tone to `{op.raw_value}`"
    elif op.op == "exclude_part":
        for p in op.values:
            if p not in updated.excludes:
                updated.excludes.append(p)
            if p in updated.includes:
                updated.includes.remove(p)
        note = f"removed {', '.join(op.values)}"
    elif op.op == "include_part":
        for p in op.values:
            if p not in updated.includes:
                updated.includes.append(p)
            if p in updated.excludes:
                updated.excludes.remove(p)
            if p == "deadline":
                updated.body_paragraphs.append("Please respond before the deadline so we can finalize things promptly.")
            elif p == "bullet points":
                updated.body_paragraphs.append(
                    f"- **Status:** update regarding {updated.topic}\n- **Action:** confirm next step\n- **Timeline:** share any date adjustment"
                )
        note = f"added {', '.join(op.values)}"
    elif op.op == "append_paragraph":
        sent = op.raw_value[:1].upper() + op.raw_value[1:]
        if not sent.endswith((".", "!", "?")):
            sent += "."
        updated.body_paragraphs.append(sent)
        note = "added your new paragraph"
    elif op.op == "continue_draft":
        additions = [
            f"To keep everything transparent around **{updated.topic}**, please feel free to share any constraints or questions right away.",
            "If an updated date, quick call, or revised checklist would help, just let me know and we can align immediately.",
            f"I appreciate your time in looking over this note regarding **{updated.topic}** and will send a follow-up once the next step is confirmed.",
        ]
        unused = [a for a in additions if a not in updated.body_paragraphs]
        if unused:
            updated.body_paragraphs.append(unused[0])
        note = "continued the draft"
    elif op.op == "revise_length" and op.target_words > 0:
        joined = "\n\n".join(updated.body_paragraphs)
        capped = cap_text_words(joined, max(18, op.target_words), hard=True)
        updated.body_paragraphs = [p.strip() for p in capped.split("\n\n") if p.strip()]
        note = f"adjusted body length toward ~{op.target_words} words"

    return updated, note
