"""Persistent session file tasks: summarize, chunked FTS5 BM25 Q&A, diff, and compare."""

from __future__ import annotations

import difflib
import html as html_lib
import re
import time
from typing import Any

from assistant.nlp.length_control import cap_text_words, compute_length_spec
from assistant.nlp.textrank import summarize_text
from assistant.pipeline.claims import sanitize_external_text
from assistant.storage.session import SessionStore
from assistant.types import Attachment, Citation, TaskResult

_MENTION_RE = re.compile(r"@([A-Za-z0-9._\-]+)")
_STYLE_SCRIPT_RE = re.compile(
    r"<(?:script|style|noscript|svg)[^>]*>.*?</(?:script|style|noscript|svg)>",
    re.IGNORECASE | re.DOTALL,
)
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_SEPARATOR_LINE_RE = re.compile(r"^[\s\-_=*~#./\\|]{3,}$")
_CSS_NOISE_RE = re.compile(
    r"^\s*(?:--[\w-]+\s*:|[a-z-]+\s*:\s*[^;]+;\s*$|\}\s*$|\{\s*$|@media\b|@supports\b)"
)

_LIST_FILES_RE = re.compile(
    r"\b(?:list|show)\s+(?:my\s+|all\s+|the\s+)?(?:uploaded\s+|saved\s+|attached\s+|session\s+)?files\b|"
    r"\bwhat\s+files\s+(?:are\s+(?:uploaded|saved|attached)|do\s+i\s+have)\b",
    re.IGNORECASE,
)
_CROSS_FILE_CUE_RE = re.compile(
    r"\b(?:which file|across (?:all |the |my )?files|in (?:my|the|all) (?:uploaded |saved )?files|uploaded files|saved files)\b",
    re.IGNORECASE,
)
_DIFF_RE = re.compile(r"\b(?:diff|unified diff|line changes|changes between|difference between)\b", re.IGNORECASE)
_COMPARE_RE = re.compile(r"\b(?:vs\.?|versus|compare)\b", re.IGNORECASE)
_SUMMARY_RE = re.compile(r"\b(?:summarize|summarise|summary|tldr|tl;dr|key points|overview)\b", re.IGNORECASE)
_QA_STOPWORDS = frozenset(
    {
        "the", "a", "an", "is", "are", "was", "were", "be", "been", "to", "of", "in",
        "on", "at", "for", "from", "by", "with", "about", "what", "which", "who",
        "when", "where", "why", "how", "does", "do", "did", "say", "says", "said",
        "mention", "mentions", "mentioned", "file", "files", "tell", "me", "find",
        "show", "check", "across", "uploaded", "saved", "this", "that", "and", "or",
        "my", "all", "have", "has", "can", "you", "please", "compare", "diff",
        "between", "versus", "vs", "difference", "changes", "summarize", "summarise",
    }
)


def clean_text_for_summary(text: str, filename: str = "") -> str:
    """Strip HTML/CSS/script noise and separator lines before TextRank or term extraction."""
    cleaned = text
    is_html = (
        filename.casefold().endswith((".html", ".htm"))
        or "<html" in text.casefold()
        or "<style" in text.casefold()
    )
    if is_html:
        cleaned = _STYLE_SCRIPT_RE.sub("\n", cleaned)
        cleaned = _HTML_COMMENT_RE.sub(" ", cleaned)
        cleaned = re.sub(
            r"</?(?:p|div|li|h[1-6]|br|tr|section|article|header|footer|title|label)[^>]*>",
            "\n",
            cleaned,
            flags=re.IGNORECASE,
        )
        cleaned = _HTML_TAG_RE.sub(" ", cleaned)
        cleaned = html_lib.unescape(cleaned)
    kept_lines: list[str] = []
    for raw in cleaned.splitlines():
        line = re.sub(r"\s+", " ", raw).strip()
        if not line or len(line) < 4:
            continue
        if _SEPARATOR_LINE_RE.match(line) or _CSS_NOISE_RE.match(line):
            continue
        kept_lines.append(line)
    return "\n".join(kept_lines)


def _match_files(all_files: list[dict[str, Any]], mentions: list[str]) -> list[dict[str, Any]]:
    if not mentions:
        return all_files
    matched: list[dict[str, Any]] = []
    seen: set[str] = set()
    for m in mentions:
        ml = m.casefold()
        for f in all_files:
            nl = f["name"].casefold()
            if nl == ml or nl.startswith(ml):
                if f["name"] not in seen:
                    matched.append(f)
                    seen.add(f["name"])
    return matched


def _content_vocab(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z0-9_]{3,}", text.casefold())
        if tok not in _QA_STOPWORDS
    }


def _file_qa_query_terms(raw_query: str) -> list[str]:
    no_mentions = _MENTION_RE.sub(" ", raw_query)
    toks = [t for t in re.findall(r"[^\W_]+", no_mentions.casefold(), re.UNICODE) if len(t) >= 2]
    filtered = [t for t in toks if t not in _QA_STOPWORDS]
    return filtered or toks


def _extract_matching_sentences(query_terms: list[str], body: str) -> list[str]:
    q_set = set(query_terms)
    candidates: list[tuple[int, str]] = []
    for chunk in re.split(r"(?<=[.!?])\s+|\n+", body):
        line = re.sub(r"\s+", " ", chunk).strip()
        if len(line) < 6:
            continue
        words = set(re.findall(r"[^\W_]+", line.casefold(), re.UNICODE))
        overlap = len(q_set & words)
        if overlap > 0:
            candidates.append((overlap, line))
    candidates.sort(key=lambda pair: (-pair[0], len(pair[1])))
    return [line for _, line in candidates[:3]]


def persist_turn_attachments(
    session_store: SessionStore,
    session_id: str,
    attachments: list[Attachment],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Persist per-turn attachments into session_files + chunked FTS5 index."""
    saved: list[dict[str, Any]] = []
    errors: list[str] = []
    for att in attachments:
        try:
            meta = session_store.upsert_file(
                session_id,
                att.name,
                att.text,
                mime=att.mime,
                size=att.size,
                extractor="utf8_stdlib",
            )
            saved.append(meta)
        except ValueError as exc:
            errors.append(str(exc))
    return saved, errors


def try_execute_file_task(
    task_id: str,
    raw_query: str,
    session_id: str,
    session_store: SessionStore,
    attachments: list[Attachment],
    started: float,
    *,
    options: dict[str, Any] | None = None,
) -> TaskResult | None:
    """Handle persisted session file tasks: list, summarize, diff, compare, and FTS5 Q&A."""
    # Persist any newly uploaded inline attachments so subsequent turns can reuse them.
    if attachments:
        persist_turn_attachments(session_store, session_id, attachments)

    if _LIST_FILES_RE.search(raw_query):
        files = session_store.list_files(session_id, include_text=False)
        return TaskResult(
            task_id=task_id,
            value={"kind": "file_list", "files": files},
            confidence=1.0,
            source="session_files",
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
        )

    all_persisted = session_store.list_files(session_id, include_text=True)
    # Build combined pool (persisted files + any inline attachment that failed persistence limits).
    pool_by_name: dict[str, dict[str, Any]] = {f["name"]: f for f in all_persisted}
    for att in attachments:
        if att.name not in pool_by_name:
            pool_by_name[att.name] = {
                "name": att.name,
                "mime": att.mime,
                "size": att.size,
                "text": att.text,
                "clean_words": len(att.text.split()),
                "chunk_count": 0,
                "extractor": "turn_memory",
            }
    all_files = list(pool_by_name.values())

    mentions = _MENTION_RE.findall(raw_query)
    wants_diff = bool(_DIFF_RE.search(raw_query))
    wants_compare = bool(_COMPARE_RE.search(raw_query))
    wants_summary = bool(_SUMMARY_RE.search(raw_query))
    wants_cross = bool(_CROSS_FILE_CUE_RE.search(raw_query))

    if mentions:
        selected = _match_files(all_files, mentions)
        looks_like_filename = any("." in m for m in mentions)
        if not selected:
            if attachments or looks_like_filename:
                return TaskResult(
                    task_id=task_id,
                    value={"kind": "not_found", "query": ", ".join(f"@{m}" for m in mentions)},
                    confidence=0.0,
                    source="session_file_miss",
                    elapsed_ms=(time.perf_counter() - started) * 1000.0,
                )
            return None
    elif attachments:
        selected = [pool_by_name[a.name] for a in attachments if a.name in pool_by_name]
    elif all_files and (wants_cross or ((wants_diff or wants_compare) and len(all_files) >= 2 and "file" in raw_query.casefold())):
        selected = all_files
    elif all_files and wants_summary and re.search(r"\b(?:files?|docs?|documents?|attached|uploaded)\b", raw_query, re.IGNORECASE):
        selected = all_files
    else:
        return None

    # 1. Diff mode (unified diff between two files)
    if wants_diff and len(selected) >= 2:
        f_a, f_b = selected[0], selected[1]
        scan_a = sanitize_external_text(f_a["text"])
        scan_b = sanitize_external_text(f_b["text"])
        lines_a = scan_a.sanitized.splitlines()
        lines_b = scan_b.sanitized.splitlines()
        diff_lines = list(
            difflib.unified_diff(lines_a, lines_b, fromfile=f_a["name"], tofile=f_b["name"], n=2, lineterm="")
        )
        added = sum(1 for ln in diff_lines if ln.startswith("+") and not ln.startswith("+++"))
        removed = sum(1 for ln in diff_lines if ln.startswith("-") and not ln.startswith("---"))
        ls = compute_length_spec(raw_query, source_words=max(20, sum(len(ln.split()) for ln in diff_lines)), options=options)
        max_preview_lines = max(8, min(60, ls.whole_max_words // 6))
        preview = diff_lines[:max_preview_lines]
        truncated = len(diff_lines) > len(preview)
        citations = [
            Citation(
                source="session_file",
                title=f"{f_a['name']} (lines 1–{max(1, len(lines_a))})",
                snippet=(scan_a.sanitized[:180]).replace("\n", " "),
            ),
            Citation(
                source="session_file",
                title=f"{f_b['name']} (lines 1–{max(1, len(lines_b))})",
                snippet=(scan_b.sanitized[:180]).replace("\n", " "),
            ),
        ]
        return TaskResult(
            task_id=task_id,
            value={
                "kind": "file_diff",
                "left": f_a["name"],
                "right": f_b["name"],
                "added": added,
                "removed": removed,
                "identical": not diff_lines,
                "diff_lines": preview,
                "truncated": truncated,
                "injection_flagged": scan_a.flagged or scan_b.flagged,
            },
            confidence=0.95,
            source="session_file_diff",
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
            citations=citations,
        )

    # 2. Multi-document comparison (`@a.md vs @b.md` or `compare @a @b`)
    if wants_compare and len(selected) >= 2:
        cleaned_docs: list[tuple[dict[str, Any], str, bool, int]] = []
        total_words = 0
        for f in selected[:4]:
            scan = sanitize_external_text(f["text"])
            clean_body = clean_text_for_summary(scan.sanitized, f["name"])
            line_count = max(1, len(f["text"].splitlines()))
            total_words += len(clean_body.split())
            cleaned_docs.append((f, clean_body, scan.flagged, line_count))
        ls = compute_length_spec(raw_query, source_words=total_words, num_sections=len(cleaned_docs), options=options)

        vocabs = [_content_vocab(body) for _, body, _, _ in cleaned_docs]
        shared = sorted(set.intersection(*vocabs))[:12] if all(vocabs) else []
        union_len = len(set.union(*vocabs)) if vocabs else 0
        jaccard = round(len(set.intersection(*vocabs)) / union_len, 3) if union_len else 0.0

        sections: list[dict[str, Any]] = []
        citations = []
        any_flagged = False
        for idx, (f, body, flagged, line_count) in enumerate(cleaned_docs):
            any_flagged = any_flagged or flagged
            others = set.union(*(v for j, v in enumerate(vocabs) if j != idx)) if len(vocabs) > 1 else set()
            unique_terms = sorted(vocabs[idx] - others)[:8]
            sents = summarize_text(body, top_k=max(1, min(4, round(ls.section_max_words / 25))))
            summary_txt = cap_text_words(
                " ".join(sents) if sents else body[:240],
                ls.section_max_words,
                hard=(ls.mode == "compulsory"),
            )
            sections.append(
                {
                    "name": f["name"],
                    "lines": line_count,
                    "clean_words": len(body.split()),
                    "unique_terms": unique_terms,
                    "highlight": summary_txt,
                }
            )
            citations.append(
                Citation(
                    source="session_file",
                    title=f"{f['name']} (lines 1–{line_count})",
                    snippet=summary_txt[:200],
                )
            )
        return TaskResult(
            task_id=task_id,
            value={
                "kind": "file_compare",
                "files": sections,
                "shared_terms": shared,
                "jaccard": jaccard,
                "length_spec": ls.to_dict(),
                "injection_flagged": any_flagged,
            },
            confidence=0.90,
            source="session_file_compare",
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
            citations=citations,
        )

    # 3. Summarization (explicit summary request OR bare "@file.md" with no question words)
    stripped_q = _MENTION_RE.sub("", raw_query).strip(" ?!.,:;-")
    is_bare_mention = not stripped_q
    if wants_summary or is_bare_mention:
        cleaned_entries: list[tuple[dict[str, Any], str, bool, int]] = []
        total_src_words = 0
        for f in selected:
            scan = sanitize_external_text(f["text"])
            clean_body = clean_text_for_summary(scan.sanitized, f["name"])
            line_count = max(1, len(f["text"].splitlines()))
            total_src_words += len(clean_body.split())
            cleaned_entries.append((f, clean_body, scan.flagged, line_count))

        ls = compute_length_spec(
            raw_query,
            source_words=total_src_words,
            num_sections=len(cleaned_entries),
            options=options,
        )
        summaries: list[dict[str, Any]] = []
        citations = []
        any_flagged = False
        remaining_words = ls.whole_max_words
        for f, clean_body, flagged, line_count in cleaned_entries:
            any_flagged = any_flagged or flagged
            if ls.mode == "compulsory" and remaining_words <= 0:
                break
            per_file_cap = (
                min(ls.section_max_words, remaining_words)
                if ls.mode == "compulsory"
                else min(ls.section_max_words, max(20, remaining_words))
            )
            top_sents = summarize_text(clean_body, top_k=max(2, min(8, round(per_file_cap / 20))))
            if not top_sents and clean_body:
                top_sents = [clean_body[:400]]
            capped_sents: list[str] = []
            used = 0
            for s in top_sents:
                w = len(s.split())
                if capped_sents and used + w > per_file_cap:
                    break
                budget = max(1, per_file_cap - used) if ls.mode == "compulsory" else max(12, per_file_cap - used)
                capped = cap_text_words(s, budget, hard=(ls.mode == "compulsory"))
                capped_sents.append(capped)
                used += len(capped.split())
            remaining_words = max(0, remaining_words - used)
            summaries.append(
                {
                    "name": f["name"],
                    "chars": len(f["text"]),
                    "words": len(f["text"].split()),
                    "clean_words": len(clean_body.split()),
                    "lines": line_count,
                    "summary": capped_sents,
                }
            )
            citations.append(
                Citation(
                    source="session_file",
                    title=f"{f['name']} (lines 1–{line_count})",
                    snippet=(" ".join(capped_sents))[:200],
                )
            )
        return TaskResult(
            task_id=task_id,
            value={
                "kind": "attachment_summary",
                "files": summaries,
                "injection_flagged": any_flagged,
                "length_spec": ls.to_dict(),
            },
            confidence=0.90,
            source="attachment_textrank",
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
            citations=citations,
        )

    # 4. Cross-file / single-file Q&A via chunked SQLite FTS5 BM25 index with line/chunk provenance
    q_terms = _file_qa_query_terms(raw_query)
    fts_query = " ".join(q_terms)
    target_names = [f["name"] for f in selected] if mentions or attachments else None
    hits = session_store.search_file_chunks(session_id, fts_query, file_names=target_names, limit=6)
    if not hits:
        return TaskResult(
            task_id=task_id,
            value={
                "kind": "not_found",
                "query": f"{fts_query or raw_query} in {', '.join(f['name'] for f in selected)}",
            },
            confidence=0.0,
            source="session_file_fts5_miss",
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
        )

    ls = compute_length_spec(
        raw_query,
        source_words=sum(len(h["body"].split()) for h in hits),
        num_sections=min(3, len(hits)),
        options=options,
    )
    matches: list[dict[str, Any]] = []
    citations = []
    any_flagged = False
    remaining = ls.whole_max_words
    for h in hits[:4]:
        if ls.mode == "compulsory" and remaining <= 0:
            break
        scan = sanitize_external_text(h["body"])
        any_flagged = any_flagged or scan.flagged
        best_lines = _extract_matching_sentences(q_terms, scan.sanitized)
        snippet_raw = " ".join(best_lines) if best_lines else re.sub(r"\s+", " ", scan.sanitized).strip()
        cap = min(ls.section_max_words, remaining) if ls.mode == "compulsory" else min(ls.section_max_words, max(20, remaining))
        snippet = cap_text_words(snippet_raw, max(1, cap), hard=(ls.mode == "compulsory"))
        remaining = max(0, remaining - len(snippet.split()))
        matches.append(
            {
                "file_name": h["file_name"],
                "chunk_index": h["chunk_index"],
                "start_line": h["start_line"],
                "end_line": h["end_line"],
                "excerpt": snippet,
                "bm25": round(h["bm25"], 3),
            }
        )
        citations.append(
            Citation(
                source="session_file_fts5",
                title=f"{h['file_name']} (lines {h['start_line']}–{h['end_line']}, chunk {h['chunk_index']})",
                snippet=snippet[:200],
            )
        )

    return TaskResult(
        task_id=task_id,
        value={
            "kind": "file_qa",
            "query": fts_query,
            "matches": matches,
            "length_spec": ls.to_dict(),
            "injection_flagged": any_flagged,
        },
        confidence=0.88,
        source="session_file_fts5",
        elapsed_ms=(time.perf_counter() - started) * 1000.0,
        citations=citations,
    )
