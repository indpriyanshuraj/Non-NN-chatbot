"""Section-aware aspect RAG & unified chunk retrieval (Continuity P3).

Unifies Wikipedia `article_sections` (local `== Heading ==` splits + on-demand
`action=parse&prop=sections`/`section=N`), uploaded/persisted session files
(`session_chunks_fts`), and inline text chunks under one `RAGChunk` schema with
aspect alias expansion, MMR diversity, and unread-sentence cursor tracking.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any

from assistant.pipeline.source_detect import ASPECT_ALIASES
from assistant.storage.cache import CacheStore
from assistant.types import AspectSpec, Citation

_HEADING_RE = re.compile(r"^\s*(={2,4})\s*([^=]+?)\s*\1\s*$", re.MULTILINE)
_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
_WORD_RE = re.compile(r"[a-z0-9]{2,}", re.IGNORECASE)
_STOPWORDS = frozenset(
    {
        "the", "and", "for", "that", "this", "with", "from", "are", "was", "were",
        "have", "has", "had", "not", "but", "what", "when", "where", "which", "who",
        "how", "why", "can", "will", "into", "over", "also", "more", "than", "their",
        "its", "they", "them", "been", "about", "there", "some", "very", "such",
    }
)
_NOISE_HEADINGS = frozenset(
    {"references", "external links", "see also", "further reading", "notes", "bibliography"}
)


@dataclass(frozen=True)
class RAGChunk:
    source_kind: str  # wiki_section, session_file, inline_text
    doc_id: str
    title: str
    heading: str
    line_start: int
    line_end: int
    section_idx: int
    url: str
    text: str
    stale: bool = False
    bm25: float = 0.0


@dataclass
class AspectRAGResult:
    answer: str
    topic: str
    aspect: str
    matched_headings: list[str]
    available_headings: list[str]
    used_sentence_hashes: list[str]
    citations: list[Citation]
    source: str
    confidence: float
    chunks: list[RAGChunk]


def sentence_hash(text: str) -> str:
    norm = re.sub(r"\s+", " ", text.strip().casefold())
    return hashlib.blake2b(norm.encode("utf-8"), digest_size=6).hexdigest()


_WIKI_HEADING_LINE_RE = re.compile(r"^\s*={2,6}[^=\n]+={2,6}\s*$", re.MULTILINE)
_WIKI_MAGIC_RE = re.compile(r"__[A-Z_]{3,20}__")
_WIKI_FOOTNOTE_RE = re.compile(r"\[\d+\]")
_CONTINUATION_START_RE = re.compile(
    r"^\s*(?:besides|however|moreover|furthermore|additionally|also|therefore|consequently|nevertheless|thus|meanwhile|instead|similarly)\b[,;]?",
    re.IGNORECASE,
)
_DEFINITION_CUE_RE = re.compile(
    r"\b(?:is|are|was|were)\s+(?:an?|the)\s+|\brefers?\s+to\b|\bdefined\s+as\b",
    re.IGNORECASE,
)
_HISTORY_CUE_RE = re.compile(
    r"\b(?:1\d{3}|20\d{2})\b|\b(?:earliest|century|centuries|inscription|founded|established|born|origin|dynasty|ancient|medieval)\b",
    re.IGNORECASE,
)


def clean_wiki_extract(text: str) -> str:
    """Strip MediaWiki headings (`== ==`), magic words (`__TOC__`), `[1]`, empty `()`, and truncated `...` tails."""
    cleaned = _WIKI_HEADING_LINE_RE.sub(" ", text or "")
    cleaned = re.sub(r"={2,6}\s*[^=\n]{1,60}\s*={2,6}", " ", cleaned)
    cleaned = _WIKI_MAGIC_RE.sub(" ", cleaned)
    cleaned = _WIKI_FOOTNOTE_RE.sub("", cleaned)
    cleaned = re.sub(r"\(\s*[;,:\s]*\)", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if cleaned.endswith(("...", "…")) and "." in cleaned[:-3]:
        last_dot = cleaned.rfind(".", 0, len(cleaned) - 3)
        if last_dot >= 25:
            cleaned = cleaned[: last_dot + 1].strip()
    return cleaned


_YEAR_4_RE = re.compile(r"\b(1[0-9]{3}|20[0-9]{2})\b")
_BIRTH_DEATH_PARENS_RE = re.compile(r"\([^)]*\b(?:1[0-9]{3}|20[0-9]{2})\s*[–\-—]\s*(?:1[0-9]{3}|20[0-9]{2})\b[^)]*\)")
_EARLY_LIFE_RE = re.compile(
    r"\b(?:born|raised|earliest|origin|century|centuries|inscription|founded|established|dynasty|ancient|medieval)\b",
    re.IGNORECASE,
)


def smart_truncate(text: str, max_chars: int = 220) -> str:
    """Trim snippet cleanly at a sentence or word boundary (never 'resistance to lea')."""
    clean = re.sub(r"\s+", " ", (text or "")).strip()
    if len(clean) <= max_chars:
        return clean
    window = clean[:max_chars]
    last_dot = window.rfind(".")
    if last_dot >= int(max_chars * 0.55):
        return window[: last_dot + 1].strip()
    last_sp = window.rfind(" ")
    if last_sp >= int(max_chars * 0.45):
        return window[:last_sp].rstrip(" ,;:-") + "…"
    return window.rstrip(" ,;:-") + "…"


def order_extractive_sentences(sentences: list[str]) -> list[str]:
    """4-bucket chronological ordering (Gemini review):
      0: Definition / Lead (`is a`/`was a` or birth-death years in parens)
      1: Early Life / Origin (`born`, `raised`, `earliest`, `origin`, `century`, `founded`)
      2: Chronological Body (sorted ascending by first 4-digit year, e.g. 1893 -> 1914 -> 1915)
      3: General / Continuation (`Besides`, `However`, `Moreover`, `Today`, or no-date tail)
    """
    if len(sentences) <= 1:
        return list(sentences)
    tagged: list[tuple[int, int, int, str]] = []
    for idx, raw_s in enumerate(sentences):
        s = raw_s.strip()
        if not s:
            continue
        ym = _YEAR_4_RE.search(s)
        year_key = int(ym.group(1)) if ym else 9999
        if _CONTINUATION_START_RE.match(s) or re.match(r"^\s*today\b", s, re.IGNORECASE):
            role = 4
        elif (_DEFINITION_CUE_RE.search(s) and idx <= 3) or _BIRTH_DEATH_PARENS_RE.search(s):
            role = 0
        elif _EARLY_LIFE_RE.search(s):
            role = 1
        elif ym is not None:
            role = 2
        else:
            role = 3
        tagged.append((role, year_key, idx, s))
    tagged.sort(key=lambda t: (t[0], t[1], t[2]))
    return [s for _, _, _, s in tagged]


def split_wikipedia_sections(extract: str) -> list[tuple[int, str, str]]:
    """Split MediaWiki `explaintext=1` text into `(section_idx, heading, body)` tuples."""
    raw = (extract or "").strip()
    if not raw:
        return []
    matches = list(_HEADING_RE.finditer(raw))
    if not matches:
        return [(0, "Overview", raw)]

    sections: list[tuple[int, str, str]] = []
    lead = raw[: matches[0].start()].strip()
    if lead:
        sections.append((0, "Overview", lead))

    for i, m in enumerate(matches):
        heading = m.group(2).strip()
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(raw)
        body = raw[start:end].strip()
        if heading and body and heading.casefold() not in _NOISE_HEADINGS:
            sections.append((i + 1, heading, body))
    return sections or [(0, "Overview", raw)]


def match_aspect_headings(headings: list[str], aspect: AspectSpec) -> list[str]:
    """Match article headings against aspect alias terms."""
    aliases = list(aspect.section_aliases)
    if not aliases and aspect.primary in ASPECT_ALIASES:
        aliases = list(ASPECT_ALIASES[aspect.primary])
    if not aliases:
        return []
    matched: list[str] = []
    for h in headings:
        low_h = h.strip().casefold()
        if low_h in _NOISE_HEADINGS:
            continue
        if any(alias.casefold() in low_h or low_h in alias.casefold() for alias in aliases):
            matched.append(h)
    return matched


def _content_set(text: str) -> set[str]:
    return {w.casefold() for w in _WORD_RE.findall(text) if w.casefold() not in _STOPWORDS}


def rrf_fuse(ranked_lists: list[list[str]], *, k: int = 60) -> list[tuple[str, float]]:
    """Reciprocal Rank Fusion over multiple ranked document-id lists (Sarvam Phase 2 §3)."""
    scores: dict[str, float] = {}
    for rlist in ranked_lists:
        seen_in_list: set[str] = set()
        for rank_idx, doc_id in enumerate(rlist, start=1):
            if doc_id in seen_in_list:
                continue
            seen_in_list.add(doc_id)
            scores[doc_id] = scores.get(doc_id, 0.0) + (1.0 / (k + rank_idx))
    return sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))


def _rerank_rows_rrf(
    rows: list[dict[str, Any]],
    topic: str,
    query: str,
    aliases: list[str],
    *,
    matched_headings: list[str],
    vectors: Any | None = None,
) -> list[dict[str, Any]]:
    """Fuse BM25, exact title/heading match, alias/WordNet overlap, and PPMI+SVD vector ranks."""
    if len(rows) <= 1:
        return rows

    by_id: dict[str, dict[str, Any]] = {}
    for r in rows:
        did = f"{r['title']}#{r['section_idx']}"
        by_id[did] = r

    # 1. BM25 order (already sorted by SQLite bm25 ascending; negative values are better)
    bm25_order = [
        f"{r['title']}#{r['section_idx']}"
        for r in sorted(rows, key=lambda x: float(x.get("bm25") or 0.0))
    ]

    # 2. Exact title/heading match order
    topic_l = topic.strip().casefold()
    mh_l = {h.strip().casefold() for h in matched_headings}

    def _exact_score(r: dict[str, Any]) -> tuple[int, int, int]:
        t_exact = 1 if str(r["title"]).strip().casefold() == topic_l else 0
        h_exact = 1 if str(r["heading"]).strip().casefold() in mh_l else 0
        t_sub = 1 if topic_l and topic_l in str(r["title"]).casefold() else 0
        return (t_exact, h_exact, t_sub)

    exact_order = [
        f"{r['title']}#{r['section_idx']}"
        for r in sorted(rows, key=_exact_score, reverse=True)
    ]

    # 3. Expanded alias / WordNet lexical overlap order (now backed by 24k WordNet synset graph!)
    exp_terms = set(_content_set(query))
    for a in aliases[:10]:
        exp_terms.update(_content_set(a))
    try:
        from assistant.nlp.wordnet_lite import lookup_senses

        for t in list(_content_set(topic))[:3]:
            for s in lookup_senses(t)[:2]:
                for syn in s.synonyms[:5]:
                    exp_terms.update(_content_set(syn))
                for hyp in s.hypernyms[:3]:
                    exp_terms.update(_content_set(hyp))
    except OSError:
        pass

    lex_order = [
        f"{r['title']}#{r['section_idx']}"
        for r in sorted(
            rows,
            key=lambda r: len(exp_terms & _content_set(f"{r['heading']} {r['body']}")),
            reverse=True,
        )
    ]

    ranked_lists = [bm25_order, exact_order, lex_order]

    # 3b. Tier 1 Classical IR v2: BM25F + char 3-5 gram TF-IDF + RM3 Pseudo-Relevance Feedback.
    bm25f_map: dict[str, float] = {}
    char_map: dict[str, float] = {}
    rm3_map: dict[str, float] = {}
    try:
        from assistant.pipeline.ir_v2 import score_and_rank_rows

        ir2_ranked = score_and_rank_rows(
            f"{topic} {query}",
            rows,
            doc_id_fn=lambda r: f"{r['title']}#{r['section_idx']}",
        )
        if ir2_ranked:
            bm25f_map = {sd.doc_id: sd.bm25f for sd in ir2_ranked}
            char_map = {sd.doc_id: sd.char_cos for sd in ir2_ranked}
            rm3_map = {sd.doc_id: sd.rm3 for sd in ir2_ranked}
            ranked_lists.append([sd.doc_id for sd in sorted(ir2_ranked, key=lambda x: (-x.bm25f, x.doc_id))])
            ranked_lists.append([sd.doc_id for sd in sorted(ir2_ranked, key=lambda x: (-x.char_cos, x.doc_id))])
            ranked_lists.append([sd.doc_id for sd in sorted(ir2_ranked, key=lambda x: (-x.rm3, x.doc_id))])
    except Exception:
        pass

    # 3c. Tier 3 HippoRAG-style Personalized PageRank over query-local Entity <-> Chunk graph.
    ppr_map: dict[str, float] = {}
    try:
        from assistant.pipeline.ppr_graph import ppr_rank_rows

        ppr_map = ppr_rank_rows(
            f"{topic} {query}",
            rows,
            doc_id_fn=lambda r: f"{r['title']}#{r['section_idx']}",
        )
        if any(v > 0.0 for v in ppr_map.values()):
            ranked_lists.append([did for did, _ in sorted(ppr_map.items(), key=lambda kv: (-kv[1], kv[0]))])
    except Exception:
        pass

    # 4. Sparse PPMI+SVD semantic vector similarity (when artifacts are loaded)
    svd_map: dict[str, float] = {}
    if vectors is None:
        try:
            from assistant.lm.loader import load_language_layer

            vectors = load_language_layer().vectors
        except OSError:
            vectors = None

    if vectors is not None and hasattr(vectors, "sentence_similarity"):
        q_sem = f"{topic} {query}"
        vec_scored = [
            (
                f"{r['title']}#{r['section_idx']}",
                float(vectors.sentence_similarity(q_sem, f"{r['heading']} {r['body'][:400]}")),
            )
            for r in rows
        ]
        svd_map = dict(vec_scored)
        if any(score > 0.0 for _, score in vec_scored):
            vec_scored.sort(key=lambda kv: kv[1], reverse=True)
            ranked_lists.append([did for did, _ in vec_scored])

    # 5. Tier 3 Pairwise Linear LTR reranker over all 10 IR features (including answer-type fit!).
    try:
        from assistant.pipeline.ltr_reranker import rank_rows_ltr

        ltr_order = rank_rows_ltr(
            query,
            topic,
            rows,
            bm25f_map=bm25f_map,
            char_map=char_map,
            rm3_map=rm3_map,
            ppr_map=ppr_map,
            svd_map=svd_map,
            matched_headings=matched_headings,
            doc_id_fn=lambda r: f"{r['title']}#{r['section_idx']}",
        )
        if ltr_order:
            ranked_lists.append(ltr_order)
    except Exception:
        pass

    fused = rrf_fuse(ranked_lists, k=60)
    return [by_id[did] for did, _ in fused if did in by_id]


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def select_mmr_sentences(
    text_blocks: list[str],
    query: str,
    *,
    top_k: int = 5,
    lam: float = 0.72,
    seen_hashes: set[str] | None = None,
) -> tuple[list[str], list[str]]:
    """Select diverse, query-relevant unread sentences using lexical MMR."""
    seen = set(seen_hashes or ())
    q_terms = _content_set(query)
    candidates: list[tuple[str, str, set[str], float]] = []
    local_dedupe: set[str] = set()

    for block in text_blocks:
        clean_b = re.sub(r"\s+", " ", block).strip()
        for sent in _SENT_SPLIT_RE.split(clean_b):
            s = sent.strip()
            if len(s) < 25 or len(s.split()) < 5:
                continue
            h = sentence_hash(s)
            if h in local_dedupe or h in seen:
                continue
            local_dedupe.add(h)
            st = _content_set(s)
            if not st:
                continue
            overlap = len(q_terms & st) / max(1, len(q_terms)) if q_terms else 0.0
            length_bonus = 0.08 if 10 <= len(s.split()) <= 34 else 0.0
            candidates.append((s, h, st, overlap + length_bonus))

    if not candidates:
        return [], []

    selected: list[tuple[str, str, set[str]]] = []
    pool = list(candidates)
    while pool and len(selected) < top_k:
        best_idx = 0
        best_score = -1e9
        for i, (_, _, st, rel) in enumerate(pool):
            red = max((_jaccard(st, prev_st) for _, _, prev_st in selected), default=0.0)
            score = lam * rel - (1.0 - lam) * red
            if score > best_score:
                best_score = score
                best_idx = i
        chosen = pool.pop(best_idx)
        selected.append((chosen[0], chosen[1], chosen[2]))

    return [s for s, _, _ in selected], [h for _, h, _ in selected]


def _extract_topic_hint(raw_question: str, active_topic: str) -> str:
    q = raw_question.strip().rstrip("?.! ")
    if re.search(r"^(?:and\s+|what\s+about\s+)?(?:its|their|her|his)\b", q, re.IGNORECASE):
        return active_topic.strip()
    cleaned = re.sub(
        r"^(?:(?:what\s+are\s+(?:the\s+)?|show\s+(?:me\s+)?(?:the\s+)?|give\s+(?:me\s+)?(?:the\s+)?|"
        r"list\s+(?:the\s+)?|tell\s+(?:me\s+)?(?:more\s+)?(?:about\s+)?|"
        r"explain\s+(?:the\s+)?|how\s+(?:does|do)\s+))?"
        r"(?:(?:pros\s+and\s+cons|advantages\s+and\s+disadvantages|benefits\s+and\s+drawbacks|"
        r"pros|cons|advantages?|disadvantages?|benefits?|drawbacks?|risks?|hazards?|limitations?|"
        r"examples?|types?|history|origin|mechanism|working|effects?|uses?)\s+"
        r"(?:of|for|behind|in|about)?\s*)?",
        "",
        q,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"^(?:heavy|excessive|light|strong|modern|basic|common|general)\s+", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"^(?:how\s+(?:does|do)\s+)", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bwork\s*$", "", cleaned, flags=re.IGNORECASE).strip()
    if cleaned.casefold() in {"it", "this", "that", "them", "its", "their", "her", "him", "she", "he", ""}:
        return active_topic.strip()
    return cleaned or active_topic.strip()


def _render_aspect_answer(
    topic: str,
    aspect: AspectSpec,
    sents: list[str],
    matched_headings: list[str],
    *,
    pros_sents: list[str] | None = None,
    cons_sents: list[str] | None = None,
) -> str:
    if aspect.primary == "pros_and_cons" and (pros_sents or cons_sents):
        parts: list[str] = []
        if pros_sents:
            parts.append(f"### Pros & Advantages of {topic}\n\n" + "\n".join(f"- {s}" for s in pros_sents))
        if cons_sents:
            parts.append(f"### Cons & Risks of {topic}\n\n" + "\n".join(f"- {s}" for s in cons_sents))
        return "\n\n".join(parts)

    label_map = {
        "pros": f"### Pros & Advantages of {topic}",
        "cons": f"### Cons & Risks of {topic}",
        "mechanism": f"### How {topic} Works",
        "examples": f"### Examples of {topic}",
        "history": f"### History of {topic}",
        "cost_scale": f"### Cost & Scale of {topic}",
        "expand": f"### More About {topic}",
    }
    header = label_map.get(aspect.primary, f"### About {topic}")
    if aspect.primary in {"mechanism", "history", "cost_scale", "expand"} and sents:
        # Natural conversational paragraphs (2 sentences each) instead of forcing every reply into bullets.
        body = "\n\n".join(" ".join(sents[i : i + 2]) for i in range(0, len(sents), 2))
    else:
        body = " ".join(sents) if len(sents) <= 2 else "\n".join(f"- {s}" for s in sents)
    head_note = f"\n\n*(from section: {', '.join(matched_headings[:2])})*" if matched_headings else ""
    return f"{header}\n\n{body}{head_note}"


async def retrieve_aspect_answer(
    question: str,
    aspect: AspectSpec,
    *,
    cache: CacheStore | None,
    sources: Any | None = None,
    active_topic: str = "",
    seen_hashes: set[str] | None = None,
) -> AspectRAGResult | None:
    """5-stage aspect retrieval: heading match → all-section BM25 → parse section=N → search."""
    if cache is None:
        return None
    if aspect.primary not in {
        "pros", "cons", "pros_and_cons", "mechanism", "examples", "history", "cost_scale", "expand"
    }:
        return None

    topic = _extract_topic_hint(question, active_topic)
    if not topic or len(topic) < 2:
        return None

    aliases = list(aspect.section_aliases) or list(ASPECT_ALIASES.get(aspect.primary, ()))
    if aspect.primary == "pros_and_cons":
        aliases = list(ASPECT_ALIASES["pros"]) + list(ASPECT_ALIASES["cons"])
    expanded_query = f"{topic} {' '.join(aliases[:8])}".strip()

    # Stage 1: exact/alias heading match in cached article_sections.
    headings = cache.list_article_headings(topic)
    matched_heads = match_aspect_headings(headings, aspect)
    rows = (
        cache.search_article_sections(expanded_query, title=topic, headings=matched_heads, limit=6)
        if matched_heads
        else []
    )
    src_tag = "article_sections_heading"

    # Stage 2: all-section expanded BM25 RAG on the topic.
    if not rows and headings:
        rows = cache.search_article_sections(expanded_query, title=topic, limit=6)
        src_tag = "article_sections_bm25"

    # Stage 3: on-demand MediaWiki action=parse&prop=sections + section=N when live sources enabled.
    if (not rows or (not matched_heads and aspect.primary != "expand")) and sources is not None and getattr(sources, "wikipedia", None) is not None:
        wiki = sources.wikipedia
        if hasattr(wiki, "sections") and hasattr(wiki, "fetch_section"):
            try:
                remote_secs = await wiki.sections(topic)
                remote_heads = [str(s.get("line") or "") for s in remote_secs]
                remote_matches = match_aspect_headings(remote_heads, aspect)
                for s in remote_secs:
                    if str(s.get("line") or "") in remote_matches[:2]:
                        fetched = await wiki.fetch_section(
                            topic,
                            int(s["index"]),
                            heading=str(s.get("line") or ""),
                        )
                        if fetched and fetched.get("body"):
                            rows.append(
                                {
                                    "title": str(fetched["title"]),
                                    "section_idx": int(s["index"]),
                                    "heading": str(fetched["heading"]),
                                    "url": str(fetched.get("url") or ""),
                                    "body": str(fetched["body"]),
                                    "bm25": -12.0,
                                }
                            )
                            matched_heads.append(str(fetched["heading"]))
                            headings = list(dict.fromkeys(headings + remote_heads))
                            src_tag = "wikipedia_parse_section"
            except Exception:
                pass

    # Stage 2b: cross-article fallback over cached sections if topic title differed slightly.
    if not rows:
        rows = cache.search_article_sections(expanded_query, limit=6)
        if rows:
            # Keep only rows whose title or body actually mentions the topic (or strong char-ngram match for typos).
            topic_l = topic.casefold()
            filtered = [r for r in rows if topic_l in r["title"].casefold() or topic_l in r["body"].casefold()]
            if not filtered:
                try:
                    from assistant.pipeline.ir_v2 import compute_char_ngram_scores

                    c_scores = compute_char_ngram_scores(topic, rows)
                    filtered = [r for r, cs in zip(rows, c_scores) if cs >= 0.25]
                except Exception:
                    filtered = []
            rows = filtered
            src_tag = "article_sections_cross_bm25"

    if not rows:
        return None

    # Fuse BM25, exact title/heading match, alias/WordNet lexical overlap, and PPMI+SVD similarity via RRF.
    rows = _rerank_rows_rrf(
        rows,
        topic,
        expanded_query,
        aliases,
        matched_headings=matched_heads,
    )

    chunks = [
        RAGChunk(
            source_kind="wiki_section",
            doc_id=f"{r['title']}#{r['section_idx']}",
            title=str(r["title"]),
            heading=str(r["heading"]),
            line_start=0,
            line_end=0,
            section_idx=int(r["section_idx"]),
            url=str(r.get("url") or ""),
            text=str(r["body"]),
            bm25=float(r.get("bm25") or 0.0),
        )
        for r in rows
    ]
    resolved_title = chunks[0].title
    blocks = [c.text for c in chunks]
    used_hashes: list[str] = []

    if aspect.primary == "pros_and_cons":
        pros_q = f"{resolved_title} {' '.join(ASPECT_ALIASES['pros'][:6])}"
        cons_q = f"{resolved_title} {' '.join(ASPECT_ALIASES['cons'][:6])}"
        pros_s, ph = select_mmr_sentences(blocks, pros_q, top_k=3, seen_hashes=seen_hashes)
        cons_s, ch = select_mmr_sentences(blocks, cons_q, top_k=3, seen_hashes=(set(seen_hashes or ()) | set(ph)))
        if not pros_s and not cons_s:
            return None
        used_hashes = ph + ch
        answer = _render_aspect_answer(
            resolved_title, aspect, [], matched_heads, pros_sents=pros_s, cons_sents=cons_s
        )
    else:
        sents, used_hashes = select_mmr_sentences(
            blocks, expanded_query, top_k=aspect.sentence_budget, seen_hashes=seen_hashes
        )
        if not sents:
            return None
        answer = _render_aspect_answer(resolved_title, aspect, sents, matched_heads)

    # Dedupe citations by (title, heading).
    cites: list[Citation] = []
    seen_c: set[tuple[str, str]] = set()
    for c in chunks[:4]:
        key = (c.title, c.heading)
        if key in seen_c:
            continue
        seen_c.add(key)
        cites.append(
            Citation(
                source=f"{src_tag}:{c.heading}",
                title=f"{c.title} — {c.heading}",
                url=c.url,
                snippet=c.text[:200],
                stale=c.stale,
            )
        )

    return AspectRAGResult(
        answer=answer,
        topic=resolved_title,
        aspect=aspect.primary,
        matched_headings=matched_heads or [c.heading for c in chunks[:2]],
        available_headings=headings[:20],
        used_sentence_hashes=used_hashes,
        citations=cites,
        source=src_tag,
        confidence=0.91 if matched_heads else 0.84,
        chunks=chunks,
    )
