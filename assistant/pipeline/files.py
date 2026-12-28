"""Persistent session file tasks: summarize, chunked FTS5 BM25 Q&A, diff, and compare."""

from __future__ import annotations

import csv
import difflib
import html as html_lib
import io
import json
import re
import time
from typing import Any

from assistant.nlp.length_control import cap_text_words, compute_length_spec
from assistant.nlp.textrank import summarize_text
from assistant.pipeline.claims import sanitize_external_text
from assistant.storage.session import SessionStore
from assistant.types import Attachment, Citation, TaskResult

KNOWN_FILE_EXTENSIONS: frozenset[str] = frozenset(
    {
        "json", "csv", "tsv", "md", "markdown", "txt", "log", "py", "js", "mjs", "cjs",
        "ts", "tsx", "jsx", "html", "htm", "css", "scss", "xml", "yaml", "yml", "toml",
        "ini", "cfg", "conf", "sql", "docx", "pdf", "sh", "bash", "rs", "go", "java",
        "c", "cc", "cpp", "h", "hpp", "rb", "php", "env", "jsonl", "ndjson",
    }
)
# Ignore emails (alice@gmail.com), decorators (@dataclass), CSS (@media), npm (@types/node),
# social handles (@openai) unless token matches a known file or has a recognized file extension.
_RAW_MENTION_RE = re.compile(r"(?<![A-Za-z0-9._%+\-])@([A-Za-z0-9._\-/]+)")
_MENTION_RE = _RAW_MENTION_RE
_NON_FILE_AT_PREFIXES: frozenset[str] = frozenset(
    {
        "media", "import", "keyframes", "supports", "layer", "font-face", "charset", "apply",
        "page", "namespace", "property", "container", "scope",
        "param", "returns", "return", "throws", "author", "deprecated", "see", "type", "typedef",
        "dataclass", "staticmethod", "classmethod", "override", "lru_cache", "cached_property",
        "abstractmethod", "pytest", "app", "router", "click", "validator",
    }
)


def extract_file_mentions(text: str, known_files: set[str] | None = None) -> list[str]:
    """Extract genuine `@filename` references while ignoring emails, handles, decorators, CSS & npm scopes."""
    if not text or "@" not in text:
        return []
    known_low = {k.casefold() for k in (known_files or set()) if k}
    out: list[str] = []
    seen: set[str] = set()
    for m in _RAW_MENTION_RE.finditer(text):
        tok = m.group(1).rstrip(".,;:!?)\"'")
        if not tok:
            continue
        low = tok.casefold()
        # 1. Exact or prefix match against attached/persisted session files always counts.
        if low in known_low or any(k.startswith(low) for k in known_low if len(low) >= 3):
            if tok not in seen:
                out.append(tok)
                seen.add(tok)
            continue
        # 2. Ignore npm scopes (@types/node) when not a known file.
        if "/" in tok:
            continue
        # 3. Ignore decorators / CSS at-rules / JSDoc tags (e.g. @app.route, @media, @param).
        head = low.split(".", 1)[0]
        if head in _NON_FILE_AT_PREFIXES:
            continue
        # 4. Require a recognized file extension when not already in session_files.
        if "." in tok:
            ext = low.rsplit(".", 1)[-1]
            if ext in KNOWN_FILE_EXTENSIONS and tok not in seen:
                out.append(tok)
                seen.add(tok)
    return out


def strip_file_mentions(text: str, known_files: set[str] | None = None) -> str:
    """Remove only genuine `@filename` tokens while keeping emails/handles/decorators intact."""
    mentions = set(extract_file_mentions(text, known_files))
    if not mentions:
        return text
    out = text
    for m in sorted(mentions, key=len, reverse=True):
        out = re.sub(rf"(?<![A-Za-z0-9._%+\-])@{re.escape(m)}\b", " ", out)
    return re.sub(r"\s+", " ", out).strip()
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
_JS_CODE_NOISE_RE = re.compile(
    r"^\s*(?://|/\*|\*|\*/|(?:const|let|var|function|return|import|export|class|async|await)\b|"
    r"(?:document|window|console)\.|[A-Za-z_][\w]*\s*:\s*['\"`{[])"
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
        # Strip any unclosed trailing <script>/<style> block as well.
        cleaned = re.sub(r"<(?:script|style)[^>]*>.*", "\n", cleaned, flags=re.IGNORECASE | re.DOTALL)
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
        if is_html and _JS_CODE_NOISE_RE.match(line):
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


def _file_qa_query_terms(raw_query: str, known_files: set[str] | None = None) -> list[str]:
    no_mentions = strip_file_mentions(raw_query, known_files)
    toks = [t for t in re.findall(r"[^\W_]+", no_mentions.casefold(), re.UNICODE) if len(t) >= 2]
    filtered = [t for t in toks if t not in _QA_STOPWORDS]
    return filtered or toks


def _lookup_json_path(parsed: Any, raw_query: str) -> tuple[str, Any] | None:
    """Support dotted JSON key paths such as `server.port` or `meta.version`."""
    for m in re.finditer(r"\b([A-Za-z_][\w]*(?:\.[A-Za-z_][\w]*)+)\b", raw_query):
        path = m.group(1)
        cur = parsed
        ok = True
        for part in path.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            elif isinstance(cur, dict):
                match_k = next((k for k in cur if str(k).casefold() == part.casefold()), None)
                if match_k is None:
                    ok = False
                    break
                cur = cur[match_k]
            else:
                ok = False
                break
        if ok:
            return path, cur
    return None


def _summarize_json_file(file_obj: dict[str, Any]) -> tuple[str, int] | None:
    """Structured Markdown overview for JSON files (schema, counts, sample keys)."""
    if not file_obj["name"].casefold().endswith((".json", ".jsonl")):
        return None
    raw_text = file_obj["text"]
    lines = max(1, len(raw_text.splitlines()))
    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError:
        return None
    if isinstance(parsed, list):
        count = len(parsed)
        dict_items = [x for x in parsed if isinstance(x, dict)]
        if dict_items:
            keys = list(dict.fromkeys(k for d in dict_items[:10] for k in d.keys()))[:12]
            sample = dict_items[0]
            sample_pairs = [
                f"**{k}**: `{str(v)[:60]}`"
                for k, v in list(sample.items())[:6]
                if isinstance(v, (str, int, float, bool))
            ]
            body = (
                f"### `{file_obj['name']}` (JSON Array)\n\n"
                f"Contains **{count}** record{'s' if count != 1 else ''} with fields: "
                f"{', '.join(f'`{k}`' for k in keys)}.\n\n"
                + (f"**First record:** {', '.join(sample_pairs)}." if sample_pairs else "")
            )
            return body, lines
        preview = ", ".join(f"`{str(x)[:40]}`" for x in parsed[:8])
        return f"### `{file_obj['name']}` (JSON Array)\n\nContains **{count}** item(s): {preview}.", lines
    if isinstance(parsed, dict):
        top_keys = list(parsed.keys())[:15]
        rows: list[str] = []
        for k in top_keys[:8]:
            v = parsed[k]
            if isinstance(v, list):
                rows.append(f"- **`{k}`**: list of **{len(v)}** item(s)")
            elif isinstance(v, dict):
                rows.append(f"- **`{k}`**: object with keys {', '.join(f'`{sk}`' for sk in list(v.keys())[:5])}")
            else:
                rows.append(f"- **`{k}`**: `{str(v)[:80]}`")
        body = (
            f"### `{file_obj['name']}` (JSON Object)\n\n"
            f"Top-level keys (**{len(parsed)}**): {', '.join(f'`{k}`' for k in top_keys)}.\n\n"
            + "\n".join(rows)
        )
        return body, lines
    return None


def _parse_csv_rows(file_obj: dict[str, Any]) -> tuple[list[str], list[list[str]], int] | None:
    name_l = file_obj["name"].casefold()
    if not name_l.endswith((".csv", ".tsv")):
        return None
    delim = "\t" if name_l.endswith(".tsv") else ","
    raw = file_obj["text"]
    lines = max(1, len(raw.splitlines()))
    try:
        reader = list(csv.reader(io.StringIO(raw), delimiter=delim))
    except csv.Error:
        return None
    clean_rows = [r for r in reader if any(cell.strip() for cell in r)]
    if not clean_rows:
        return None
    header = [h.strip() or f"col_{i+1}" for i, h in enumerate(clean_rows[0])]
    data_rows = clean_rows[1:]
    return header, data_rows, lines


def _summarize_csv_file(file_obj: dict[str, Any]) -> tuple[str, int] | None:
    parsed = _parse_csv_rows(file_obj)
    if parsed is None:
        return None
    header, data_rows, lines = parsed
    kind_lbl = "TSV" if file_obj["name"].casefold().endswith(".tsv") else "CSV"
    cols_show = header[:8]
    parts = [
        f"### `{file_obj['name']}` ({kind_lbl} Table)",
        f"**{len(data_rows)}** row{'s' if len(data_rows) != 1 else ''} × **{len(header)}** column{'s' if len(header) != 1 else ''}: "
        + ", ".join(f"`{c}`" for c in cols_show) + ("…" if len(header) > 8 else "") + ".",
    ]
    if data_rows:
        tbl = ["| " + " | ".join(cols_show) + " |", "|" + "|".join("---" for _ in cols_show) + "|"]
        for r in data_rows[:5]:
            cells = [(r[i].strip().replace("|", "\\|")[:40] if i < len(r) else "") for i in range(len(cols_show))]
            tbl.append("| " + " | ".join(cells) + " |")
        parts.append("\n".join(tbl))
    # Quick stats for numeric columns.
    stats: list[str] = []
    for i, col in enumerate(header):
        nums: list[float] = []
        for r in data_rows:
            if i >= len(r):
                continue
            val_s = r[i].strip().replace(",", "").lstrip("$€£₹")
            try:
                nums.append(float(val_s))
            except ValueError:
                continue
        if len(nums) >= 2 and len(nums) >= max(2, len(data_rows) // 2):
            tot = sum(nums)
            avg = tot / len(nums)
            stats.append(f"- **`{col}`**: sum **`{tot:g}`**, avg **`{avg:.2f}`**, min `{min(nums):g}`, max `{max(nums):g}`")
        if len(stats) >= 4:
            break
    if stats:
        parts.append("**Numeric column summary:**\n" + "\n".join(stats))
    return "\n\n".join(parts), lines


def _find_csv_record_answer(
    file_obj: dict[str, Any],
    q_terms: list[str],
    raw_query: str,
) -> tuple[str, int, int] | None:
    parsed = _parse_csv_rows(file_obj)
    if parsed is None:
        return None
    header, data_rows, total_lines = parsed
    if not data_rows:
        return None
    q_low = raw_query.casefold()

    # Numeric aggregation queries ("total revenue", "average score", "highest price", "count rows").
    if re.search(r"\b(?:how many rows|row count|number of rows|count rows)\b", q_low):
        return f"**`{file_obj['name']}`** has **{len(data_rows)}** data row(s) across **{len(header)}** columns.", 1, total_lines

    agg_mode = (
        "sum" if re.search(r"\b(?:total|sum)\b", q_low)
        else "avg" if re.search(r"\b(?:average|avg|mean)\b", q_low)
        else "max" if re.search(r"\b(?:max|maximum|highest|largest|top)\b", q_low)
        else "min" if re.search(r"\b(?:min|minimum|lowest|smallest)\b", q_low)
        else ""
    )
    if agg_mode:
        for i, col in enumerate(header):
            col_words = set(re.findall(r"[a-z0-9]+", col.casefold()))
            if not (col_words & set(q_terms)):
                continue
            pairs: list[tuple[float, list[str]]] = []
            for r in data_rows:
                if i >= len(r):
                    continue
                val_s = r[i].strip().replace(",", "").lstrip("$€£₹")
                try:
                    pairs.append((float(val_s), r))
                except ValueError:
                    continue
            if not pairs:
                continue
            if agg_mode == "sum":
                return f"### `{file_obj['name']}` — `{col}` Total\n\nThe total **`{col}`** across **{len(pairs)}** rows is **`{sum(p[0] for p in pairs):g}`**.", 1, total_lines
            if agg_mode == "avg":
                avg = sum(p[0] for p in pairs) / len(pairs)
                return f"### `{file_obj['name']}` — `{col}` Average\n\nThe average **`{col}`** across **{len(pairs)}** rows is **`{avg:.2f}`**.", 1, total_lines
            best_val, best_row = (max(pairs, key=lambda p: p[0]) if agg_mode == "max" else min(pairs, key=lambda p: p[0]))
            label_row = ", ".join(f"**{header[j]}**: `{best_row[j].strip()}`" for j in range(min(len(header), len(best_row), 6)))
            return f"### `{file_obj['name']}` — {'Highest' if agg_mode == 'max' else 'Lowest'} `{col}`\n\nValue: **`{best_val:g}`** — {label_row}.", 1, total_lines

    # Rarest-term row match.
    term_df: dict[str, int] = {}
    blobs = [" ".join(r).casefold() for r in data_rows]
    for b in blobs:
        for t in q_terms:
            if re.search(rf"\b{re.escape(t)}\b", b):
                term_df[t] = term_df.get(t, 0) + 1
    if not term_df:
        return None
    min_df = min(term_df.values())
    anchors = [t for t, df in term_df.items() if df == min_df]
    best: list[tuple[int, int, list[str]]] = []
    for idx, (r, b) in enumerate(zip(data_rows, blobs), start=2):
        hits = sum(1 for t in anchors if re.search(rf"\b{re.escape(t)}\b", b))
        if hits:
            total_hits = sum(1 for t in q_terms if re.search(rf"\b{re.escape(t)}\b", b))
            best.append((hits * 5 + total_hits, idx, r))
    if not best:
        return None
    best.sort(key=lambda item: -item[0])
    chosen_lines: list[str] = []
    for _, ln_no, row in best[:4]:
        kv = ", ".join(f"**{header[j]}**: `{row[j].strip()}`" for j in range(min(len(header), len(row), 8)))
        chosen_lines.append(f"- Row {ln_no}: {kv}")
    return f"### Matching row(s) in `{file_obj['name']}`\n\n" + "\n".join(chosen_lines), best[0][1], best[0][1]


def _extract_units_map(parsed: Any) -> dict[str, str]:
    """Read optional units metadata (e.g. `metadata.units` or top-level `units`) generically."""
    if not isinstance(parsed, dict):
        return {}
    candidates = [parsed.get("units")]
    meta = parsed.get("metadata")
    if isinstance(meta, dict):
        candidates.insert(0, meta.get("units"))
    out: dict[str, str] = {}
    for cand in candidates:
        if isinstance(cand, dict):
            for k, v in cand.items():
                if isinstance(v, str) and v.strip():
                    out[str(k).casefold()] = v.strip()
    return out


def _extract_collection_records(parsed: Any) -> list[dict[str, Any]]:
    """Find the primary list of record objects anywhere within depth <= 2."""
    if isinstance(parsed, list):
        return [x for x in parsed if isinstance(x, dict)]
    if not isinstance(parsed, dict):
        return []
    best: list[dict[str, Any]] = []
    for val in parsed.values():
        if isinstance(val, list) and val and isinstance(val[0], dict):
            recs = [x for x in val if isinstance(x, dict)]
            if len(recs) > len(best):
                best = recs
        elif isinstance(val, dict):
            for sub in val.values():
                if isinstance(sub, list) and sub and isinstance(sub[0], dict):
                    recs = [x for x in sub if isinstance(x, dict)]
                    if len(recs) > len(best):
                        best = recs
    return best if best else [parsed]


def _rec_label(rec: dict[str, Any]) -> str:
    for key in ("name", "title", "label", "id", "symbol"):
        if rec.get(key) not in (None, ""):
            return str(rec[key])
    for v in rec.values():
        if isinstance(v, str) and v.strip():
            return v.strip()[:48]
    return "item"


def _convert_unit_if_requested(val: Any, unit: str, q_low: str) -> tuple[str, str]:
    """Convert common temperature values when user asks 'in celsius' / 'in fahrenheit' / 'in kelvin'."""
    if not isinstance(val, (int, float)) or isinstance(val, bool):
        return str(val), unit
    u = unit.strip()
    num = float(val)
    if re.search(r"\b(?:in|to)\s+celsius\b|°c\b", q_low):
        if u == "K":
            return f"{round(num - 273.15, 2)}", "°C"
        if u in {"°F", "F"}:
            return f"{round((num - 32.0) * 5.0 / 9.0, 2)}", "°C"
    if re.search(r"\b(?:in|to)\s+fahrenheit\b|°f\b", q_low):
        if u == "K":
            return f"{round((num - 273.15) * 9.0 / 5.0 + 32.0, 2)}", "°F"
        if u in {"°C", "C"}:
            return f"{round(num * 9.0 / 5.0 + 32.0, 2)}", "°F"
    if re.search(r"\b(?:in|to)\s+kelvin\b", q_low):
        if u in {"°C", "C"}:
            return f"{round(num + 273.15, 2)}", "K"
    return (f"{num:g}" if isinstance(val, float) else str(val)), u


_FIELD_SYNONYMS: dict[str, tuple[str, ...]] = {
    "mass": ("mass", "weight", "heavy", "heaviest", "light", "lightest"),
    "weight": ("mass", "weight", "heavy", "heaviest", "light", "lightest"),
    "density": ("density", "dense", "densest"),
    "boil": ("boil", "boiling"),
    "melt": ("melt", "melting"),
    "radius": ("radius", "size", "big", "biggest", "small", "smallest", "large", "largest"),
    "number": ("number", "index", "rank", "order"),
    "price": ("price", "cost", "expensive", "cheap", "cheapest"),
    "population": ("population", "populous", "people"),
    "distance": ("distance", "far", "farthest", "near", "nearest", "close"),
    "energy": ("energy", "ionization"),
    "score": ("score", "rating", "best", "worst"),
    "age": ("age", "old", "oldest", "young", "youngest"),
    "temp": ("temp", "temperature", "hot", "hottest", "cold", "coldest"),
}


def _match_numeric_field(q_low: str, records: list[dict[str, Any]]) -> str | None:
    """Pick the best numeric field in `records` matching words or generic synonyms in `q_low`."""
    num_keys: set[str] = set()
    for rec in records[:60]:
        for k, v in rec.items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                num_keys.add(k)
    if not num_keys:
        return None
    q_toks = set(re.findall(r"[a-z]+", q_low))
    # Expand query tokens via generic numeric concept synonyms.
    exp_toks = set(q_toks)
    for stem, syns in _FIELD_SYNONYMS.items():
        if q_toks & set(syns):
            exp_toks.add(stem)
            exp_toks.update(syns)

    best_k: str | None = None
    best_sc = 0
    for k in num_keys:
        kl = k.casefold()
        k_toks = set(re.findall(r"[a-z]+", kl.replace("_", " ")))
        # Exact multi-word phrase match beats partial token match.
        phrase = kl.replace("_", " ")
        sc = 0
        if phrase in q_low and len(phrase) >= 3:
            sc += 12
        sc += 4 * len(q_toks & k_toks)
        sc += 2 * len(exp_toks & k_toks)
        if kl.endswith("_missing") or kl.endswith("_encoded") or kl in {"xpos", "ypos", "wxpos", "wypos"}:
            sc -= 5
        if sc > best_sc:
            best_sc = sc
            best_k = k
    return best_k if best_sc >= 2 else None


def _match_requested_limit(q_low: str, default: int = 10, max_limit: int = 25) -> int:
    m = re.search(r"\b(?:top|first|list|show|give|return|get)\s+(\d{1,2})\b", q_low)
    if not m:
        m = re.search(r"\b(\d{1,2})\s+(?:elements?|items?|records?|rows?|results?|entries)\b", q_low)
    if m:
        return max(1, min(max_limit, int(m.group(1))))
    return default


def _format_val_unit(val: Any, key: str, units: dict[str, str], q_low: str) -> str:
    unit = units.get(key.casefold(), "")
    if unit.startswith("("):
        unit = ""
    v_str, u_out = _convert_unit_if_requested(val, unit, q_low)
    return f"{v_str} {u_out}".strip() if u_out else v_str


def _locate_record_line(raw_text: str, label: str) -> tuple[int, int]:
    lines = raw_text.splitlines()
    start_line = 1
    if label:
        needle = label.casefold()
        for idx, ln in enumerate(lines, start=1):
            if f'"{needle}"' in ln.casefold() or needle in ln.casefold():
                start_line = idx
                break
    return start_line, min(max(1, len(lines)), start_line + 18)


def _answer_json_collection_query(
    file_obj: dict[str, Any],
    parsed: Any,
    records: list[dict[str, Any]],
    raw_query: str,
) -> tuple[str, int, int] | None:
    """Dataset-agnostic structured Q&A over any JSON list of dicts (counts, stats, filters, extrema, comparisons)."""
    if len(records) < 2:
        return None
    q_low = raw_query.casefold().strip()
    units = _extract_units_map(parsed)
    raw_text = file_obj["text"]
    fname = file_obj["name"]
    limit = _match_requested_limit(q_low, default=12, max_limit=25)

    # 1. Two-entity comparison ("compare iron and gold", "iron vs gold", "difference between X and Y").
    cmp_m = re.search(
        r"\bcompare\s+([A-Za-z0-9][A-Za-z0-9\s\-]{0,30}?)\s+(?:and|vs\.?|versus|with|to)\s+([A-Za-z0-9][A-Za-z0-9\s\-]{0,30}?)(?:\s+(?:on|by|in|for|density|mass|boil|melt|price|radius)\b|[?.!]*$)"
        r"|\b([A-Za-z0-9][A-Za-z0-9\-]{1,24})\s+(?:vs\.?|versus)\s+([A-Za-z0-9][A-Za-z0-9\-]{1,24})\b",
        raw_query,
        re.IGNORECASE,
    )
    if cmp_m:
        a_q = (cmp_m.group(1) or cmp_m.group(3) or "").strip().casefold()
        b_q = (cmp_m.group(2) or cmp_m.group(4) or "").strip().casefold()
        def _find_by_name(q_name: str) -> dict[str, Any] | None:
            for r in records:
                lbl = _rec_label(r).casefold()
                sym = str(r.get("symbol") or "").casefold()
                if lbl == q_name or (sym and sym == q_name):
                    return r
            for r in records:
                if q_name and q_name in _rec_label(r).casefold():
                    return r
            return None
        ra, rb = _find_by_name(a_q), _find_by_name(b_q)
        if ra is not None and rb is not None and ra is not rb:
            la, lb = _rec_label(ra), _rec_label(rb)
            shared_keys = [
                k for k in ra.keys()
                if k in rb and isinstance(ra[k], (str, int, float, bool)) and isinstance(rb[k], (str, int, float, bool))
                and k.casefold() not in {"summary", "description", "cpk-hex", "source", "spectral_img"}
                and not k.casefold().endswith(("_missing", "_encoded"))
            ]
            # Prioritize fields mentioned in query, then core scalar columns.
            q_toks = set(re.findall(r"[a-z]+", q_low))
            ranked_keys = sorted(
                shared_keys,
                key=lambda k: (
                    0 if (k.replace("_", " ").casefold() in q_low or (q_toks & set(k.casefold().split("_")))) else 1,
                    0 if k in {"symbol", "number", "category", "phase", "atomic_mass", "density", "melt", "boil", "price", "population"} else 1,
                ),
            )[:8]
            rows = [f"| Field | {la} | {lb} |", "|---|---|---|"]
            for k in ranked_keys:
                rows.append(
                    f"| {k.replace('_', ' ')} | {_format_val_unit(ra[k], k, units, q_low)} | {_format_val_unit(rb[k], k, units, q_low)} |"
                )
            sl, el = _locate_record_line(raw_text, la)
            return f"### Comparison in `{fname}`: {la} vs {lb}\n\n" + "\n".join(rows), sl, el

    # 2. Numeric aggregations ("average/mean/sum/total/min/max <field>").
    agg_m = re.search(r"\b(average|mean|avg|sum|total|minimum|maximum|min|max)\s+(?:of\s+)?(?:the\s+)?", q_low)
    if agg_m and not re.search(r"\bhow many\b", q_low):
        field = _match_numeric_field(q_low, records)
        if field:
            vals = [float(r[field]) for r in records if isinstance(r.get(field), (int, float)) and not isinstance(r.get(field), bool)]
            if vals:
                op = agg_m.group(1)
                if op in {"average", "mean", "avg"}:
                    res = round(sum(vals) / len(vals), 4)
                    lbl_op = "Average"
                elif op in {"sum", "total"}:
                    res = round(sum(vals), 4)
                    lbl_op = "Sum"
                elif op in {"min", "minimum"}:
                    res = min(vals)
                    lbl_op = "Minimum"
                else:
                    res = max(vals)
                    lbl_op = "Maximum"
                formatted = _format_val_unit(res, field, units, q_low)
                return (
                    f"### {lbl_op} `{field.replace('_', ' ')}` in `{fname}`\n\n"
                    f"**{lbl_op}:** **{formatted}** *(computed over {len(vals)} of {len(records)} records with numeric values)*.",
                    1,
                    min(20, len(raw_text.splitlines())),
                )

    # 3. Numeric filter ("<field> > 110", "<field> >= 15", "<field> < 20", "between 50 and 100").
    cmp_num_m = re.search(
        r"(?:(>=|<=|!=|==|>|<)|\b(greater than|more than|above|over|less than|below|under|at least|at most|equal to)\b)\s*(-?\d+(?:\.\d+)?)\b",
        q_low,
    )
    between_m = re.search(r"\bbetween\s+(-?\d+(?:\.\d+)?)\s+and\s+(-?\d+(?:\.\d+)?)\b", q_low)
    if cmp_num_m or between_m:
        field = _match_numeric_field(q_low, records)
        if field:
            matched_recs: list[tuple[float, dict[str, Any]]] = []
            cond_desc = ""
            if between_m:
                lo, hi = float(between_m.group(1)), float(between_m.group(2))
                if lo > hi:
                    lo, hi = hi, lo
                cond_desc = f"`{field}` between `{lo:g}` and `{hi:g}`"
                for r in records:
                    v = r.get(field)
                    if isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= float(v) <= hi:
                        matched_recs.append((float(v), r))
            else:
                assert cmp_num_m is not None
                op_raw = cmp_num_m.group(1) or cmp_num_m.group(2)
                num_s = cmp_num_m.group(3)
                thr = float(num_s)
                cond_desc = f"`{field} {op_raw} {thr:g}`"
                for r in records:
                    v = r.get(field)
                    if not isinstance(v, (int, float)) or isinstance(v, bool):
                        continue
                    fv = float(v)
                    ok = (
                        (fv > thr) if op_raw in {">", "greater than", "more than", "above", "over"}
                        else (fv >= thr) if op_raw in {">=", "at least"}
                        else (fv < thr) if op_raw in {"<", "less than", "below", "under"}
                        else (fv <= thr) if op_raw in {"<=", "at most"}
                        else (fv != thr) if op_raw == "!="
                        else (fv == thr)
                    )
                    if ok:
                        matched_recs.append((fv, r))
            if re.search(r"\b(?:how many|count)\b", q_low):
                return (
                    f"In `{fname}`, **{len(matched_recs)}** of {len(records)} records match {cond_desc}.",
                    1,
                    min(20, len(raw_text.splitlines())),
                )
            matched_recs.sort(key=lambda pair: pair[0])
            if matched_recs:
                shown = matched_recs[:limit]
                bullets = "\n".join(
                    f"- **{_rec_label(r)}**: {_format_val_unit(r[field], field, units, q_low)}"
                    for _, r in shown
                )
                extra = f"\n\n*(showing {len(shown)} of {len(matched_recs)} matches)*" if len(matched_recs) > len(shown) else ""
                return f"### Matches in `{fname}` ({cond_desc})\n\n{bullets}{extra}", 1, min(20, len(raw_text.splitlines()))
            return f"No records in `{fname}` matched {cond_desc}.", 1, 1

    # 4. Superlative / ranking ("heaviest", "lightest", "highest density", "top 5 densest").
    is_desc = bool(re.search(r"\b(?:highest|heaviest|largest|biggest|longest|most|max(?:imum)?|greatest|densest|hottest|expensive|oldest|top)\b", q_low))
    is_asc = bool(re.search(r"\b(?:lowest|lightest|smallest|shortest|least|min(?:imum)?|coldest|cheapest|youngest|bottom)\b", q_low))
    if (is_desc or is_asc) and not re.search(r"\bhow many\b", q_low):
        field = _match_numeric_field(q_low, records)
        if field:
            scored_vals = [
                (float(r[field]), r)
                for r in records
                if isinstance(r.get(field), (int, float)) and not isinstance(r.get(field), bool)
            ]
            if scored_vals:
                scored_vals.sort(key=lambda p: p[0], reverse=(is_desc and not is_asc))
                want_n = _match_requested_limit(q_low, default=1 if not re.search(r"\b(?:top|bottom|list|show)\b", q_low) else 5)
                top_rows = scored_vals[:want_n]
                sl, el = _locate_record_line(raw_text, _rec_label(top_rows[0][1]))
                order_lbl = "Highest" if (is_desc and not is_asc) else "Lowest"
                if want_n == 1:
                    _, rec0 = top_rows[0]
                    return (
                        f"### {order_lbl} `{field.replace('_', ' ')}` in `{fname}`\n\n"
                        f"**{_rec_label(rec0)}** — `{field.replace('_', ' ')}`: **{_format_val_unit(rec0[field], field, units, q_low)}** "
                        f"*(checked {len(scored_vals)} numeric records)*.",
                        sl,
                        el,
                    )
                bullets = "\n".join(
                    f"{i}. **{_rec_label(r)}** — {_format_val_unit(r[field], field, units, q_low)}"
                    for i, (_, r) in enumerate(top_rows, start=1)
                )
                return f"### {order_lbl} {len(top_rows)} by `{field.replace('_', ' ')}` in `{fname}`\n\n{bullets}", sl, el

    # 5. Count / filter / list by boolean, equality, or value match
    #    ("how many are Gas", "which elements are radioactive", "elements discovered by Marie Curie", "list all noble gases").
    is_count = bool(re.search(r"\b(?:how many|count|total number of)\b", q_low))
    is_list = bool(re.search(r"\b(?:which|list|show|find|give me|all)\b", q_low))
    if is_count or is_list:
        # 5a. Check exact boolean field mention (e.g. "radioactive" -> is_radioactive == True).
        bool_keys = {
            k for rec in records[:60] for k, v in rec.items() if isinstance(v, bool)
        }
        q_toks = set(re.findall(r"[a-z]+", q_low))
        for bk in sorted(bool_keys):
            b_words = {w for w in bk.casefold().replace("_", " ").split() if w not in {"is", "has", "flag", "missing"}}
            if b_words and (b_words & q_toks):
                want_bool = not bool(re.search(r"\b(?:not|non|aren't|false|without)\b", q_low))
                hits = [r for r in records if r.get(bk) is want_bool]
                if is_count:
                    return (
                        f"In `{fname}`, **{len(hits)}** of {len(records)} records have **`{bk}` = `{want_bool}`**.",
                        1,
                        min(20, len(raw_text.splitlines())),
                    )
                shown_b = hits[:limit]
                names = ", ".join(f"**{_rec_label(r)}**" for r in shown_b)
                extra = f" *(showing {len(shown_b)} of {len(hits)})*" if len(hits) > len(shown_b) else ""
                return (
                    f"### Records with `{bk}` = `{want_bool}` in `{fname}` ({len(hits)} total)\n\n{names}{extra}",
                    1,
                    min(20, len(raw_text.splitlines())),
                )

        # 5b. Check categorical/string value or phrase match (e.g. "noble gas", "Gas", "Marie Curie", "period 4").
        m_kv = re.search(r"\b(?:in|with|of|where)\s+([a-z][a-z_]{1,20})\s*(?:=|is|equals?)?\s*([A-Za-z0-9\-]+)\b", raw_query, re.IGNORECASE)
        if m_kv:
            k_cand, v_cand = m_kv.group(1).casefold(), m_kv.group(2).casefold()
            kv_hits = [
                r for r in records
                if any(rk.casefold() == k_cand and str(rv).casefold() == v_cand for rk, rv in r.items() if isinstance(rv, (str, int, float, bool)))
            ]
            if kv_hits:
                if is_count:
                    return (
                        f"In `{fname}`, **{len(kv_hits)}** of {len(records)} records have **`{k_cand}` = `{v_cand}`**.",
                        1,
                        min(20, len(raw_text.splitlines())),
                    )
                shown_kv = kv_hits[:limit]
                extra = f"\n\n*(showing {len(shown_kv)} of {len(kv_hits)})*" if len(kv_hits) > len(shown_kv) else ""
                return (
                    f"### Records where `{k_cand}` = `{v_cand}` in `{fname}` ({len(kv_hits)} total)\n\n"
                    + ", ".join(f"**{_rec_label(r)}**" for r in shown_kv)
                    + extra,
                    1,
                    min(20, len(raw_text.splitlines())),
                )

        # 5c. Match distinctive categorical value substrings ("noble gas" / "noble gases", "Marie Curie", "transition metal", "gas").
        val_hits: dict[str, set[int]] = {}
        for idx, rec in enumerate(records):
            for k, v in rec.items():
                if not isinstance(v, str) or k.casefold() in {"summary", "description", "appearance", "name", "title", "symbol"}:
                    continue
                vl = v.strip().casefold()
                if 2 <= len(vl) <= 40:
                    val_hits.setdefault(vl, set()).add(idx)
        # Prefer longest exact/singularized value match present in query.
        q_norm = re.sub(r"\bgases\b", "gas", q_low)
        q_norm = re.sub(r"\bmetals\b", "metal", q_norm)
        best_val = ""
        best_idxs: set[int] = set()
        for vl, idxs in val_hits.items():
            if len(idxs) == len(records) or not idxs:
                continue
            if re.search(rf"\b{re.escape(vl)}\b", q_norm) and len(vl) > len(best_val):
                best_val = vl
                best_idxs = idxs
        if best_val and best_idxs:
            matched = [records[i] for i in sorted(best_idxs)]
            if is_count:
                return (
                    f"In `{fname}`, **{len(matched)}** of {len(records)} records match **`{best_val}`**.",
                    1,
                    min(20, len(raw_text.splitlines())),
                )
            shown_v = matched[:limit]
            extra = f" *(showing {len(shown_v)} of {len(matched)})*" if len(matched) > len(shown_v) else ""
            return (
                f"### Records matching `{best_val}` in `{fname}` ({len(matched)} total)\n\n"
                + ", ".join(f"**{_rec_label(r)}**" for r in shown_v)
                + extra,
                1,
                min(20, len(raw_text.splitlines())),
            )

        # 5d. Plain total count ("how many items/elements are in elements.json").
        if is_count and re.search(r"\b(?:total|all|elements?|items?|records?|rows?|entries|in\s+total)\b", q_low):
            return f"`{fname}` contains **{len(records)}** records.", 1, min(20, len(raw_text.splitlines()))

    return None


def _find_json_record_answer(
    file_obj: dict[str, Any],
    q_terms: list[str],
    raw_query: str,
) -> tuple[str, int, int] | None:
    """Structured JSON Q&A: collection aggregations/filters/comparisons + single-record lookup."""
    if not file_obj["name"].casefold().endswith(".json"):
        return None
    raw_text = file_obj["text"]
    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError:
        return None

    records = _extract_collection_records(parsed)
    if not records:
        return None

    # Generalized collection rules run first (counts, stats, filters, superlatives, comparisons).
    coll_ans = _answer_json_collection_query(file_obj, parsed, records, raw_query)
    if coll_ans is not None:
        return coll_ans

    units = _extract_units_map(parsed)

    # Prefer records matching the rarest / primary entity term (e.g. "helium" over generic "atomic"/"number").
    term_df: dict[str, int] = {}
    rec_blobs: list[str] = []
    for rec in records:
        blob = " ".join(f"{k} {v}" for k, v in rec.items() if isinstance(v, (str, int, float, bool))).casefold()
        rec_blobs.append(blob)
        for t in q_terms:
            if re.search(rf"\b{re.escape(t)}\b", blob):
                term_df[t] = term_df.get(t, 0) + 1
    if not term_df:
        return None
    min_df = min(term_df.values())
    anchor_terms = [t for t, df in term_df.items() if df == min_df]

    scored: list[tuple[int, int, dict[str, Any]]] = []
    for rec, blob in zip(records, rec_blobs):
        name_val = _rec_label(rec).casefold()
        anchor_hits = sum(1 for t in anchor_terms if re.search(rf"\b{re.escape(t)}\b", blob))
        if anchor_hits == 0:
            continue
        exact_name = sum(1 for t in anchor_terms if t == name_val or re.search(rf"\b{re.escape(t)}\b", name_val))
        total_hits = sum(1 for t in q_terms if re.search(rf"\b{re.escape(t)}\b", blob))
        scored.append((exact_name * 10 + anchor_hits * 5 + total_hits, len(rec), rec))
    if not scored:
        return None
    scored.sort(key=lambda item: -item[0])
    rec = scored[0][2]

    label = _rec_label(rec)
    start_line, end_line = _locate_record_line(raw_text, label)

    q_low = raw_query.casefold()
    facts: list[str] = []
    for k, v in rec.items():
        if not isinstance(v, (str, int, float, bool)) or k.casefold() in {"summary", "description", "source", "spectral_img"}:
            continue
        if k.casefold().endswith(("_missing", "_encoded")):
            continue
        kl = k.replace("_", " ").casefold()
        k_toks = set(kl.split())
        q_toks = set(re.findall(r"[a-z]+", q_low))
        syn_hit = any(
            (q_toks & set(syns)) and (k_toks & set(syns))
            for syns in _FIELD_SYNONYMS.values()
        )
        stem_hit = any(
            (len(kl) >= 4 and any(t.startswith(kl) or kl.startswith(t) for t in q_toks if len(t) >= 4))
            for _ in (0,)
        )
        if any(t in kl for t in q_terms) or syn_hit or stem_hit or (k == "symbol") or ("atomic number" in q_low and k == "number") or (k in {"number", "atomic_mass", "category"}):
            facts.append(f"**{kl}**: `{_format_val_unit(v, k, units, q_low)}`")
        if len(facts) >= 8:
            break
    heading = f"**{label}**" if label else "Matching record"
    if rec.get("symbol"):
        heading += f" (`{rec['symbol']}`)"
    summary_txt = str(rec.get("summary") or rec.get("description") or "").strip()
    detail_line = f" — {', '.join(facts)}." if facts else "."
    if summary_txt:
        return f"{heading}{detail_line} {summary_txt}", start_line, end_line
    return f"{heading}{detail_line}", start_line, end_line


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

    known_names = {f["name"] for f in all_files}
    mentions = extract_file_mentions(raw_query, known_names)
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
            cleaned_raw = clean_text_for_summary(f["text"], f["name"])
            scan = sanitize_external_text(cleaned_raw)
            clean_body = scan.sanitized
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
    stripped_q = strip_file_mentions(raw_query, known_names).strip(" ?!.,:;-")
    is_bare_mention = not stripped_q
    if wants_summary or is_bare_mention:
        # Structured summary shortcut for CSV/TSV/JSON files (shows table/schema/stats instead of raw TextRank!).
        if len(selected) == 1:
            struct_sum = _summarize_csv_file(selected[0]) or _summarize_json_file(selected[0])
            if struct_sum is not None:
                body_md, ln_cnt = struct_sum
                return TaskResult(
                    task_id=task_id,
                    value={
                        "kind": "file_qa",
                        "query": "summary",
                        "matches": [
                            {
                                "file_name": selected[0]["name"],
                                "chunk_index": 1,
                                "start_line": 1,
                                "end_line": ln_cnt,
                                "excerpt": body_md,
                                "bm25": -100.0,
                            }
                        ],
                        "length_spec": compute_length_spec(raw_query, source_words=len(body_md.split()), options=options).to_dict(),
                        "injection_flagged": False,
                    },
                    confidence=0.95,
                    source="session_file_structured",
                    elapsed_ms=(time.perf_counter() - started) * 1000.0,
                    citations=[
                        Citation(
                            source="session_file",
                            title=f"{selected[0]['name']} (lines 1–{ln_cnt})",
                            snippet=body_md[:200],
                        )
                    ],
                )
        cleaned_entries: list[tuple[dict[str, Any], str, bool, int]] = []
        total_src_words = 0
        for f in selected:
            cleaned_raw = clean_text_for_summary(f["text"], f["name"])
            scan = sanitize_external_text(cleaned_raw)
            clean_body = scan.sanitized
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
            # Fill cleanly toward user's requested word target when source has enough readable words.
            prose_lines = [ln for ln in clean_body.splitlines() if len(ln.split()) >= 5]
            summary_input = "\n".join(prose_lines) if len(prose_lines) >= 3 else clean_body
            from assistant.nlp.length_control import select_to_word_target

            target_w = (
                min(per_file_cap, int(sum(ls.approx_band_words) / 2))
                if ls.approx_band_words
                else per_file_cap
            )
            filled_body, _meta = select_to_word_target(
                summary_input, target_w, hard_cap=per_file_cap, mode=ls.mode
            )
            if filled_body:
                capped_sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", filled_body) if s.strip()]
                used = len(filled_body.split())
            else:
                capped_sents = [clean_body[:800]] if clean_body else []
                used = len(capped_sents[0].split()) if capped_sents else 0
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

    # 4. Cross-file / single-file Q&A: structured JSON/CSV lookup first, then chunked FTS5 BM25
    q_terms = _file_qa_query_terms(raw_query, known_names)
    struct_matches: list[dict[str, Any]] = []
    struct_citations: list[Citation] = []
    for f in selected:
        ans = None
        if f["name"].casefold().endswith(".json"):
            try:
                dot_hit = _lookup_json_path(json.loads(f["text"]), raw_query)
            except json.JSONDecodeError:
                dot_hit = None
            if dot_hit is not None:
                dpath, dval = dot_hit
                formatted_v = json.dumps(dval, ensure_ascii=False) if isinstance(dval, (dict, list)) else str(dval)
                ans = (f"### `{f['name']}` — `{dpath}`\n\n**`{dpath}`** = `{formatted_v[:400]}`", 1, max(1, len(f["text"].splitlines())))
        if ans is None:
            ans = _find_json_record_answer(f, q_terms, raw_query) or _find_csv_record_answer(f, q_terms, raw_query)
        if ans is not None:
            prose, s_line, e_line = ans
            scan = sanitize_external_text(prose)
            src_kind = "session_file_csv" if f["name"].casefold().endswith((".csv", ".tsv")) else "session_file_json"
            struct_matches.append(
                {
                    "file_name": f["name"],
                    "chunk_index": 1,
                    "start_line": s_line,
                    "end_line": e_line,
                    "excerpt": scan.sanitized,
                    "bm25": -100.0,
                }
            )
            struct_citations.append(
                Citation(
                    source=src_kind,
                    title=f"{f['name']} (lines {s_line}–{e_line})",
                    snippet=scan.sanitized[:200],
                )
            )
    if struct_matches:
        ls = compute_length_spec(raw_query, source_words=sum(len(m["excerpt"].split()) for m in struct_matches), options=options)
        for m in struct_matches:
            m["excerpt"] = cap_text_words(m["excerpt"], ls.whole_max_words, hard=(ls.mode == "compulsory"))
        return TaskResult(
            task_id=task_id,
            value={
                "kind": "file_qa",
                "query": " ".join(q_terms),
                "matches": struct_matches[:3],
                "length_spec": ls.to_dict(),
                "injection_flagged": False,
            },
            confidence=0.94,
            source=struct_citations[0].source,
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
            citations=struct_citations[:3],
        )

    fts_query = " ".join(q_terms)
    target_names = [f["name"] for f in selected] if mentions or attachments else None
    hits = session_store.search_file_chunks(session_id, fts_query, file_names=target_names, limit=12)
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

    # Filter out unrelated chunks (e.g., Iridium when querying Helium) by preferring rarest query term hits!
    term_df: dict[str, int] = {}
    hit_term_sets: list[set[str]] = []
    for h in hits:
        bl = h["body"].casefold()
        matched_t = {t for t in q_terms if re.search(rf"\b{re.escape(t)}\b", bl)}
        hit_term_sets.append(matched_t)
        for t in matched_t:
            term_df[t] = term_df.get(t, 0) + 1
    if term_df:
        min_df = min(term_df.values())
        rare_terms = {t for t, df in term_df.items() if df == min_df}
        focused = [(h, ms) for h, ms in zip(hits, hit_term_sets) if ms & rare_terms]
        if focused:
            focused.sort(key=lambda pair: (-len(pair[1]), pair[0]["bm25"]))
            hits = [h for h, _ in focused]
        else:
            paired = sorted(zip(hits, hit_term_sets), key=lambda pair: (-len(pair[1]), pair[0]["bm25"]))
            hits = [h for h, _ in paired]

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
        cleaned_chunk = clean_text_for_summary(h["body"], h["file_name"])
        scan = sanitize_external_text(cleaned_chunk)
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
