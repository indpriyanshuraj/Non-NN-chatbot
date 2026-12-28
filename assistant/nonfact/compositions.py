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
from assistant.nonfact.story_library import (
    COMP_EXPANSION_BANK,
    FluencyRanker,
    _bigrams,
    _content_tokens,
    format_topic_phrase,
    highlight_prose_md,
)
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
    skip_titles: set[str] | None = None,
    extra_queries: list[str] | None = None,
) -> tuple[list[str], list[Citation]]:
    """Research topic on Wikipedia first (plus secondary search-again subtopics if requested)."""
    if sources is None or sources.wikipedia is None:
        return [], []
    clean = re.sub(r"\b(?:my|our|leave|sick|birthday|party|apology|invitation|holiday)\b", "", topic, flags=re.IGNORECASE).strip()
    if len(clean) < 3 or clean.casefold() in {"the topic", "topic", "day"}:
        return [], []

    seen_titles: set[str] = {t.casefold() for t in (skip_titles or set())}
    facts: list[str] = []
    citations: list[Citation] = []
    seen_sents: set[str] = set()

    async def _ingest_page(summ: dict[str, Any] | None) -> None:
        if not summ or summ.get("type") == "disambiguation" or not summ.get("extract"):
            return
        title = str(summ.get("title") or "")
        if title.casefold() in seen_titles:
            return
        seen_titles.add(title.casefold())
        passage = str(summ["extract"])
        if len(passage.split()) < 140:
            try:
                ext = await sources.wikipedia.extract(title, chars=4000)  # type: ignore[union-attr]
                if ext and ext.get("extract") and len(str(ext["extract"])) > len(passage):
                    passage = str(ext["extract"])
            except SourceError:
                pass
        scan = sanitize_external_text(passage)
        cleaned_passage = re.sub(r"\s*\(\s*[;,:\s]*\)\s*", " ", scan.sanitized)
        cleaned_passage = re.sub(r"\s+", " ", cleaned_passage).strip()
        added_here = 0
        for sent in re.split(r"(?<=[.!?])\s+", cleaned_passage):
            s = sent.strip()
            norm_s = s.casefold()
            if (
                len(s.split()) >= 7
                and norm_s not in seen_sents
                and not norm_s.startswith(("this article is about", "for other uses"))
            ):
                seen_sents.add(norm_s)
                facts.append(s)
                added_here += 1
            if len(facts) >= max_sentences:
                break
        if added_here and summ.get("citation") is not None:
            citations.append(summ["citation"])

    # Primary lookup (skip if caller requested fresh alternate pages via skip_titles).
    if not skip_titles:
        try:
            await _ingest_page(await sources.wikipedia.summary(clean))
        except SourceError:
            pass

    # Search-again across primary + alternate search hits and optional related subtopic queries.
    search_terms = [clean] + list(extra_queries or [])
    t_terms = {w for w in re.findall(r"[a-z]{3,}", clean.casefold())}
    for term in search_terms:
        if len(facts) >= max_sentences:
            break
        try:
            hits = await sources.wikipedia.search(term, limit=4)
        except SourceError:
            hits = []
        for hit in hits:
            if len(facts) >= max_sentences:
                break
            top_title = str(hit.get("title") or "")
            if not top_title or top_title.casefold() in seen_titles:
                continue
            h_low = top_title.casefold()
            if term == clean and t_terms and not any(t in h_low for t in t_terms):
                continue
            try:
                await _ingest_page(await sources.wikipedia.summary(top_title))
            except SourceError:
                continue

    return facts, citations


def _expand_to_target(
    paragraphs: list[str],
    topic: str,
    facts: list[str],
    target_words: int,
    *,
    tone: str,
    kind: str,
    use_lm: bool = True,
) -> list[str]:
    """Expand thoughtfully using unique facts + genre fragment bank + LM ranker (zero exact repeats!)."""
    import random as _rnd

    cur_words = sum(len(p.split()) for p in paragraphs)
    if cur_words >= target_words:
        return paragraphs

    tp = format_topic_phrase(topic)
    bank_key = (
        kind
        if kind in COMP_EXPANSION_BANK
        else ("essay" if kind in {"article", "speech", "report", "notice"} else "formal_letter")
    )
    ranker = FluencyRanker() if use_lm else None
    used_ids: set[str] = set()
    used_tokens = [_content_tokens(p) for p in paragraphs]
    used_bigrams: set[tuple[str, str]] = set()
    for p in paragraphs:
        used_bigrams.update(_bigrams(p))

    cands: list[tuple[str, str]] = []
    for i, fact in enumerate(facts):
        if all(fact not in p for p in paragraphs):
            cands.append((f"fact_{i}", fact))
    for i, tpl in enumerate(COMP_EXPANSION_BANK[bank_key]):
        cands.append((f"bank_{i}", tpl.format(topic=topic, tp=tp, tone=tone)))

    rng = _rnd.Random(f"{kind}:{topic}:{len(paragraphs)}")
    out = list(paragraphs)
    while cur_words + 14 < target_words:
        if ranker is not None:
            pick = ranker.pick_best(
                cands,
                used_ids=used_ids,
                used_tokens=used_tokens,
                used_bigrams=used_bigrams,
                rng=rng,
                max_jaccard=0.58,
            )
        else:
            fresh = [(cid, txt) for cid, txt in cands if cid not in used_ids]
            pick = fresh[0] if fresh else None
        if pick is None:
            # Stop cleanly instead of repeating exact sentences verbatim!
            break
        cid, sent = pick
        used_ids.add(cid)
        used_tokens.append(_content_tokens(sent))
        used_bigrams.update(_bigrams(sent))
        # Append as balanced prose paragraphs instead of creating one giant wall of text.
        if len(out) >= 2 and len(out[-2].split()) < 65:
            out[-2] = f"{out[-2]} {sent}"
        else:
            insert_at = max(1, len(out) - 1) if len(out) >= 2 else len(out)
            out.insert(insert_at, sent)
        cur_words += len(sent.split())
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

    raw_to = spec.to.strip()
    if raw_to and raw_to.islower():
        raw_to = f"The {raw_to.title()}" if raw_to in {"principal", "editor", "manager", "director", "dean", "mayor", "officer"} else raw_to.title()
    to_name = raw_to or (
        "The Principal" if spec.kind == "formal_letter" else
        ("Team" if spec.kind == "email" else "Friend")
    )
    tp = format_topic_phrase(spec.topic)
    if spec.kind in {"narrative_essay", "diary_entry"} and re.match(r"^(?:first|last|best|worst|favorite|favourite|old|new)\b", spec.topic.casefold()):
        tp = f"my {spec.topic}"
    elif re.match(r"^(?:a |an )?my\b", tp, re.IGNORECASE):
        tp = re.sub(r"^(?:a |an )+", "", tp, flags=re.IGNORECASE)
    use_lm = str((options or {}).get("model") or "auto") != "fast-classical"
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
            fact_summary or f"This matter is important because **{spec.topic}** directly shapes our daily work, schedule, and shared standards.",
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
            f"Today stayed with me because of **{tp}**.",
            fact_summary or f"I spent time noticing the small details around {tp} and how they changed the mood of the whole day.",
            fact_more or "At first I felt unsure how everything would turn out, yet pausing to think calmly made a noticeable difference.",
            "Before sleeping, I want to hold on to the lesson today gave me and step into tomorrow with a clearer head.",
        ]
        body = _expand_to_target(body, spec.topic, facts, max(80, target_words - 20), tone=spec.tone, kind=spec.kind, use_lm=use_lm)
        parts.extend(highlight_prose_md(body, topic=spec.topic))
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

        body: list[str] = []  # type: ignore[no-redef]
        if "introduction" not in exc:
            if spec.kind == "argumentative_essay":
                body.append(
                    f"**{spec.topic.capitalize()}** draws strong viewpoints because its effects reach everyday decisions and long-term outcomes. "
                    f"Weighed carefully, the evidence suggests that approaching {spec.topic} thoughtfully delivers __measurable benefits__ while requiring clear safeguards."
                )
            elif spec.kind == "narrative_essay":
                body.append(
                    f"The day I first paid close attention to **{tp}** began like any ordinary morning, yet one small observation quietly changed how I understood it."
                )
            elif spec.kind == "descriptive_essay":
                body.append(
                    f"To picture **{spec.topic}** vividly is to notice its texture, rhythm, contrasts, and the *quiet impression* it leaves behind."
                )
            else:
                body.append(
                    f"**{spec.topic.capitalize()}** matters across both history and modern life. {fact_summary or f'Understanding {spec.topic} clearly helps connect facts with everyday judgment.'}"
                )

        if fact_summary and spec.kind in {"argumentative_essay", "narrative_essay", "descriptive_essay"}:
            body.append(fact_summary)
        if fact_more:
            body.append(fact_more)
        elif not fact_summary:
            if spec.kind == "narrative_essay":
                body.append(
                    f"Even before anything unexpected happened, the atmosphere around {tp} felt sharper than usual—every small detail stood out clearly."
                )
            elif spec.kind == "descriptive_essay":
                body.append(
                    f"Seen from a short distance, **{spec.topic}** carries a balanced shape and quiet rhythm that naturally draws the eye."
                )
            elif spec.kind == "argumentative_essay":
                body.append(
                    f"Debates surrounding **{spec.topic}** rarely hinge on one fact alone; they test which priorities matter most when trade-offs collide."
                )
            else:
                body.append(
                    f"Examining {spec.topic} closely highlights its core characteristics, practical influence, and why people continue to study and discuss it carefully."
                )

        if spec.kind == "argumentative_essay" and "counterargument" not in exc:
            body.append(
                f"Critics rightly point out challenges, costs, or limits linked with *{spec.topic}*. "
                "Addressing those risks with verified information, sensible boundaries, and transparent review makes the strongest case far more realistic than ignoring trade-offs."
            )
        if spec.kind == "narrative_essay":
            body.append(
                f"When an unexpected complication appeared, patience and careful observation mattered far more than rushing. Every small step taught me something concrete about {tp}."
            )
        if spec.kind == "descriptive_essay":
            body.append(
                f"Beyond broad facts, {spec.topic} stands out in the details—the shifting light, focused atmosphere, and unmistakable sense of purpose it evokes."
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
            if spec.kind == "narrative_essay":
                body.append(
                    f"Even now, remembering *{tp}* reminds me that patience turns uncertainty into __lasting confidence__."
                )
            elif spec.kind == "descriptive_essay":
                body.append(
                    f"Long after the moment passes, the quiet image of *{spec.topic}* stays vivid—simple, distinct, and __worth revisiting__."
                )
            elif spec.kind == "argumentative_essay":
                body.append(
                    f"Taken together, the strongest position on *{spec.topic}* balances ambition with __clear, enforceable safeguards__ grounded in real evidence."
                )
            else:
                body.append(
                    f"In the end, *{spec.topic}* rewards curiosity backed by clear evidence. "
                    "Whether approached practically or reflectively, staying grounded in facts keeps our conclusions __honest and useful__."
                )
        body = _expand_to_target(body, spec.topic, facts, max(120, target_words - 20), tone=spec.tone, kind=spec.kind, use_lm=use_lm)
        body = highlight_prose_md(body, topic=spec.topic)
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
