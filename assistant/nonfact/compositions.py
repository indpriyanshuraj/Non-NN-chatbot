"""Topic-grounded Composition Studio with customizable formats, parts, tone, and length.

Supports:
- formal_letter, informal_letter, letter
- email
- descriptive_essay, narrative_essay, argumentative_essay, essay
- diary_entry (also catches "dairy writing" typo)
- message_sms (SMS / WhatsApp / short message)
- speech, notice, article, report, invitation

Searches Wikipedia first when online (for non-empty topics) so essays, emails,
letters, speeches, articles, stories, and poems weave in real grounded facts.
Supports part customization (`to:`, `from:`, `subject:`, `date:`, `tone:`,
`include ...`, `without ...` / `no ...` / `skip ...`, `N paragraphs`, word-numbers).
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Any

from assistant.nlp.length_control import LengthSpec, cap_text_words, compute_length_spec
from assistant.pipeline.claims import sanitize_external_text
from assistant.sources.base import SourceError
from assistant.sources.registry import SourceRegistry
from assistant.types import Citation

_COMP_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("formal_letter", re.compile(r"\bformal\s+letter\b|\bleave\s+application\b|\bcomplaint\s+letter\b|\bapplication\s+letter\b", re.IGNORECASE)),
    ("informal_letter", re.compile(r"\binformal\s+letter\b|\bfriendly\s+letter\b|\bpersonal\s+letter\b", re.IGNORECASE)),
    ("email", re.compile(r"\be-?mail\b|\bmail\s+(?:to|about|for|on)\b", re.IGNORECASE)),
    ("descriptive_essay", re.compile(r"\bdescriptive\s+essay\b", re.IGNORECASE)),
    ("narrative_essay", re.compile(r"\bnarrative\s+essay\b", re.IGNORECASE)),
    ("argumentative_essay", re.compile(r"\bargumentative\s+essay\b|\bpersuasive\s+essay\b", re.IGNORECASE)),
    ("essay", re.compile(r"\bessay\b", re.IGNORECASE)),
    ("diary_entry", re.compile(r"\b(?:diary|dairy)\s+(?:writing|entry|note|page|log)\b|\bwrite\s+a\s+(?:diary|dairy)\b", re.IGNORECASE)),
    ("message_sms", re.compile(r"\b(?:sms|text\s+message|whatsapp(?:\s+message)?|short\s+message|message\s+(?:to|for|about))\b", re.IGNORECASE)),
    ("speech", re.compile(r"\bspeech\b", re.IGNORECASE)),
    ("notice", re.compile(r"\bnotice\b", re.IGNORECASE)),
    ("article", re.compile(r"\b(?:article|blog\s+post)\b", re.IGNORECASE)),
    ("report", re.compile(r"\breport\b", re.IGNORECASE)),
    ("invitation", re.compile(r"\binvitation\b|\binvite\s+(?:letter|message|card)\b", re.IGNORECASE)),
    ("letter", re.compile(r"\bletter\b", re.IGNORECASE)),
)

_FORMAL_ADDRESSEE_RE = re.compile(
    r"\b(?:principal|editor|manager|director|dean|teacher|professor|hr|bank|officer|municipality|mayor|ceo|sir|madam|authority|company)\b",
    re.IGNORECASE,
)
_INFORMAL_ADDRESSEE_RE = re.compile(
    r"\b(?:friend|brother|sister|mom|mother|dad|father|uncle|aunt|cousin|grandma|grandpa|bro|buddy|mate|roommate)\b",
    re.IGNORECASE,
)

_TONE_RE = re.compile(
    r"\b(?:tone\s*[:=]?\s*|in\s+(?:a\s+|an\s+)?)(formal|informal|friendly|polite|persuasive|academic|urgent|apologetic|appreciative|humorous|emotional|professional)\b",
    re.IGNORECASE,
)
_FIELD_TO_RE = re.compile(
    r"(?:\bto\s*:\s*([^,;\n]+)|\b(?:letter|email|mail|message|sms|invitation)\s+to\s+(?:my\s+|the\s+)?([A-Za-z][A-Za-z .'\-]{1,40}?)(?=\s+(?:about|on|for|regarding|with|without|no|in|subject|from|tone|asking|requesting|inviting|thanking)\b|[,;.\n]|$))",
    re.IGNORECASE,
)
_FIELD_FROM_RE = re.compile(
    r"(?:\bfrom\s*:\s*([^,;\n]+)|\bfrom\s+([A-Z][A-Za-z .'\-]{1,35}?)(?=\s+(?:to|about|on|for|with|without|subject|tone|in)\b|[,;.\n]|$))",
    re.IGNORECASE,
)
_FIELD_SUBJ_RE = re.compile(r"\bsubject\s*:\s*([^,;\n]+)", re.IGNORECASE)
_FIELD_DATE_RE = re.compile(r"\bdate\s*:\s*([^,;\n]+)", re.IGNORECASE)
_EXCLUDE_RE = re.compile(
    r"\b(?:without|exclude|skip|omit|no)\s+(?:a\s+|the\s+)?(subject|salutation|greeting|date|address|header|sender|signature|sign-?off|closing|title|heading|counterargument|conclusion|intro|introduction|ps|p\.s\.|bullet points|bullets)\b",
    re.IGNORECASE,
)
_INCLUDE_RE = re.compile(
    r"\b(?:include|with|add)\s+(?:a\s+|the\s+)?(subject|cc|date|address|bullet points|bullets|quote|deadline|call to action|cta|counterargument|moral|ps|p\.s\.|signature|heading|title|sender|examples|pros and cons)\b",
    re.IGNORECASE,
)
_TOPIC_RE = re.compile(
    r"\b(?:about|on|regarding|for|topic\s*[:=]?)\s+(?:a\s+|an\s+|the\s+|importance\s+of\s+)?(.+?)(?=\s*(?:\b(?:in|with|without|exclude|skip|omit|tone|to:|from:|subject:|date:|under|approx|compulsory|cunolosry|strictly|exactly|between|at\s+least|max|min|for\s+my\s+friend|to\s+the\s+principal)\b|\d+\s*(?:words?|wrods?|wrds?|sentences?|paragraphs?|pages?)|[,;\n]|$))",
    re.IGNORECASE,
)
_NOISE_TOPIC = frozenset(
    {
        "write", "wirte", "compose", "draft", "prepare", "create", "generate", "make",
        "me", "a", "an", "the", "letter", "formal", "informal", "email", "mail", "essay",
        "descriptive", "narrative", "argumentative", "persuasive", "diary", "dairy",
        "writing", "entry", "sms", "message", "whatsapp", "speech", "notice", "article",
        "report", "invitation", "short", "long", "brief", "detailed", "please", "topic",
        "my", "friend", "principal", "manager", "editor", "teacher", "boss",
    }
)


@dataclass
class CompositionSpec:
    kind: str
    topic: str
    to: str = ""
    sender: str = ""
    subject: str = ""
    date: str = ""
    tone: str = ""
    includes: set[str] = field(default_factory=set)
    excludes: set[str] = field(default_factory=set)


def detect_composition_kind(text: str) -> str | None:
    """Return composition type if text asks to write/draft a structured composition."""
    # Only match when framed as a writing/drafting task OR explicit unambiguous format noun.
    low = text.casefold()
    is_write_verb = bool(re.search(r"\b(?:write|wirte|compose|draft|prepare|create|generate|make|give me|send a|format of|sample)\b", low))
    for kind, pat in _COMP_PATTERNS:
        if pat.search(text):
            if kind in {"notice", "report", "article", "letter", "essay", "speech", "invitation", "email", "message_sms"} and not is_write_verb:
                # Avoid hijacking pragmatic complaints ("worked on this report...") or factoids ("what is an essay?").
                continue
            if kind == "letter":
                if _INFORMAL_ADDRESSEE_RE.search(text):
                    return "informal_letter"
                if _FORMAL_ADDRESSEE_RE.search(text):
                    return "formal_letter"
                return "formal_letter" if "formal" in low else "informal_letter"
            return kind
    return None


def _canon_part(name: str) -> str:
    n = name.casefold().strip()
    aliases = {
        "greeting": "salutation",
        "sign-off": "signature",
        "signoff": "signature",
        "closing": "signature",
        "heading": "title",
        "bullets": "bullet points",
        "cta": "call to action",
        "intro": "introduction",
        "p.s.": "ps",
    }
    return aliases.get(n, n)


def parse_composition_spec(raw_text: str, *, kind: str | None = None, profile: dict[str, str] | None = None) -> CompositionSpec:
    resolved_kind = kind or detect_composition_kind(raw_text) or "essay"
    prof = profile or {}

    m_to = _FIELD_TO_RE.search(raw_text)
    to_val = (m_to.group(1) or m_to.group(2)).strip(" .,;") if m_to else ""
    m_from = _FIELD_FROM_RE.search(raw_text)
    from_val = (m_from.group(1) or m_from.group(2)).strip(" .,;") if m_from else prof.get("name", "")
    m_subj = _FIELD_SUBJ_RE.search(raw_text)
    subj_val = m_subj.group(1).strip(" .,;") if m_subj else ""
    m_date = _FIELD_DATE_RE.search(raw_text)
    date_val = m_date.group(1).strip(" .,;") if m_date else dt.date.today().strftime("%d %B %Y")
    m_tone = _TONE_RE.search(raw_text)
    tone_val = m_tone.group(1).casefold() if m_tone else (
        "formal" if resolved_kind in {"formal_letter", "notice", "report"} else
        ("friendly" if resolved_kind in {"informal_letter", "message_sms", "invitation"} else
         ("reflective" if resolved_kind == "diary_entry" else
          ("persuasive" if resolved_kind == "argumentative_essay" else "clear")))
    )
    includes = {_canon_part(m.group(1)) for m in _INCLUDE_RE.finditer(raw_text)}
    excludes = {_canon_part(m.group(1)) for m in _EXCLUDE_RE.finditer(raw_text)}

    # Topic extraction
    topic = ""
    if subj_val:
        topic = subj_val
    else:
        for m in _TOPIC_RE.finditer(raw_text):
            cand = m.group(1).strip(" ?!.,;:")
            # Ignore pure length phrases or addressee-only captures
            if re.fullmatch(r"\d+\s*(?:words?|wrods?|sentences?|paragraphs?|pages?)", cand, re.IGNORECASE):
                continue
            cand_words = [w for w in cand.split() if w.casefold() not in _NOISE_TOPIC]
            if cand_words:
                topic = " ".join(cand_words[:8])
                break
    if not topic:
        fallback_words = [
            w for w in re.findall(r"[A-Za-z][A-Za-z\-]+", raw_text)
            if w.casefold() not in _NOISE_TOPIC and len(w) >= 3
        ]
        topic = " ".join(fallback_words[:4]) if fallback_words else "the topic"

    return CompositionSpec(
        kind=resolved_kind,
        topic=topic.strip(" ."),
        to=to_val,
        sender=from_val or "Your Name",
        subject=subj_val or topic.strip(" .").title(),
        date=date_val,
        tone=tone_val,
        includes=includes,
        excludes=excludes,
    )


async def fetch_topic_facts(
    topic: str,
    sources: SourceRegistry | None,
    *,
    max_sentences: int = 6,
) -> tuple[list[str], list[Citation]]:
    """Research topic on Wikipedia first to ground compositions in real facts."""
    if sources is None or sources.wikipedia is None:
        return [], []
    clean = re.sub(r"\b(?:my|our|leave|sick|birthday|party|apology|invitation|holiday)\b", "", topic, flags=re.IGNORECASE).strip()
    if len(clean) < 3 or clean.casefold() in {"the topic", "topic", "day"}:
        return [], []

    facts: list[str] = []
    citations: list[Citation] = []
    try:
        summ = await sources.wikipedia.summary(clean)
    except SourceError:
        summ = None
    if summ is None or summ.get("type") == "disambiguation":
        try:
            hits = await sources.wikipedia.search(clean, limit=3)
        except SourceError:
            hits = []
        if hits:
            top_title = hits[0]["title"]
            # Require reasonable lexical overlap so private/abstract topics don't grab unrelated pages.
            t_terms = {w for w in re.findall(r"[a-z]{3,}", clean.casefold())}
            h_low = top_title.casefold()
            if t_terms and any(t in h_low for t in t_terms):
                try:
                    summ = await sources.wikipedia.summary(top_title)
                except SourceError:
                    summ = None

    if summ is not None and summ.get("type") != "disambiguation" and summ.get("extract"):
        passage = str(summ["extract"])
        if len(passage.split()) < 120:
            try:
                ext = await sources.wikipedia.extract(str(summ["title"]), chars=4000)
                if ext and ext.get("extract") and len(str(ext["extract"])) > len(passage):
                    passage = str(ext["extract"])
            except SourceError:
                pass
        scan = sanitize_external_text(passage)
        for sent in re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", scan.sanitized).strip()):
            s = sent.strip()
            if len(s.split()) >= 7 and not s.casefold().startswith(("this article is about", "for other uses")):
                facts.append(s)
            if len(facts) >= max_sentences:
                break
        if facts:
            citations.append(summ["citation"])
    return facts, citations


def _expand_to_target(
    paragraphs: list[str],
    topic: str,
    facts: list[str],
    target_words: int,
    *,
    tone: str,
    kind: str,
) -> list[str]:
    """Expand body paragraphs thoughtfully so requested word counts are genuinely met."""
    cur_words = sum(len(p.split()) for p in paragraphs)
    if cur_words >= target_words:
        return paragraphs
    extras: list[str] = []
    for fact in facts:
        if all(fact not in p for p in paragraphs):
            extras.append(fact)
    # Add genre-appropriate elaboration sentences.
    if kind in {"descriptive_essay", "narrative_essay", "argumentative_essay", "essay", "article", "speech", "report"}:
        extras.extend([
            f"Looking closer at {topic}, clear evidence and practical examples make the subject easier to evaluate fairly.",
            f"In everyday life, how people respond to {topic} shapes long-term habits, priorities, and shared outcomes.",
            f"Approaching {topic} with a {tone} perspective encourages thoughtful discussion instead of rushed assumptions.",
            f"Small, consistent steps around {topic} often produce stronger results than isolated dramatic efforts.",
            f"When communities compare perspectives on {topic}, balanced reasoning highlights both immediate trade-offs and future gains.",
            f"Future progress in {topic} depends on verifying facts carefully, staying open to revision, and documenting lessons clearly.",
        ])
    elif kind == "diary_entry":
        extras.extend([
            f"Writing about {topic} helped me slow down and notice how much my perspective shifted across the day.",
            f"There were small moments I almost overlooked, yet reflecting on them made everything feel clearer and calmer.",
            f"Tomorrow I want to revisit {topic} with fresh energy and focus on one concrete step at a time.",
        ])
    else:
        extras.extend([
            f"Please let me know if any additional details about {topic} would be helpful.",
            f"I appreciate your time and consideration regarding {topic}, and look forward to your reply.",
        ])

    out = list(paragraphs)
    idx = 0
    while cur_words + 16 < target_words and idx < 60:
        sent = extras[idx % len(extras)]
        if len(out) >= 2:
            out[-2] = f"{out[-2]} {sent}"
        else:
            out.append(sent)
        cur_words += len(sent.split())
        idx += 1
    return out


async def build_composition(
    raw_text: str,
    *,
    kind: str,
    sources: SourceRegistry | None = None,
    profile: dict[str, str] | None = None,
    options: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[Citation]]:
    spec = parse_composition_spec(raw_text, kind=kind, profile=profile)
    ls: LengthSpec = compute_length_spec(raw_text, default_max_words=380, options=options)
    # Default target word budget per composition type when user didn't specify one.
    default_targets = {
        "message_sms": 45,
        "notice": 110,
        "invitation": 95,
        "email": 160,
        "formal_letter": 200,
        "informal_letter": 190,
        "diary_entry": 200,
        "descriptive_essay": 320,
        "narrative_essay": 320,
        "argumentative_essay": 360,
        "essay": 320,
        "speech": 300,
        "article": 340,
        "report": 280,
    }
    if ls.mode == "auto":
        target_words = default_targets.get(spec.kind, 240)
        hard = False
    else:
        target_words = (
            int(sum(ls.approx_band_words) / 2)
            if ls.approx_band_words
            else ls.whole_max_words
        )
        hard = ls.mode == "compulsory"

    facts, citations = await fetch_topic_facts(spec.topic, sources, max_sentences=8)
    fact_summary = " ".join(facts[:2]) if facts else ""
    fact_more = " ".join(facts[2:4]) if len(facts) > 2 else ""

    to_name = spec.to or (
        "The Principal" if spec.kind == "formal_letter" else
        ("Team" if spec.kind == "email" else "Friend")
    )
    parts: list[str] = []
    inc, exc = spec.includes, spec.excludes

    if spec.kind == "email":
        if "subject" not in exc:
            parts.append(f"**Subject:** {spec.subject}")
        if "cc" in inc:
            parts.append("**Cc:** [Optional recipient]")
        if "date" in inc:
            parts.append(f"**Date:** {spec.date}")
        if "salutation" not in exc:
            parts.append(f"Dear {to_name},")
        body = [
            f"I am writing to you regarding **{spec.topic}** in a {spec.tone} update.",
            fact_summary or f"Here is a concise summary of the key points and next steps related to {spec.topic}.",
        ]
        if "bullet points" in inc or "examples" in inc:
            points = facts[:3] if facts else [
                f"Background and current status of {spec.topic}.",
                "Key takeaways and actions requiring confirmation.",
                "Proposed timeline and follow-up checkpoint.",
            ]
            body.append("\n".join(f"- {p}" for p in points))
        if fact_more:
            body.append(fact_more)
        if "deadline" in inc:
            body.append("Please share your response by the requested deadline so we can keep things on schedule.")
        body.append("Thank you for your time — please reply if you need any further details or would like to adjust the plan.")
        body = _expand_to_target(body, spec.topic, facts, max(80, target_words - 25), tone=spec.tone, kind=spec.kind)
        parts.extend(body)
        if "signature" not in exc:
            parts.append(f"Best regards,\n{spec.sender}")
        if "ps" in inc:
            parts.append(f"P.S. Feel free to forward this note if anyone else should review {spec.topic}.")

    elif spec.kind == "formal_letter":
        if "address" not in exc:
            parts.append(f"[Sender's Address]\n[City, PIN]")
        if "date" not in exc:
            parts.append(f"**Date:** {spec.date}")
        parts.append(f"**To:**\n{to_name}\n[Organization / Institution]")
        if "subject" not in exc:
            parts.append(f"**Subject:** {spec.subject}")
        if "salutation" not in exc:
            parts.append("Respected Sir/Madam,")
        body = [
            f"I am writing to respectfully bring **{spec.topic}** to your attention.",
            fact_summary or f"This matter is important because {spec.topic} directly affects our work, schedule, and shared standards.",
            fact_more or f"I kindly request your consideration and necessary guidance regarding {spec.topic} at your earliest convenience.",
        ]
        if "bullet points" in inc:
            points = facts[:3] if facts else [
                f"Clear context regarding {spec.topic}.",
                "Specific action or approval requested.",
                "Contact details for confirmation.",
            ]
            body.append("\n".join(f"- {p}" for p in points))
        body.append("Thank you very much for your time, patience, and consideration.")
        body = _expand_to_target(body, spec.topic, facts, max(90, target_words - 35), tone=spec.tone, kind=spec.kind)
        parts.extend(body)
        if "signature" not in exc:
            parts.append(f"Yours sincerely,\n{spec.sender}")

    elif spec.kind == "informal_letter":
        if "address" not in exc:
            parts.append("[Your Street / Area]\n[Your City]")
        if "date" not in exc:
            parts.append(f"**Date:** {spec.date}")
        if "salutation" not in exc:
            parts.append(f"Dear {to_name},")
        body = [
            f"I hope you are doing well! I have been thinking about **{spec.topic}** lately and wanted to write and share it with you.",
            fact_summary or f"Honestly, {spec.topic} has been on my mind all week, and it reminded me of our last conversation.",
            fact_more or "Let me know what you think about it next time we catch up — I would love to hear your side too.",
            "Take good care of yourself and write back whenever you get a quiet moment.",
        ]
        body = _expand_to_target(body, spec.topic, facts, max(90, target_words - 25), tone=spec.tone, kind=spec.kind)
        parts.extend(body)
        if "signature" not in exc:
            parts.append(f"Warmly,\n{spec.sender}")
        if "ps" in inc:
            parts.append(f"P.S. Give my regards to everyone at home!")

    elif spec.kind == "diary_entry":
        if "date" not in exc:
            parts.append(f"**Date:** {spec.date}\n**Time:** {dt.datetime.now().strftime('%H:%M')}")
        if "salutation" not in exc:
            parts.append("Dear Diary,")
        body = [
            f"Today stayed with me because of **{spec.topic}**.",
            fact_summary or f"I spent time noticing the small details around {spec.topic} and how they changed the mood of the whole day.",
            fact_more or "At first I felt unsure how everything would turn out, yet pausing to think calmly made a noticeable difference.",
            "Before sleeping, I want to hold on to the lesson today gave me and step into tomorrow with a clearer head.",
        ]
        body = _expand_to_target(body, spec.topic, facts, max(80, target_words - 20), tone=spec.tone, kind=spec.kind)
        parts.extend(body)
        if "signature" not in exc:
            parts.append(f"— {spec.sender}")

    elif spec.kind == "message_sms":
        greet = f"Hi {to_name}! " if "salutation" not in exc else ""
        fact_bit = f" {facts[0]}" if facts else ""
        msg = f"{greet}Quick note about {spec.topic}.{fact_bit} Let me know when you're free to talk."
        if "deadline" in inc:
            msg += " Please confirm before the deadline."
        if "signature" not in exc and spec.sender != "Your Name":
            msg += f" — {spec.sender}"
        if target_words > 60:
            msg = " ".join(_expand_to_target([msg], spec.topic, facts, target_words, tone=spec.tone, kind=spec.kind))
        parts.append(msg)

    elif spec.kind == "notice":
        parts.append("**NOTICE**")
        if "date" not in exc:
            parts.append(f"**Date:** {spec.date}")
        if "title" not in exc:
            parts.append(f"**{spec.subject.upper()}**")
        body = [
            f"All concerned members are hereby informed about **{spec.topic}**.",
            fact_summary or f"Everyone is requested to note the key schedule, guidelines, and requirements connected with {spec.topic}.",
            "For questions or confirmation, please contact the undersigned during working hours.",
        ]
        body = _expand_to_target(body, spec.topic, facts, max(70, target_words - 20), tone="formal", kind=spec.kind)
        parts.extend(body)
        if "signature" not in exc:
            parts.append(f"{spec.sender}\n[Designation]")

    elif spec.kind == "invitation":
        if "title" not in exc:
            parts.append(f"**Invitation: {spec.subject}**")
        if "date" not in exc:
            parts.append(f"**Date:** {spec.date} | **Time:** [Time] | **Venue:** [Venue]")
        body = [
            f"Dear {to_name}, you are warmly invited to join us for **{spec.topic}**.",
            fact_summary or "It will be a great chance to connect, celebrate, and spend meaningful time together.",
            "Please RSVP so we can make comfortable arrangements for everyone.",
        ]
        parts.extend(body)
        if "signature" not in exc:
            parts.append(f"Warm regards,\n{spec.sender}")

    elif spec.kind in {"descriptive_essay", "narrative_essay", "argumentative_essay", "essay", "article", "speech", "report"}:
        if "title" not in exc:
            label_map = {
                "descriptive_essay": "Descriptive Essay",
                "narrative_essay": "Narrative Essay",
                "argumentative_essay": "Argumentative Essay",
                "speech": "Speech",
                "article": "Article",
                "report": "Report",
                "essay": "Essay",
            }
            parts.append(f"### {label_map[spec.kind]}: {spec.subject}")
        if spec.kind == "speech" and "salutation" not in exc:
            parts.append("Good morning everyone,")
        if spec.kind == "report" and "date" not in exc:
            parts.append(f"**Date:** {spec.date} | **Prepared by:** {spec.sender}")

        body: list[str] = []
        if "introduction" not in exc:
            if spec.kind == "argumentative_essay":
                body.append(
                    f"**Introduction:** **{spec.topic.capitalize()}** draws strong viewpoints because its effects reach everyday decisions and long-term outcomes. "
                    f"Taken carefully, evidence shows that approaching {spec.topic} thoughtfully delivers meaningful benefits while requiring clear safeguards."
                )
            elif spec.kind == "narrative_essay":
                body.append(
                    f"**Introduction:** The day I first paid close attention to **{spec.topic}** began like any ordinary morning, yet one small observation changed how I understood it."
                )
            elif spec.kind == "descriptive_essay":
                body.append(
                    f"**Introduction:** To picture **{spec.topic}** vividly is to notice its texture, rhythm, contrasts, and the quiet impression it leaves behind."
                )
            else:
                body.append(
                    f"**Introduction:** **{spec.topic.capitalize()}** matters across both history and modern life. {fact_summary or f'Understanding {spec.topic} clearly helps us connect facts with everyday judgment.'}"
                )

        if fact_summary and spec.kind in {"argumentative_essay", "narrative_essay", "descriptive_essay"}:
            body.append(f"**Key Context:** {fact_summary}")
        if fact_more:
            body.append(f"**Further Details:** {fact_more}")
        elif not fact_summary:
            body.append(
                f"**Development:** Closely examining {spec.topic} highlights its main characteristics, practical influence, and why people continue to study and discuss it carefully."
            )

        if spec.kind == "argumentative_essay" and "counterargument" not in exc:
            body.append(
                f"**Counterargument & Response:** Critics rightly point out challenges, costs, or limits linked with {spec.topic}. "
                "However, addressing those risks with verified information, sensible boundaries, and transparent review makes the strongest case far more realistic than ignoring trade-offs."
            )
        if spec.kind == "narrative_essay":
            body.append(
                f"**Turning Point:** When an unexpected complication appeared, patience and careful observation mattered more than rushing. Every step taught me something concrete about {spec.topic}."
            )
        if spec.kind == "descriptive_essay":
            body.append(
                f"**Sensory Details:** Beyond broad facts, {spec.topic} stands out in the details—the shifting light, focused atmosphere, and unmistakable sense of purpose it evokes."
            )
        if "bullet points" in inc or "pros and cons" in inc:
            pts = facts[:4] if facts else [
                f"Core meaning and relevance of {spec.topic}.",
                "Notable strengths and real-world applications.",
                "Limitations or risks worth keeping in view.",
            ]
            body.append("\n".join(f"- {p}" for p in pts))
        if "quote" in inc:
            body.append(f"> \"Understanding {spec.topic} begins with observing clearly before concluding.\"")
        if "conclusion" not in exc:
            body.append(
                f"**Conclusion:** In the end, **{spec.topic}** rewards curiosity backed by clear evidence. "
                "Whether approached practically or reflectively, staying grounded in facts keeps our conclusions honest and useful."
            )
        body = _expand_to_target(body, spec.topic, facts, max(120, target_words - 20), tone=spec.tone, kind=spec.kind)
        if spec.kind == "speech" and "signature" not in exc:
            body.append("Thank you for listening.")
        parts.extend(body)

    rendered = "\n\n".join(p.strip() for p in parts if p.strip())
    if ls.mode == "compulsory":
        rendered = cap_text_words(rendered, ls.whole_max_words, hard=True)
    elif ls.mode == "approx" and len(rendered.split()) > ls.whole_max_words:
        rendered = cap_text_words(rendered, ls.whole_max_words, hard=False)

    actual_words = len(rendered.split())
    notes = [f"{spec.kind.replace('_', ' ')}", f"tone: {spec.tone}", f"{actual_words} words"]
    if ls.mode != "auto":
        notes.append(f"{ls.mode} cap {ls.whole_max_words}w")
    if facts:
        notes.append("topic-grounded via Wikipedia")
    if spec.excludes:
        notes.append("excluded: " + ", ".join(sorted(spec.excludes)))
    if ls.capped_notice:
        notes.append(ls.capped_notice)

    return (
        {
            "kind": "composition",
            "comp_type": spec.kind,
            "topic": spec.topic,
            "text": rendered,
            "meta_note": " · ".join(notes),
            "length_spec": ls.to_dict(),
            "grounded": bool(facts),
        },
        citations,
    )
