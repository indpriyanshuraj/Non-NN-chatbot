"""Deep classical reasoning layer (strictly Non-NN, zero LLMs, zero eval()).

Replaces dead-end "I am not sure how to handle that yet" replies with transparent
multi-step deduction combining:
1. Question decomposition into sub-goals (causal, counterfactual, decision, relation,
   quantitative, problem_solving, general_synthesis)
2. Local-first evidence gathering (session_chunks_fts, article_sections FTS5,
   articles_fts, memory_items, active_topic, wordnet_lite) + optional live Wikipedia
3. Symbolic causal/transitive chaining via `SymbolicEngine`
4. Safe arithmetic/ratio evaluation via `safe_eval`
5. Grounded Markdown synthesis with explicit confidence & provenance
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from assistant.nlp.frames import CompositionalFrame, extract_compositional_frame
from assistant.nlp.wordnet_lite import antonyms_for, lookup_senses
from assistant.storage.cache import CacheStore
from assistant.storage.session import SessionStore
from assistant.tools.inference import FactTuple, SymbolicEngine
from assistant.tools.reasoning_engines import (
    CausalEngine,
    DecisionEngine,
    SpatialEngine,
    TemporalEngine,
)
from assistant.tools.safe_expr import safe_eval
from assistant.types import Citation, DiscourseState, SessionState

_STOPWORDS = frozenset(
    {
        "the", "and", "for", "that", "this", "with", "from", "are", "was", "were",
        "have", "has", "had", "not", "but", "what", "when", "where", "which", "who",
        "how", "why", "can", "will", "would", "could", "should", "into", "over", "also",
        "more", "than", "their", "its", "they", "them", "been", "about", "there", "some",
        "very", "such", "does", "did", "give", "tell", "explain", "think", "really",
        "please", "help", "make", "like", "just", "know", "mean", "between", "work",
        "works", "working", "happens", "happen", "instead", "suppose", "assume", "better",
        "best", "choose", "pick", "versus", "compare", "all", "every", "each", "any",
        "disappeared", "stopped", "ended", "failed", "doubled", "tripled", "changed",
        "receiving", "halted", "survive", "keep", "going", "located", "inside", "part",
    }
)

_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
_CAUSAL_PAT = re.compile(
    r"\b([A-Za-z][A-Za-z0-9\s\-]{2,36}?)\s+(causes?|leads?\s+to|results?\s+in|triggers?|produces?|creates?|increases?|reduces?|prevents?|requires?|needs?)\s+([A-Za-z][A-Za-z0-9\s\-]{2,42})",
    re.IGNORECASE,
)
_ISA_PAT = re.compile(
    r"\b([A-Za-z][A-Za-z0-9\s\-]{2,28}?)\s+is\s+(?:a|an)\s+(?:type\s+of\s+|kind\s+of\s+|form\s+of\s+)?([A-Za-z][A-Za-z0-9\s\-]{2,32})",
    re.IGNORECASE,
)
_LOCATED_EDGE_PAT = re.compile(
    r"\b([A-Z][A-Za-z]{2,24}(?:\s+[A-Z][A-Za-z]{2,24})?)\s+is\s+(?:a\s+)?(?:city|town|port|state|province|region|country|village|district|capital|river|mountain)?\s*(?:located\s+|situated\s+)?(?:in|of)\s+(?:(?:western|eastern|northern|southern|central|north|south|east|west)\s+)?([A-Z][A-Za-z]{2,24}(?:\s+[A-Z][A-Za-z]{2,24})?)"
)
_DECISION_RE = re.compile(
    r"\b(?:should\s+(?:i|we)\s+(?:use|choose|pick|buy|learn|switch\s+to|go\s+with)?\s*(.+?)\s+or\s+([^?.!]+)"
    r"|between\s+(.+?)\s+and\s+([^,?.!]+),\s*which\s+(?:should\s+(?:i|we)\s+\w+|is\s+better)"
    r"|which\s+is\s+better[,:\s]+(.+?)\s+or\s+([^?.!]+)"
    r"|(.+?)\s+(?:vs\.?|versus)\s+([^?.!]+))",
    re.IGNORECASE,
)
_RELATION_RE = re.compile(
    r"\b(?:how\s+(?:is|are)\s+(.+?)\s+(?:related|connected|linked)\s+to\s+([^?.!]+)"
    r"|connection\s+between\s+(.+?)\s+and\s+([^?.!]+)"
    r"|relationship\s+between\s+(.+?)\s+and\s+([^?.!]+))",
    re.IGNORECASE,
)
_CRITERIA_HINTS: dict[str, tuple[str, ...]] = {
    "cost": ("cheap", "cost", "price", "budget", "affordable", "expensive", "free", "bill", "money"),
    "speed": ("fast", "quick", "latency", "speed", "instant", "slow", "time"),
    "reliability": ("reliable", "stable", "safe", "secure", "durable", "offline", "error"),
    "simplicity": ("simple", "easy", "beginner", "maintain", "clean", "readable"),
    "scale": ("scale", "large", "heavy", "capacity", "performance", "power", "efficiency"),
    "environment": ("clean", "green", "carbon", "emission", "solar", "renewable", "pollution"),
}
_PCT_OF_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%\s*of\s*(\d+(?:\.\d+)?)", re.IGNORECASE)


@dataclass
class ReasoningResult:
    answer: str
    mode: str
    concepts: list[str] = field(default_factory=list)
    sub_goals: list[str] = field(default_factory=list)
    evidence_sources: list[str] = field(default_factory=list)
    rules_fired: list[str] = field(default_factory=list)
    derived_facts: list[str] = field(default_factory=list)
    citations: list[Citation] = field(default_factory=list)
    confidence: float = 0.0
    grounded: bool = False
    answer_status: str = "derived"  # verified | derived | unverified
    frame: dict[str, object] = field(default_factory=dict)


def _merge_frame_concepts(frame: CompositionalFrame, base_concepts: list[str]) -> list[str]:
    """Ensure structured frame fields (`entity`, `secondary_entity`, `subject`) lead retrieval."""
    prioritized: list[str] = []
    seen: set[str] = set()

    def _add_phrase(phrase: str) -> None:
        cleaned = phrase.strip(" ,.?!")
        if not cleaned:
            return
        if len(cleaned.split()) <= 3 and cleaned.casefold() not in _STOPWORDS:
            key = cleaned.casefold()
            if key not in seen:
                seen.add(key)
                prioritized.append(cleaned)
        for tok in re.findall(r"[A-Za-z][A-Za-z0-9_\-]{2,}", cleaned):
            low = tok.casefold()
            if low in _STOPWORDS or low in seen:
                continue
            seen.add(low)
            prioritized.append(tok)

    if frame.entity:
        _add_phrase(frame.entity)
    if frame.secondary_entity:
        _add_phrase(frame.secondary_entity)
    if frame.subject and frame.subject.casefold() != frame.entity.casefold():
        _add_phrase(frame.subject)
    for tok in base_concepts:
        low = tok.casefold()
        if low not in seen:
            seen.add(low)
            prioritized.append(tok)
    return prioritized[:10]


def _extract_located_edges(snippets: list[tuple[str, str]]) -> list[tuple[str, str]]:
    edges: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for _, text in snippets:
        for m in _LOCATED_EDGE_PAT.finditer(text):
            a = m.group(1).strip()
            b = m.group(2).strip()
            if a.casefold() == b.casefold():
                continue
            key = (a.casefold(), b.casefold())
            if key not in seen:
                seen.add(key)
                edges.append((a, b))
    return edges


def _find_event_year(event_name: str, snippets: list[tuple[str, str]]) -> int | None:
    """Find a grounded 4-digit year attached specifically to `event_name` in snippets."""
    target_tokens = [
        t
        for t in re.findall(r"[A-Za-z0-9]+", event_name)
        if t.casefold() not in _STOPWORDS and (len(t) >= 2 or t.upper() in {"I", "V", "X"})
    ]
    if not target_tokens:
        return None
    want_end = bool(re.search(r"\b(?:end|ended|ends|finish|finished|closed|over)\b", event_name, re.IGNORECASE))
    token_pats = [re.compile(rf"\b{re.escape(t)}\b", re.IGNORECASE) for t in target_tokens]
    best_score = -1.0
    best_year: int | None = None
    for src, block in snippets:
        title_part = ""
        if src.lower().startswith(("wikipedia:", "article_section:", "articles_fts:")):
            title_part = src.split(":", 1)[1].split("#", 1)[0]
        for sent in _SENT_SPLIT_RE.split(re.sub(r"\s+", " ", block).strip()):
            years = [int(y) for y in re.findall(r"\b(1[0-9]{3}|20[0-9]{2})\b", sent)]
            if not years:
                continue
            sent_hits = sum(1 for p in token_pats if p.search(sent))
            title_hits = sum(1 for p in token_pats if title_part and p.search(title_part))
            # Reward exact title match heavily so "World War I" never collides with "World War II".
            exact_title_bonus = 0.0
            if title_part:
                t_norm = re.sub(r"\s+", " ", title_part.strip().casefold())
                ev_core = re.sub(
                    r"\s+(?:start|started|began|begin|end|ended|was|were|patented|founded|happened).*$",
                    "",
                    event_name.strip().casefold(),
                ).strip()
                if t_norm == ev_core:
                    exact_title_bonus = 5.0
                elif len(ev_core) >= 4 and t_norm in ev_core:
                    exact_title_bonus = 2.0
            score = sent_hits + title_hits * 1.5 + exact_title_bonus
            if (sent_hits + title_hits) <= 0:
                continue
            chosen = years[-1] if (want_end and len(years) >= 2) else years[0]
            if score > best_score:
                best_score = score
                best_year = chosen
    return best_year


def _extract_concepts(text: str, active_topic: str = "") -> list[str]:
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9_\-]{2,}", text)
    out: list[str] = []
    seen: set[str] = set()
    for tok in tokens:
        low = tok.casefold()
        if low in _STOPWORDS or low in seen:
            continue
        seen.add(low)
        out.append(tok)
        if len(out) >= 8:
            break
    if not out and active_topic:
        out.append(active_topic)
    return out


def classify_reasoning_mode(text: str) -> str:
    low = text.strip().casefold()
    frame = extract_compositional_frame(text)
    if frame.question == "temporal_order":
        return "temporal"
    if frame.question == "spatial_containment":
        return "spatial"
    if frame.question == "importance":
        return "causal"
    if re.search(r"\b(?:what\s+(?:happens\s+)?if|suppose\b|imagine\b|if\s+.+\s+(?:stopped|disappeared|doubled|tripled|failed|ended|halted))\b", low):
        return "counterfactual"
    if _DECISION_RE.search(text) or re.search(r"\bshould\s+(?:i|we)\b", low) or frame.question == "decision_tradeoff":
        return "decision"
    if _RELATION_RE.search(text) or re.search(r"\b(?:related\s+to|connected\s+to|difference\s+between)\b", low):
        return "relation"
    if len(_PCT_OF_RE.findall(text)) >= 1 or (
        len(re.findall(r"\d+(?:\.\d+)?", text)) >= 2
        and re.search(r"\b(?:more|less|bigger|smaller|faster|slower|ratio|total|remaining|left|vs|compare|percent|%)\b", low)
    ):
        return "quantitative"
    if re.search(r"\b(?:why\b|what\s+causes?|reason\s+(?:behind|for)|how\s+come|leads?\s+to)\b", low):
        return "causal"
    if re.search(r"\b(?:fix|debug|troubleshoot|not\s+working|broken|crash|error|plan|improve|reduce|solve|strategy|approach|steps?\s+to)\b", low):
        return "problem_solving"
    return "general_synthesis"


def _build_reasoning_engine() -> SymbolicEngine:
    eng = SymbolicEngine(max_depth=4)

    def causal_transitivity(facts: list[FactTuple]) -> list[FactTuple]:
        causal_rels = {"causes", "leads_to", "triggers", "produces", "increases", "reduces"}
        edges = [f for f in facts if f.relation in causal_rels]
        out: list[FactTuple] = []
        for a in edges:
            for b in edges:
                a_val = a.value.casefold()
                b_ent = b.entity.casefold()
                if a.entity.casefold() == b.value.casefold():
                    continue
                if a_val == b_ent or (len(a_val) >= 5 and (a_val in b_ent or b_ent in a_val)):
                    out.append(
                        FactTuple(
                            a.entity,
                            "indirectly_causes",
                            b.value,
                            "rule_derived",
                            round(min(a.confidence, b.confidence) * 0.85, 3),
                        )
                    )
        return out

    def dependency_failure(facts: list[FactTuple]) -> list[FactTuple]:
        req_edges = [f for f in facts if f.relation in {"requires", "needs"}]
        stopped = {f.value.casefold() for f in facts if f.relation == "hypothetical_removed"}
        out: list[FactTuple] = []
        for req in req_edges:
            if any(st in req.value.casefold() or req.value.casefold() in st for st in stopped):
                out.append(
                    FactTuple(
                        req.entity,
                        "likely_disrupted_if_missing",
                        req.value,
                        "rule_derived",
                        round(req.confidence * 0.82, 3),
                    )
                )
        return out

    def taxonomy_transitivity(facts: list[FactTuple]) -> list[FactTuple]:
        isa = [f for f in facts if f.relation == "is_a"]
        out: list[FactTuple] = []
        for a in isa:
            for b in isa:
                if a.value.casefold() == b.entity.casefold() and a.entity.casefold() != b.value.casefold():
                    out.append(
                        FactTuple(
                            a.entity,
                            "is_a",
                            b.value,
                            "rule_derived",
                            round(min(a.confidence, b.confidence) * 0.9, 3),
                        )
                    )
        return out

    eng.rules.extend(
        [
            ("causal_transitivity", causal_transitivity),
            ("dependency_failure", dependency_failure),
            ("taxonomy_transitivity", taxonomy_transitivity),
        ]
    )
    return eng


_REASON_ENGINE = _build_reasoning_engine()


def _extract_facts_from_snippets(snippets: list[tuple[str, str]], *, default_conf: float = 0.78) -> list[FactTuple]:
    facts: list[FactTuple] = []
    seen: set[tuple[str, str, str]] = set()
    for src, text in snippets:
        for m in _CAUSAL_PAT.finditer(text):
            ent = re.sub(
                r"^(?:and|but|or|so|then|which|that|while|also|yet|because|when|if)\s+",
                "",
                " ".join(m.group(1).split()[-3:]).strip(),
                flags=re.IGNORECASE,
            ).strip()
            ent = re.sub(
                r"^(?:and|but|or|so|then|which|that|while|also)\s+",
                "",
                ent,
                flags=re.IGNORECASE,
            ).strip()
            verb_raw = m.group(2).casefold()
            rel = (
                "requires"
                if verb_raw.startswith(("require", "need"))
                else "reduces"
                if verb_raw.startswith(("reduce", "prevent"))
                else "increases"
                if verb_raw.startswith("increase")
                else "causes"
            )
            val = " ".join(m.group(3).split()[:4]).strip(" .,;:")
            val = re.sub(r"\s+(?:and|but|or|which|that)$", "", val, flags=re.IGNORECASE).strip()
            if len(ent) < 3 or len(val) < 3:
                continue
            ft = FactTuple(ent, rel, val, src, default_conf)
            if ft.key() not in seen:
                seen.add(ft.key())
                facts.append(ft)
        for m in _ISA_PAT.finditer(text):
            ent = " ".join(m.group(1).split()[-2:]).strip()
            val = " ".join(m.group(2).split()[:3]).strip(" .,;:")
            if len(ent) < 3 or len(val) < 3:
                continue
            ft = FactTuple(ent, "is_a", val, src, default_conf)
            if ft.key() not in seen:
                seen.add(ft.key())
                facts.append(ft)
        if len(facts) >= 24:
            break
    return facts


def _collect_local_evidence(
    query: str,
    concepts: list[str],
    *,
    session: SessionState,
    session_store: SessionStore | None,
    cache: CacheStore | None,
    discourse: DiscourseState | None,
) -> tuple[list[tuple[str, str]], list[Citation], list[str], list[str]]:
    """Gather grounded snippets across session files, article_sections, articles_fts, memory & WordNet."""
    snippets: list[tuple[str, str]] = []
    citations: list[Citation] = []
    sources_used: list[str] = []
    wn_notes: list[str] = []
    search_q = " ".join(concepts) or query

    # 1. Session uploaded files (FTS5).
    if session_store is not None:
        try:
            frows = session_store.search_file_chunks(session.session_id, search_q, limit=4)
            for r in frows:
                body = str(r.get("body") or "").strip()
                if not body:
                    continue
                tag = f"session_file:{r['file_name']}"
                snippets.append((tag, body))
                citations.append(
                    Citation(
                        source=tag,
                        title=f"{r['file_name']} (L{r['start_line']}-L{r['end_line']})",
                        snippet=body[:180],
                    )
                )
            if frows:
                sources_used.append("session_files")
        except Exception:
            pass

    # 2. Cached article_sections FTS5 (P3).
    if cache is not None:
        try:
            srows = cache.search_article_sections(search_q, limit=6)
            for r in srows:
                body = str(r.get("body") or "").strip()
                if not body:
                    continue
                tag = f"article_section:{r['title']}#{r['heading']}"
                snippets.append((tag, body))
                citations.append(
                    Citation(
                        source="article_sections",
                        title=f"{r['title']} — {r['heading']}",
                        url=str(r.get("url") or ""),
                        snippet=body[:180],
                    )
                )
            if srows:
                sources_used.append("article_sections")
        except Exception:
            pass

        # 3. Cached lead summaries (articles_fts).
        if len(snippets) < 3:
            try:
                arows = cache.search_articles(search_q, limit=3)
                for r in arows:
                    body = str(r.get("body") or "").strip()
                    if body:
                        snippets.append((f"articles_fts:{r['title']}", body))
                        citations.append(
                            Citation(source="articles_fts", title=str(r["title"]), snippet=body[:180])
                        )
                if arows:
                    sources_used.append("articles_fts")
            except Exception:
                pass

    # 4. Structured session memories relevant to the question.
    if session_store is not None:
        try:
            mems = session_store.search_memories(session.session_id, search_q, limit=4)
            relevant_m = [
                m for m in mems
                if any(c.casefold() in f"{m.key} {m.value}".casefold() for c in concepts)
            ]
            for m in relevant_m:
                snippets.append(("memory_items", f"{m.key} is {m.value}."))
            if relevant_m:
                sources_used.append("memory_items")
        except Exception:
            pass

    # 5. Active discourse topic summary if referenced implicitly.
    if discourse and discourse.active_topic and discourse.active_topic.last_artifact:
        art_txt = str(discourse.active_topic.last_artifact.get("text_preview") or "").strip()
        if art_txt and (
            discourse.active_topic.topic.casefold() in query.casefold()
            or re.search(r"\b(?:it|this|that|they|them|above)\b", query.casefold())
        ):
            snippets.append((f"discourse:{discourse.active_topic.topic}", art_txt[:600]))
            sources_used.append("discourse_context")

    # 6. WordNet-lite lexical taxonomy / definition hints (always offline; skip raw code snippets!).
    is_code_like = bool(re.search(r"__\w+__|\)\.\w+\(|\(\s*['\"]", query))
    if not is_code_like:
        for c in concepts[:4]:
            senses = lookup_senses(c.casefold())
            if senses:
                s0 = senses[0]
                ants = sorted(antonyms_for(c.casefold()))
                parts = [f"**{c}**: {s0.gloss}"]
                if s0.hypernyms:
                    parts.append(f"broader category: {', '.join(s0.hypernyms[:3])}")
                if s0.synonyms:
                    parts.append(f"related: {', '.join(s0.synonyms[:3])}")
                if ants:
                    parts.append(f"opposite: {', '.join(ants[:2])}")
                wn_notes.append("; ".join(parts))
                snippets.append(("wordnet_lite", f"{c} is a {s0.hypernyms[0]}." if s0.hypernyms else s0.gloss))
        if wn_notes:
            sources_used.append("wordnet_lite")

    return snippets, citations[:6], list(dict.fromkeys(sources_used)), wn_notes


def _extract_decision_options(text: str) -> tuple[str, str] | None:
    m = _DECISION_RE.search(text)
    if not m:
        return None
    groups = [g for g in m.groups() if g]
    if len(groups) < 2:
        return None
    left = re.sub(r"\s+(?:for|with|when|in|on|at)\s+.*$", "", groups[0].strip(), flags=re.IGNORECASE).strip(" ,?")
    right = re.sub(r"\s+(?:for|with|when|in|on|at)\s+.*$", "", groups[1].strip(), flags=re.IGNORECASE).strip(" ,?")
    if left and right:
        return left[:48], right[:48]
    return None


def _pick_relevant_sentences(snippets: list[tuple[str, str]], concepts: list[str], *, limit: int = 5) -> list[str]:
    scored: list[tuple[float, str]] = []
    seen: set[str] = set()
    c_low = {c.casefold() for c in concepts}
    for src, block in snippets:
        for sent in _SENT_SPLIT_RE.split(re.sub(r"\s+", " ", block).strip()):
            s = sent.strip()
            if len(s) < 20 or len(s.split()) < 4:
                continue
            key = s.casefold()
            if key in seen:
                continue
            seen.add(key)
            w_low = set(re.findall(r"[a-z0-9]{3,}", key))
            overlap = len(c_low & w_low)
            if overlap == 0 and len(snippets) > 2:
                continue
            bonus = 0.5 if src.startswith(("session_file", "article_section")) else 0.0
            scored.append((overlap + bonus, s))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [s for _, s in scored[:limit]]


def _try_quantitative_reasoning(text: str) -> list[str]:
    notes: list[str] = []
    for pct, base in _PCT_OF_RE.findall(text):
        res = safe_eval(f"({pct} / 100) * {base}")
        if res.ok:
            notes.append(f"`{pct}%` of `{base}` = **`{res.value}`** (`{pct}/100 × {base}`)")
    return notes


async def deep_reason(
    query: str,
    *,
    session: SessionState,
    session_store: SessionStore | None = None,
    cache: CacheStore | None = None,
    discourse: DiscourseState | None = None,
    sources: Any | None = None,
) -> ReasoningResult:
    """Perform transparent multi-step classical reasoning without neural networks."""
    clean_q = query.strip()
    active_topic = discourse.active_topic.topic if (discourse and discourse.active_topic) else ""
    frame = extract_compositional_frame(clean_q)
    mode = classify_reasoning_mode(clean_q)
    base_concepts = _extract_concepts(clean_q, active_topic=active_topic)
    concepts = _merge_frame_concepts(frame, base_concepts)
    sub_goals = [
        f"decompose:{mode}",
        f"frame:{frame.question}",
        f"gather_evidence:{','.join(concepts[:4]) or 'none'}",
        f"engines:{','.join(frame.required_reasoning) or 'symbolic'}",
        "synthesize_grounded_reply",
    ]

    snippets, citations, sources_used, wn_notes = _collect_local_evidence(
        clean_q,
        concepts,
        session=session,
        session_store=session_store,
        cache=cache,
        discourse=discourse,
    )

    # For spatial containment or temporal ordering, ensure secondary entity evidence is also pulled locally.
    if cache is not None and frame.secondary_entity:
        for ent in (frame.entity, frame.secondary_entity):
            if not ent:
                continue
            try:
                erows = cache.search_article_sections(ent, limit=3)
                for r in erows:
                    body = str(r.get("body") or "").strip()
                    tag = f"article_section:{r['title']}#{r['heading']}"
                    if body and not any(s == tag for s, _ in snippets):
                        snippets.append((tag, body))
                        citations.append(
                            Citation(
                                source="article_sections",
                                title=f"{r['title']} — {r['heading']}",
                                url=str(r.get("url") or ""),
                                snippet=body[:180],
                            )
                        )
                        if "article_sections" not in sources_used:
                            sources_used.append("article_sections")
            except Exception:
                pass
        # Follow one hop of located_in containment locally (e.g., Surat -> Gujarat -> India).
        if mode == "spatial":
            for _, nxt in _extract_located_edges(snippets)[:4]:
                if any(nxt.casefold() in s.casefold() for s, _ in snippets):
                    continue
                try:
                    hrows = cache.search_article_sections(nxt, limit=2)
                    for r in hrows:
                        body = str(r.get("body") or "").strip()
                        tag = f"article_section:{r['title']}#{r['heading']}"
                        if body and not any(s == tag for s, _ in snippets):
                            snippets.append((tag, body))
                            citations.append(
                                Citation(
                                    source="article_sections",
                                    title=f"{r['title']} — {r['heading']}",
                                    url=str(r.get("url") or ""),
                                    snippet=body[:180],
                                )
                            )
                except Exception:
                    pass

    # Optional live retrieval when online sources are enabled and local evidence is sparse.
    # NEVER hit Wikipedia for quantitative word problems ("2 apple... left") or greetings ("hello alice@gmail.com")!
    is_greeting_msg = bool(re.match(r"^\s*(?:hi|hello|hey|namaste|good\s+(?:morning|afternoon|evening))\b", clean_q, re.IGNORECASE))
    if (
        len(snippets) < 2
        and mode != "quantitative"
        and not is_greeting_msg
        and sources is not None
        and getattr(sources, "wikipedia", None) is not None
        and concepts
    ):
        wiki = sources.wikipedia
        try:
            q_live = " ".join(concepts[:3])
            hits = await wiki.search(q_live, limit=2)
            for hit in hits[:2]:
                title = str(hit.get("title") or "").strip()
                if not title:
                    continue
                ext = await wiki.extract(title, chars=3000)
                if ext and ext.get("extract"):
                    snippets.append((f"wikipedia:{title}", str(ext["extract"])))
                    citations.append(ext["citation"])
                    sources_used.append("wikipedia_live")
        except Exception:
            pass

    # Extract fact tuples & run bounded symbolic forward chaining (depth 4).
    facts = _extract_facts_from_snippets(snippets)
    if mode == "counterfactual":
        removed_target = frame.condition.split("=", 1)[0].strip() if "=" in frame.condition else ""
        if removed_target and removed_target.casefold() != "state":
            facts.append(FactTuple("scenario", "hypothetical_removed", removed_target, "user_explicit", 0.9))
        elif frame.entity:
            facts.append(FactTuple("scenario", "hypothetical_removed", frame.entity, "user_explicit", 0.9))
        elif concepts:
            facts.append(FactTuple("scenario", "hypothetical_removed", concepts[0], "user_explicit", 0.9))
    inf = _REASON_ENGINE.forward_chain(facts) if facts else None
    derived_lines = [
        f"- `{d.entity}` **{d.relation.replace('_', ' ')}** `{d.value}` *(derived, conf `{d.confidence:.2f}`)*"
        for d in (inf.derived[:5] if inf else [])
    ]
    fired = list(inf.fired_rules) if inf else []

    # Specialised CausalEngine multi-hop chaining with explicit uncertainty attenuation.
    causal_edges = [
        (f.entity, f.value, f.confidence)
        for f in facts
        if f.relation in {"causes", "leads_to", "triggers", "produces", "increases", "reduces"}
    ]
    causal_chains = CausalEngine.chain_indirect(causal_edges, max_hops=3) if causal_edges else []
    if causal_chains:
        fired = list(dict.fromkeys(fired + ["causal_engine_chain"]))
        for src_c, dst_c, c_conf, path_c in causal_chains[:4]:
            chain_str = " → ".join(f"`{p}`" for p in path_c)
            line = f"- {chain_str} *(indirect causal chain, attenuated conf `{c_conf:.2f}`)*"
            if line not in derived_lines:
                derived_lines.append(line)

    # Specialised TemporalEngine & SpatialEngine dispatches (strictly from retrieved evidence).
    specialized_out = None
    if mode == "temporal" and frame.entity and frame.secondary_entity:
        ya = _find_event_year(frame.entity, snippets)
        yb = _find_event_year(frame.secondary_entity, snippets)
        specialized_out = TemporalEngine.compare_events(frame.entity, ya, frame.secondary_entity, yb)
        if specialized_out is not None:
            fired = list(dict.fromkeys(fired + ["temporal_engine"]))
    elif mode == "spatial" and frame.entity and frame.secondary_entity:
        sp_edges = _extract_located_edges(snippets)
        specialized_out = SpatialEngine.check_containment(frame.entity, frame.secondary_entity, sp_edges)
        if specialized_out is not None:
            fired = list(dict.fromkeys(fired + ["spatial_engine"]))

    quant_notes = _try_quantitative_reasoning(clean_q) if mode == "quantitative" else []
    evidence_sents = _pick_relevant_sentences(snippets, concepts, limit=5)

    # Build grounded, natural Markdown reasoning response.
    sections: list[str] = []
    grounded = bool(evidence_sents or wn_notes or derived_lines or quant_notes or specialized_out)
    answer_status = "unverified"

    if specialized_out is not None:
        sections.append(specialized_out.summary)
        if specialized_out.steps:
            sections.append("*(Steps: " + " ".join(specialized_out.steps) + ")*")
        answer_status = specialized_out.status

    if mode == "decision":
        opts = (frame.options[0], frame.options[1]) if len(frame.options) >= 2 else _extract_decision_options(clean_q)
        low_q = clean_q.casefold()
        criteria = (
            list(frame.constraints)
            or [name for name, kws in _CRITERIA_HINTS.items() if any(kw in low_q for kw in kws)]
            or ["cost", "reliability", "simplicity", "scale"]
        )
        if opts:
            a, b = opts
            dec_out = DecisionEngine.evaluate(a, b, criteria)
            fired = list(dict.fromkeys(fired + ["decision_engine"]))
            sections.append(f"**Reasoning through `{a}` vs `{b}`:**\n\n{dec_out.summary}")
            answer_status = dec_out.status
            grounded = bool(evidence_sents)

    if mode == "quantitative" and quant_notes:
        sections.append("**Step-by-step calculation:**\n" + "\n".join(f"- {q}" for q in quant_notes))
        answer_status = "derived"

    if mode == "problem_solving" and not evidence_sents:
        topic_lbl = ", ".join(f"`{c}`" for c in concepts[:4]) or "this issue"
        sections.append(
            f"**Structured diagnostic reasoning for {topic_lbl}:**\n"
            "1. **Isolate the symptom:** note what exact input or step triggers the failure versus when it works.\n"
            "2. **Check the latest change:** inspect recent edits, configs, versions, or dependencies tied to the failing layer.\n"
            "3. **Test one hypothesis at a time:** reproduce with the smallest possible case so cause and effect stay clear.\n"
            "4. **Verify after fixing:** re-run the original case plus one edge case to confirm no regression."
        )
        grounded = True
        answer_status = "derived"

    if evidence_sents and mode != "decision" and specialized_out is None:
        # Render natural conversational paragraphs (2 sentences each) instead of a robotic header+bullet dump.
        paras = [
            " ".join(evidence_sents[i : i + 2])
            for i in range(0, len(evidence_sents), 2)
        ]
        lead_lbl = frame.entity or " ".join(concepts[:2]) or "this"
        if frame.question == "importance" and frame.subject:
            sections.append(f"On why **{lead_lbl}** mattered for **{frame.subject}**:\n\n" + "\n\n".join(paras))
        elif mode in {"causal", "counterfactual"} and len(evidence_sents) >= 2:
            sections.append(f"Looking at what is known about **{lead_lbl}**:\n\n" + "\n\n".join(paras))
        else:
            sections.append("\n\n".join(paras))
        if citations and mode not in {"counterfactual", "decision"}:
            answer_status = "verified"
        elif answer_status == "unverified":
            answer_status = "derived"

    if wn_notes:
        sections.append("**Concept definitions & taxonomy (WordNet):**\n" + "\n".join(f"- {w}" for w in wn_notes))
        if answer_status == "unverified" and mode != "decision":
            answer_status = "derived"

    if derived_lines:
        caveat = " *(Note: correlation in source text does not prove causation; multi-hop chains reduce confidence.)*" if causal_chains else ""
        sections.append("**Deduced relations (symbolic forward chaining):**\n" + "\n".join(derived_lines) + caveat)
        if answer_status != "verified":
            answer_status = "derived"

    if mode == "counterfactual" and not derived_lines:
        target_c = frame.entity or (concepts[0] if concepts else "this factor")
        affected_c = f"**{frame.subject}**" if (frame.subject and frame.subject.casefold() != target_c.casefold()) else "downstream processes"
        cond_note = f" (`{frame.condition}`)" if frame.condition else ""
        sections.append(
            f"### Counterfactual Analysis: What if `{target_c}` Changed{cond_note}?\n\n"
            f"- **First-order impact:** {affected_c} that directly rely on **{target_c}** would stall, drop sharply, or shift to existing forks/substitutes.\n"
            "- **Second-order ripple:** adjacent ecosystems and users connected to those outputs would need buffering, community maintenance, or replacement.\n"
            "- **Evidence status:** structured hypothetical deduction (no direct causal rule matched locally). Paste notes or `@filename` to chain domain-specific dependencies."
        )
        grounded = bool(evidence_sents)
        if not evidence_sents:
            answer_status = "unverified"
        else:
            answer_status = "derived"

    if not sections:
        c_list = ", ".join(f"`{c}`" for c in concepts[:4]) or "that phrase"
        checked = "session files, cached article sections, lead summaries, memories, WordNet, and symbolic rules"
        sections.append(
            f"I broke this down as a **{mode.replace('_', ' ')}** question around {c_list} and checked {checked}.\n\n"
            "No directly grounded facts matched locally yet, so I won't fabricate a claim. "
            "To reason deeper on it, you can:\n"
            "- Paste a short passage or `@filename` with the context and I'll analyze causes, pros/cons, and trade-offs.\n"
            "- Switch to an online profile (or re-ask with specific concepts like `X vs Y`, `pros of X`, or `why does X cause Y`)."
        )
        conf = 0.35
        answer_status = "unverified"
    else:
        conf = (
            specialized_out.confidence
            if specialized_out is not None
            else (
                0.80 if (citations and derived_lines) else (
                    0.74 if citations else (
                        0.64 if quant_notes else (
                            0.58 if evidence_sents or wn_notes else 0.45
                        )
                    )
                )
            )
        )
    if sources_used and not grounded:
        sections.append(f"*(reasoning mode: `{mode}` · status: `{answer_status}` · checked: {', '.join(sources_used)})*")
    elif mode in {"decision", "counterfactual", "problem_solving", "temporal", "spatial"} and not evidence_sents:
        sections.append(f"*(reasoning mode: `{mode}` · status: `{answer_status}` · classical structured deduction)*")

    return ReasoningResult(
        answer="\n\n".join(sections),
        mode=mode,
        concepts=concepts,
        sub_goals=sub_goals,
        evidence_sources=list(dict.fromkeys(sources_used)),
        rules_fired=fired,
        derived_facts=[f"{d.entity} {d.relation} {d.value}" for d in (inf.derived[:5] if inf else [])],
        citations=citations[:6],
        confidence=conf,
        grounded=grounded,
        answer_status=answer_status,
        frame=frame.to_dict(),
    )
