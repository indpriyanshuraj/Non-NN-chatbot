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

from assistant.nlp.wordnet_lite import lookup_senses
from assistant.storage.cache import CacheStore
from assistant.storage.session import SessionStore
from assistant.tools.inference import FactTuple, SymbolicEngine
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
_DECISION_RE = re.compile(
    r"\b(?:should\s+(?:i|we)\s+(?:use|choose|pick|buy|learn|switch\s+to|go\s+with)?\s*(.+?)\s+or\s+([^?.!]+)"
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
    if re.search(r"\b(?:what\s+(?:happens\s+)?if|suppose\b|imagine\b|if\s+.+\s+(?:stopped|disappeared|doubled|tripled|failed|ended))\b", low):
        return "counterfactual"
    if _DECISION_RE.search(text) or re.search(r"\bshould\s+(?:i|we)\b", low):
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
            ent = " ".join(m.group(1).split()[-3:]).strip()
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

    # 6. WordNet-lite lexical taxonomy / definition hints (always offline!).
    for c in concepts[:4]:
        senses = lookup_senses(c.casefold())
        if senses:
            s0 = senses[0]
            parts = [f"**{c}**: {s0.definition}"]
            if s0.hypernyms:
                parts.append(f"broader category: {', '.join(s0.hypernyms[:3])}")
            if s0.synonyms:
                parts.append(f"related: {', '.join(s0.synonyms[:3])}")
            if s0.antonyms:
                parts.append(f"opposite: {', '.join(s0.antonyms[:2])}")
            wn_notes.append("; ".join(parts))
            snippets.append(("wordnet_lite", f"{c} is a {s0.hypernyms[0]}." if s0.hypernyms else s0.definition))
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
    mode = classify_reasoning_mode(clean_q)
    concepts = _extract_concepts(clean_q, active_topic=active_topic)
    sub_goals = [
        f"decompose:{mode}",
        f"gather_evidence:{','.join(concepts[:4]) or 'none'}",
        "symbolic_inference",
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
    if mode == "counterfactual" and concepts:
        facts.append(FactTuple("scenario", "hypothetical_removed", concepts[0], "user_explicit", 0.9))
    inf = _REASON_ENGINE.forward_chain(facts) if facts else None
    derived_lines = [
        f"- `{d.entity}` **{d.relation.replace('_', ' ')}** `{d.value}` *(derived, conf `{d.confidence:.2f}`)*"
        for d in (inf.derived[:5] if inf else [])
    ]
    fired = list(inf.fired_rules) if inf else []

    quant_notes = _try_quantitative_reasoning(clean_q) if mode == "quantitative" else []
    evidence_sents = _pick_relevant_sentences(snippets, concepts, limit=5)

    # Build grounded, natural Markdown reasoning response.
    sections: list[str] = []
    grounded = bool(evidence_sents or wn_notes or derived_lines or quant_notes)

    if mode == "decision":
        opts = _extract_decision_options(clean_q)
        low_q = clean_q.casefold()
        criteria = [
            name for name, kws in _CRITERIA_HINTS.items() if any(kw in low_q for kw in kws)
        ] or ["cost", "reliability", "simplicity", "scale"]
        if opts:
            a, b = opts
            sections.append(f"**Reasoning through `{a}` vs `{b}`:**")
            table_rows = [
                f"| Criterion | `{a}` | `{b}` |",
                "|---|---|---|",
            ]
            for crit in criteria[:4]:
                hits_a = [s for s in evidence_sents if a.casefold() in s.casefold() and any(kw in s.casefold() for kw in _CRITERIA_HINTS.get(crit, ()))]
                hits_b = [s for s in evidence_sents if b.casefold() in s.casefold() and any(kw in s.casefold() for kw in _CRITERIA_HINTS.get(crit, ()))]
                col_a = hits_a[0][:70] if hits_a else "Check constraints / evidence"
                col_b = hits_b[0][:70] if hits_b else "Check constraints / evidence"
                table_rows.append(f"| **{crit.title()}** | {col_a} | {col_b} |")
            sections.append("\n".join(table_rows))
            sections.append(
                f"**How to decide:** Rank **{', '.join(criteria[:3])}** first — "
                f"choose **`{a}`** if it directly satisfies your top constraint with fewer trade-offs, "
                f"or **`{b}`** if you need the complementary strength. "
                "Share your priority (budget, speed, offline use, or durability) and I'll weigh them specifically."
            )
            grounded = True

    if mode == "quantitative" and quant_notes:
        sections.append("**Step-by-step calculation:**\n" + "\n".join(f"- {q}" for q in quant_notes))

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

    if evidence_sents and mode != "decision":
        # Render natural conversational paragraphs (2 sentences each) instead of a robotic header+bullet dump.
        paras = [
            " ".join(evidence_sents[i : i + 2])
            for i in range(0, len(evidence_sents), 2)
        ]
        if mode in {"causal", "counterfactual"} and len(evidence_sents) >= 2:
            sections.append(f"Looking at what is known about **{' '.join(concepts[:2]) or 'this'}**:\n\n" + "\n\n".join(paras))
        else:
            sections.append("\n\n".join(paras))

    if wn_notes:
        sections.append("**Concept definitions & taxonomy (WordNet):**\n" + "\n".join(f"- {w}" for w in wn_notes))

    if derived_lines:
        sections.append("**Deduced relations (symbolic forward chaining):**\n" + "\n".join(derived_lines))

    if mode == "counterfactual" and not derived_lines:
        target_c = concepts[0] if concepts else "this factor"
        sections.append(
            f"### Counterfactual Analysis: What if `{target_c}` Changed?\n\n"
            f"- **First-order impact:** processes that directly depend on **{target_c}** would stall, drop sharply, or shift to substitutes.\n"
            "- **Second-order ripple:** downstream systems connected to those processes would need buffering, rationing, or replacement.\n"
            "- **Next check:** ask about a specific dependency or paste domain notes and I'll chain the exact rules."
        )
        grounded = True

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
    else:
        conf = 0.80 if (citations and derived_lines) else (0.74 if citations else (0.64 if quant_notes else (0.58 if evidence_sents or wn_notes else 0.48)))
    if sources_used and not grounded:
        sections.append(f"*(reasoning mode: `{mode}` · checked: {', '.join(sources_used)})*")
    elif mode in {"decision", "counterfactual", "problem_solving"} and not evidence_sents:
        sections.append(f"*(reasoning mode: `{mode}` · classical structured deduction)*")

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
    )
