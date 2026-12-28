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
from assistant.nonfact.drafts import (
    INTERPERSONAL_KINDS,
    build_contextual_subject,
    compose_interpersonal_body,
    detect_speech_act,
    extract_email_headers,
    parse_recipient_list,
    render_draft,
)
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
from assistant.types import Citation, DraftArtifact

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
    to_list: list[str] = field(default_factory=list)
    cc_list: list[str] = field(default_factory=list)
    bcc_list: list[str] = field(default_factory=list)
    reply_to: str = ""
    goal: str = "general_update"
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


_REF_HEADER_RE = re.compile(
    r"\[referring to earlier answer:\s*\"?(?:###\s*)?([A-Za-z ]+?):\s*([^\"*\n]+)",
    re.IGNORECASE,
)
_REF_STRIP_RE = re.compile(r"\n*\s*\[referring to earlier answer:.*$", re.IGNORECASE | re.DOTALL)


def parse_composition_spec(raw_text: str, *, kind: str | None = None, profile: dict[str, str] | None = None) -> CompositionSpec:
    # Strip UI `[referring to earlier answer: "..."]` blocks BEFORE extracting topic/kind!
    ref_m = _REF_HEADER_RE.search(raw_text)
    cleaned_raw = _REF_STRIP_RE.sub("", raw_text).strip() or raw_text
    inherited_kind: str | None = None
    inherited_topic = ""
    if ref_m:
        hdr_kind = ref_m.group(1).strip().casefold()
        hdr_topic = re.split(r"\s{2,}|\*\*|\n", ref_m.group(2).strip())[0].strip(" \"'.,")
        kind_lookup = {
            "argumentative essay": "argumentative_essay",
            "descriptive essay": "descriptive_essay",
            "narrative essay": "narrative_essay",
            "essay": "essay",
            "article": "article",
            "speech": "speech",
            "report": "report",
            "email": "email",
            "letter": "formal_letter",
            "diary entry": "diary_entry",
        }
        inherited_kind = kind_lookup.get(hdr_kind)
        if hdr_topic and len(hdr_topic) >= 2:
            inherited_topic = hdr_topic

    resolved_kind = kind or detect_composition_kind(cleaned_raw) or inherited_kind or "essay"
    raw_text = cleaned_raw
    prof = profile or {}

    hdrs = extract_email_headers(raw_text)
    m_to = _FIELD_TO_RE.search(raw_text)
    to_list = list(hdrs["to"]) or (parse_recipient_list(m_to.group(1) or m_to.group(2)) if m_to else [])
    to_val = ", ".join(to_list)
    cc_list = list(hdrs["cc"])
    bcc_list = list(hdrs["bcc"])
    reply_to = str(hdrs["reply_to"] or "")
    m_from = _FIELD_FROM_RE.search(raw_text)
    from_val = str(hdrs["from"]) or ((m_from.group(1) or m_from.group(2)).strip(" .,;") if m_from else prof.get("name", ""))
    m_subj = _FIELD_SUBJ_RE.search(raw_text)
    subj_val = str(hdrs["subject"]) or (m_subj.group(1).strip(" .,;") if m_subj else "")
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
    if re.search(r"\b(?:and|with|plus)\s+(?:a\s+)?deadline\b", raw_text, re.IGNORECASE):
        includes.add("deadline")
    excludes = {_canon_part(m.group(1)) for m in _EXCLUDE_RE.finditer(raw_text)}

    # Topic extraction (strip trailing cc/bcc/reply-to clauses; prefer inherited `[referring to ...]` topic on length-only follow-ups!).
    topic = ""
    if subj_val:
        topic = subj_val
    elif inherited_topic and re.search(r"^\s*(?:i\s+want|make|rewrite|expand|put|give)\s+it\s+(?:in|around|about|near)\s+\d+", raw_text, re.IGNORECASE):
        topic = inherited_topic
    else:
        for m in _TOPIC_RE.finditer(raw_text):
            cand = re.sub(r"\s+\b(?:cc|bcc|reply[\s\-]?to)\b.*$", "", m.group(1), flags=re.IGNORECASE).strip(" ?!.,;:")
            if re.fullmatch(r"\d+\s*(?:words?|wrods?|sentences?|paragraphs?|pages?)", cand, re.IGNORECASE):
                continue
            cand_words = [w for w in cand.split() if w.casefold() not in _NOISE_TOPIC]
            if cand_words:
                topic = " ".join(cand_words[:8])
                break
    if not topic and inherited_topic:
        topic = inherited_topic
    if not topic:
        fallback_words = [
            w for w in re.findall(r"[A-Za-z][A-Za-z\-]+", raw_text)
            if w.casefold() not in _NOISE_TOPIC and len(w) >= 3
        ]
        topic = " ".join(fallback_words[:4]) if fallback_words else "the topic"

    clean_topic = topic.strip(" .")
    goal = detect_speech_act(raw_text, resolved_kind, clean_topic)
    final_subj = subj_val or (
        build_contextual_subject(clean_topic, goal) if resolved_kind in INTERPERSONAL_KINDS else clean_topic.title()
    )

    return CompositionSpec(
        kind=resolved_kind,
        topic=clean_topic,
        to=to_val,
        to_list=to_list,
        cc_list=cc_list,
        bcc_list=bcc_list,
        reply_to=reply_to,
        goal=goal,
        sender=from_val or "Your Name",
        subject=final_subj,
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


_ESSAY_DOMAIN_KEYWORDS: dict[str, tuple[str, ...]] = {
    "philosophy": ("philosophy", "ethics", "moral", "religion", "spiritual", "belief", "truth", "justice", "freedom", "virtue", "meaning of life", "karma", "dharma", "soul", "consciousness", "mind"),
    "history": ("history", "historical", "dynasty", "empire", "war", "revolution", "ancient", "medieval", "century", "king", "queen", "rajput", "independence", "colonial", "heritage"),
    "policy_tech": ("policy", "technology", "ai", "software", "internet", "privacy", "security", "economy", "tax", "budget", "regulation", "education", "healthcare", "transport", "energy", "solar", "climate"),
}

_DOMAIN_BEATS: dict[str, tuple[tuple[str, str], ...]] = {
    "philosophy": (
        ("Core Claim", "At the center of **{topic}** sits a question about values and responsibility—how principles guide judgment when easy answers fall short."),
        ("Reasoning & Counterpoint", "Thoughtful defenders of *{topic}* emphasize consistency and human dignity, while skeptics test where abstract ideals collide with lived complexity."),
        ("Ethical Implications", "Examined through everyday choices, **{topic}** asks people to weigh intent against actual consequences before treating any belief as settled."),
        ("Enduring Relevance", "Even as societies change, discussions around *{topic}* stay vital because each generation re-examines what fairness and purpose require."),
    ),
    "history": (
        ("Origins & Early Context", "To understand **{topic}** accurately, it helps to trace the social, geographic, and political conditions out of which it first emerged."),
        ("Key Turning Points", "Across successive eras, shifting alliances, trade routes, and documented events reshaped the trajectory of *{topic}* in lasting ways."),
        ("Historical Evidence", "Historians evaluate **{topic}** by comparing primary accounts, inscriptions, and regional records rather than relying on a single narrative."),
        ("Legacy Today", "Long after those early chapters closed, traces of *{topic}* remain visible in modern culture, institutions, and collective memory."),
    ),
    "policy_tech": (
        ("Context & Stakes", "Public debate over **{topic}** focuses on balancing measurable opportunity against practical risks affecting daily life."),
        ("Trade-offs & Evidence", "Evaluating *{topic}* realistically requires looking at real costs, operational constraints, and long-term maintenance alongside headline benefits."),
        ("Safeguards & Governance", "Clear standards, transparent review, and room for local adaptation help ensure **{topic}** serves broad needs rather than narrow assumptions."),
        ("Practical Outlook", "Moving forward responsibly means measuring outcomes honestly and adjusting policy around *{topic}* as stronger evidence arrives."),
    ),
    "science_nature": (
        ("Underlying Mechanism", "Scientific study of **{topic}** begins by describing the observable patterns and physical processes that govern how it behaves."),
        ("Evidence & Observation", "Controlled measurements and repeated observation let researchers refine models of *{topic}* and distinguish steady cause from coincidence."),
        ("Broader Impact", "Understanding **{topic}** informs practical applications, environmental awareness, and related questions across neighboring fields."),
        ("Open Questions", "Like most areas of inquiry, *{topic}* still rewards careful testing wherever edge cases challenge simpler explanations."),
    ),
}


def classify_essay_domain(topic: str, prompt: str = "", facts: list[str] | None = None) -> str:
    """Route essays to domain-specific outlines instead of one public-policy template."""
    hay = f"{topic} {prompt} {' '.join((facts or [])[:2])}".casefold()
    best_d = "science_nature"
    best_h = 0
    for dom, kws in _ESSAY_DOMAIN_KEYWORDS.items():
        h = sum(1 for kw in kws if re.search(rf"\b{re.escape(kw)}\b", hay))
        if h > best_h:
            best_h = h
            best_d = dom
    return best_d


def _expand_to_target(
    paragraphs: list[str],
    topic: str,
    facts: list[str],
    target_words: int,
    *,
    tone: str,
    kind: str,
    use_lm: bool = True,
    domain: str | None = None,
) -> list[str]:
    """Expand thoughtfully via domain-matched outline beats + unique facts + LM/coherence ranker."""
    import random as _rnd

    cur_words = sum(len(p.split()) for p in paragraphs)
    if cur_words >= target_words:
        return paragraphs

    tp = format_topic_phrase(topic, facts=facts)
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

    out = list(paragraphs)
    # Dynamic section/beat loop for longer essays (e.g. 350–1000 words) using domain-matched beats!
    if kind in {"essay", "descriptive_essay", "narrative_essay", "argumentative_essay", "article", "report"} and target_words >= 300:
        eff_domain = domain or classify_essay_domain(topic, facts=facts)
        for sec_title, sec_tpl in _DOMAIN_BEATS.get(eff_domain, _DOMAIN_BEATS["science_nature"]):
            if cur_words + 20 >= target_words:
                break
            beat_txt = f"#### {sec_title}\n\n" + sec_tpl.format(topic=topic, tp=tp)
            insert_at = max(1, len(out) - 1) if len(out) >= 2 else len(out)
            out.insert(insert_at, beat_txt)
            cur_words += len(beat_txt.split())
            used_tokens.append(_content_tokens(beat_txt))
            used_bigrams.update(_bigrams(beat_txt))

    cands: list[tuple[str, str]] = []
    for i, fact in enumerate(facts):
        if all(fact not in p for p in out):
            cands.append((f"fact_{i}", fact))
    for i, tpl in enumerate(COMP_EXPANSION_BANK[bank_key]):
        cands.append((f"bank_{i}", tpl.format(topic=topic, tp=tp, tone=tone)))

    rng = _rnd.Random(f"{kind}:{topic}:{len(out)}")
    from assistant.nonfact.coherence import rank_by_coherence

    while cur_words + 14 < target_words:
        ordered_cands = cands
        if out:
            fresh_pool = [(cid, txt) for cid, txt in cands if cid not in used_ids]
            if len(fresh_pool) >= 2:
                coh_map = dict(rank_by_coherence(out[-1], [txt for _, txt in fresh_pool]))
                ordered_cands = sorted(fresh_pool, key=lambda kv: -coh_map.get(kv[1], 0.0))
        if ranker is not None:
            pick = ranker.pick_best(
                ordered_cands,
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
            break
        cid, sent = pick
        used_ids.add(cid)
        used_tokens.append(_content_tokens(sent))
        used_bigrams.update(_bigrams(sent))
        if len(out) >= 2 and not out[-2].startswith("#### ") and len(out[-2].split()) < 65:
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
        "message_sms": 40,
        "notice": 100,
        "invitation": 85,
        "email": 95,
        "formal_letter": 160,
        "informal_letter": 150,
        "diary_entry": 170,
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
    else:
        target_words = (
            int(sum(ls.approx_band_words) / 2)
            if ls.approx_band_words
            else ls.whole_max_words
        )

    # Reiter & Dale Content Determination:
    # Interpersonal genres (email, SMS, letters, invitations, notices, diary) communicate a
    # speech act (request/apology/leave/delay/invite) and DO NOT dump Wikipedia definitions
    # unless the user explicitly asks to explain facts about the topic!
    explicit_explain_req = bool(
        re.search(r"\b(?:explain\s+(?:the\s+)?topic|include\s+(?:wikipedia\s+)?facts?|with\s+facts?)\b", raw_text, re.IGNORECASE)
    )
    want_facts = spec.kind not in INTERPERSONAL_KINDS or explicit_explain_req
    facts, citations = (
        await fetch_topic_facts(spec.topic, sources, max_sentences=8)
        if want_facts
        else ([], [])
    )
    fact_summary = " ".join(facts[:2]) if facts else ""
    fact_more = " ".join(facts[2:4]) if len(facts) > 2 else ""

    raw_to = spec.to.strip()
    if raw_to and "@" not in raw_to and raw_to.casefold() in {"principal", "editor", "manager", "director", "dean", "mayor", "officer"}:
        raw_to = f"The {raw_to.title()}"
    elif raw_to and raw_to.islower() and "@" not in raw_to:
        raw_to = raw_to.title()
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

    if spec.kind in INTERPERSONAL_KINDS:
        import random as _rnd_ip

        rng_ip = _rnd_ip.Random(f"{spec.kind}:{spec.goal}:{spec.topic}:{len(raw_text)}")
        to_greet = to_name if "@" not in to_name else to_name.split("@", 1)[0].replace(".", " ").title()
        draft_body_paras = compose_interpersonal_body(
            kind=spec.kind,
            topic=spec.topic,
            goal=spec.goal,
            tone=spec.tone,
            to_label=to_greet,
            includes=inc,
            rng=rng_ip,
        )
        if explicit_explain_req and fact_summary:
            draft_body_paras.append(fact_summary)
        if spec.kind != "message_sms" and target_words > sum(len(p.split()) for p in draft_body_paras) + 40:
            draft_body_paras = _expand_to_target(
                draft_body_paras,
                spec.topic,
                facts if explicit_explain_req else [],
                max(75, target_words - 25),
                tone=spec.tone,
                kind=spec.kind,
                use_lm=use_lm,
            )
        draft_obj = DraftArtifact(
            kind=spec.kind,
            topic=spec.topic,
            goal=spec.goal,
            to=[
                f"The {x}" if x.casefold() in {"principal", "editor", "manager", "director", "dean", "mayor", "officer"} else x
                for x in (list(spec.to_list) or ([to_name] if raw_to else []))
            ],
            cc=list(spec.cc_list),
            bcc=list(spec.bcc_list),
            reply_to=spec.reply_to,
            sender=spec.sender,
            subject=spec.subject,
            date=spec.date,
            tone=spec.tone,
            includes=sorted(inc),
            excludes=sorted(exc),
            body_paragraphs=draft_body_paras,
            version=1,
            grounded=bool(facts),
        )
        rendered = render_draft(draft_obj)
        if ls.mode == "compulsory":
            rendered = cap_text_words(rendered, ls.whole_max_words, hard=True)
        elif ls.mode == "approx" and len(rendered.split()) > ls.whole_max_words:
            rendered = cap_text_words(rendered, ls.whole_max_words, hard=False)
        actual_words = len(rendered.split())
        notes = [f"{spec.kind.replace('_', ' ')}", f"goal: {spec.goal.replace('_', ' ')}", f"tone: {spec.tone}", f"{actual_words} words", "draft v1"]
        if draft_obj.cc:
            notes.append(f"Cc: {len(draft_obj.cc)}")
        if draft_obj.bcc:
            notes.append(f"Bcc: {len(draft_obj.bcc)}")
        if ls.mode != "auto":
            notes.append(f"{ls.mode} cap {ls.whole_max_words}w")
        if facts:
            notes.append("topic-grounded via Wikipedia")
        if spec.excludes:
            notes.append("excluded: " + ", ".join(sorted(spec.excludes)))
        return (
            {
                "kind": "composition",
                "comp_type": spec.kind,
                "topic": spec.topic,
                "text": rendered,
                "meta_note": " · ".join(notes),
                "length_spec": ls.to_dict(),
                "grounded": bool(facts),
                "draft": draft_obj.to_dict(),
            },
            citations,
        )

    if spec.kind in {"descriptive_essay", "narrative_essay", "argumentative_essay", "essay", "article", "speech", "report"}:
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
        essay_dom = classify_essay_domain(spec.topic, raw_text, facts)
        body = _expand_to_target(body, spec.topic, facts, max(120, target_words - 20), tone=spec.tone, kind=spec.kind, use_lm=use_lm, domain=essay_dom)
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

    draft_obj = DraftArtifact(
        kind=spec.kind,
        topic=spec.topic,
        goal="explain_topic",
        to=list(spec.to_list),
        cc=list(spec.cc_list),
        bcc=list(spec.bcc_list),
        reply_to=spec.reply_to,
        sender=spec.sender,
        subject=spec.subject,
        date=spec.date,
        tone=spec.tone,
        includes=sorted(inc),
        excludes=sorted(exc),
        body_paragraphs=list(parts),
        version=1,
        grounded=bool(facts),
    )

    return (
        {
            "kind": "composition",
            "comp_type": spec.kind,
            "topic": spec.topic,
            "text": rendered,
            "meta_note": " · ".join(notes),
            "length_spec": ls.to_dict(),
            "grounded": bool(facts),
            "draft": draft_obj.to_dict(),
        },
        citations,
    )
