"""Phase 0 evaluation harness (build-plan §15).

Runs a JSONL evaluation set against the in-process PipelineEngine and reports:
- retrieval hit@1
- fact exact-match rate (case-insensitive substring on expected_answer)
- abstain rate (overall) and abstain accuracy (on labeled rows)
- route class accuracy
- latency p50 and p95 (ms)
- language, script, romanized, and mixed-language accuracy
- incorrect-English classification rate (romanized non-English misread as en)
- per-category summary

Supports multi-turn `setup_turns`, baseline report saving (`--save-report`),
regression comparison (`--compare`), and deterministic 30-answer human fluency
rating export (`--fluency-md`).
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import math
import random
import sys
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from assistant.config import Config
from assistant.pipeline.engine import PipelineEngine
from assistant.sources.base import HttpSourceClient
from assistant.sources.open_meteo import OpenMeteoClient
from assistant.sources.registry import SourceRegistry
from assistant.sources.wikidata import WikidataClient
from assistant.sources.wikipedia import WikipediaClient
from assistant.storage.cache import CacheStore
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest

VALID_CATEGORIES = frozenset(
    {
        "factoid",
        "definition",
        "live_data",
        "maths",
        "place",
        "comparison",
        "pragmatic",
        "memory",
        "creative",
        "procedural",
        "social",
        "abstain",
        "language_id",
    }
)


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return ordered[idx]


def load_dataset(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        item = json.loads(stripped)
        if not isinstance(item, dict) or "question" not in item:
            raise ValueError(f"{path}:{lineno}: each row must be a JSON object with 'question'")
        rows.append(item)
    return rows


def select_fluency_sample(
    records: list[dict[str, Any]], *, sample_size: int = 30, seed: int = 42
) -> list[dict[str, Any]]:
    """Deterministically select a stratified sample across categories."""
    if len(records) <= sample_size:
        return list(records)
    rng = random.Random(seed)
    by_cat: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in records:
        by_cat[rec["category"]].append(rec)
    for items in by_cat.values():
        rng.shuffle(items)

    chosen: list[dict[str, Any]] = []
    cats = sorted(by_cat.keys())
    round_idx = 0
    while len(chosen) < sample_size:
        added_any = False
        for cat in cats:
            bucket = by_cat[cat]
            if round_idx < len(bucket) and len(chosen) < sample_size:
                chosen.append(bucket[round_idx])
                added_any = True
        if not added_any:
            break
        round_idx += 1
    return chosen


def render_fluency_markdown(sample: list[dict[str, Any]], dataset_path: Path) -> str:
    lines = [
        "# Human Fluency Review Sheet (Phase 0)",
        "",
        f"- Dataset: `{dataset_path.name}`",
        f"- Sample size: **{len(sample)}** answers (stratified, seed=42)",
        "- Scale: **1** = broken/garbled · **2** = awkward/wrong shape · **3** = understandable · **4** = natural · **5** = crisp and natural",
        "",
        "| # | Category | Question | Answer (truncated) | Route | Conf | Fluency (1–5) | Notes |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for idx, rec in enumerate(sample, start=1):
        q = rec["question"].replace("|", "\\|").replace("\n", " ")[:70]
        a = rec["answer"].replace("|", "\\|").replace("\n", " ")[:120]
        lines.append(
            f"| {idx} | {rec['category']} | {q} | {a} | {rec['route_class']} | {rec['confidence']:.2f} | _pending_ |  |"
        )
    lines.extend(
        [
            "",
            "## Summary",
            "",
            "- Mean fluency: `_pending_`",
            "- Count rated <= 2: `_pending_`",
        ]
    )
    return "\n".join(lines) + "\n"


def _rate(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


class _FixtureWikipedia:
    """Offline deterministic Wikipedia stub backed by eval/retrieval_fixture.json."""

    def __init__(self, data: dict[str, dict[str, str]]) -> None:
        self._data = data

    async def summary(self, title: str) -> dict[str, Any] | None:
        from assistant.types import Citation

        clean = title.strip().casefold()
        for k, v in self._data.items():
            if k.casefold() == clean:
                extract = str(v.get("extract") or "")
                lead = extract.split("\n\n==", 1)[0].strip()
                url = str(v.get("url") or "")
                return {
                    "title": k,
                    "extract": lead,
                    "description": "",
                    "type": "standard",
                    "url": url,
                    "stale": False,
                    "from_cache": True,
                    "citation": Citation(source="wikipedia_summary", title=k, url=url, snippet=lead[:220]),
                }
        return None

    async def search(self, query: str, *, limit: int = 5) -> list[dict[str, Any]]:
        from assistant.pipeline.ir_v2 import score_and_rank_rows
        from assistant.types import Citation

        cand_rows = [
            {
                "title": title,
                "heading": "",
                "body": str(item.get("extract") or ""),
                "url": str(item.get("url") or ""),
            }
            for title, item in self._data.items()
        ]
        ranked = score_and_rank_rows(query, cand_rows, doc_id_fn=lambda r: str(r["title"]))
        out: list[dict[str, Any]] = []
        for sd in ranked[:limit]:
            # Require at least weak lexical or char-ngram relevance (reject pure noise).
            if sd.bm25f < 0.35 and sd.char_cos < 0.14:
                continue
            extract = str(sd.row.get("body") or "")
            url = str(sd.row.get("url") or "")
            out.append(
                {
                    "title": sd.row["title"],
                    "snippet": extract[:220],
                    "url": url,
                    "stale": False,
                    "from_cache": True,
                    "citation": Citation(
                        source="wikipedia_search",
                        title=sd.row["title"],
                        url=url,
                        snippet=extract[:220],
                    ),
                }
            )
        return out

    async def extract(self, title: str, *, chars: int = 2000) -> dict[str, Any] | None:
        from assistant.types import Citation

        clean = title.strip().casefold()
        for k, v in self._data.items():
            if k.casefold() == clean:
                body = str(v.get("extract") or "")[:chars]
                url = str(v.get("url") or "")
                return {
                    "title": k,
                    "extract": body,
                    "url": url,
                    "stale": False,
                    "from_cache": True,
                    "citation": Citation(source="wikipedia_extract", title=k, url=url, snippet=body[:220]),
                }
        return None


async def evaluate(
    rows: list[dict[str, Any]],
    *,
    online: bool = False,
    cache_dir: Path | None = None,
    fixture_path: Path | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        data_dir = cache_dir if cache_dir is not None else tmp_path
        cfg = Config.from_env(data_dir=data_dir, web_dir=REPO_ROOT / "web")
        sessions = SessionStore(tmp_path / "eval_sessions.sqlite3")
        sessions.open()
        cache: CacheStore | None = None
        http: HttpSourceClient | None = None
        sources: SourceRegistry | None = None
        if online:
            cache = CacheStore(cfg.cache_db_path, max_bytes=cfg.cache_max_bytes)
            cache.open()
            http = HttpSourceClient(cache, cfg.source_policies, user_agent=cfg.user_agent)
            await http.start()
            sources = SourceRegistry(
                wikipedia=WikipediaClient(http, cache),
                wikidata=WikidataClient(http),
                open_meteo=OpenMeteoClient(http),
            )
        elif fixture_path is not None and fixture_path.is_file():
            cache = CacheStore(tmp_path / "fixture_cache.sqlite3", max_bytes=cfg.cache_max_bytes)
            cache.open()
            fixture_data = json.loads(fixture_path.read_text(encoding="utf-8"))
            from assistant.pipeline.rag import split_wikipedia_sections

            for f_title, f_item in fixture_data.items():
                body = str(f_item.get("extract") or "")
                if body:
                    cache.index_article(f_title, body)
                    cache.index_article_sections(
                        f_title, split_wikipedia_sections(body), url=str(f_item.get("url") or "")
                    )
            sources = SourceRegistry(wikipedia=_FixtureWikipedia(fixture_data))  # type: ignore[arg-type]
        engine = PipelineEngine(cfg, sessions, sources=sources, cache=cache)

        latencies: list[float] = []
        abstain_count = 0
        fact_total = fact_hit = 0
        retrieval_total = retrieval_hit = 0
        abstain_total = abstain_hit = 0
        route_total = route_hit = 0
        lang_total = lang_hit = 0
        script_total = script_hit = 0
        roman_total = roman_hit = roman_misread_en = 0
        mixed_total = mixed_hit = 0
        cat_stats: dict[str, dict[str, Any]] = defaultdict(
            lambda: {"count": 0, "abstained": 0, "route_hit": 0, "route_total": 0, "fact_hit": 0, "fact_total": 0}
        )
        records: list[dict[str, Any]] = []

        try:
            for idx, row in enumerate(rows):
                sid = f"eval-{idx}"
                for setup_text in row.get("setup_turns") or []:
                    await engine.run(AnswerRequest(session_id=sid, text=str(setup_text)))

                resp = await engine.run(AnswerRequest(session_id=sid, text=row["question"]))
                cat = row.get("category", "uncategorized")
                cs = cat_stats[cat]
                cs["count"] += 1
                latencies.append(resp.elapsed_ms)

                abstained = resp.confidence < 0.4
                if abstained:
                    abstain_count += 1
                    cs["abstained"] += 1

                expected_ans = row.get("expected_answer")
                if expected_ans:
                    fact_total += 1
                    cs["fact_total"] += 1
                    if str(expected_ans).casefold() in resp.answer.casefold():
                        fact_hit += 1
                        cs["fact_hit"] += 1

                expected_art = row.get("expected_article")
                if expected_art:
                    retrieval_total += 1
                    if resp.citations and resp.citations[0].title.casefold() == str(expected_art).casefold():
                        retrieval_hit += 1

                if "should_abstain" in row:
                    abstain_total += 1
                    if abstained == bool(row["should_abstain"]):
                        abstain_hit += 1

                expected_route = row.get("expected_route_class")
                if expected_route:
                    route_total += 1
                    cs["route_total"] += 1
                    if resp.route_class == expected_route:
                        route_hit += 1
                        cs["route_hit"] += 1

                if row.get("expected_language"):
                    lang_total += 1
                    if resp.language.language == row["expected_language"]:
                        lang_hit += 1

                if row.get("expected_script"):
                    script_total += 1
                    if resp.language.script == row["expected_script"]:
                        script_hit += 1

                if row.get("expected_romanized"):
                    roman_total += 1
                    if resp.language.romanized:
                        roman_hit += 1
                    if resp.language.language == "en":
                        roman_misread_en += 1

                if "expected_mixed" in row:
                    mixed_total += 1
                    if resp.language.mixed == bool(row["expected_mixed"]):
                        mixed_hit += 1

                records.append(
                    {
                        "category": cat,
                        "question": row["question"],
                        "answer": resp.answer,
                        "route_class": resp.route_class,
                        "confidence": round(resp.confidence, 4),
                        "elapsed_ms": round(resp.elapsed_ms, 3),
                        "language": resp.language.language,
                        "script": resp.language.script,
                        "romanized": resp.language.romanized,
                        "mixed": resp.language.mixed,
                    }
                )
        finally:
            if http is not None:
                await http.close()
            if cache is not None:
                cache.close()
            sessions.close()

    by_category = {
        cat: {
            "count": st["count"],
            "abstain_rate": _rate(st["abstained"], st["count"]),
            "route_accuracy": _rate(st["route_hit"], st["route_total"]),
            "fact_exact_match": _rate(st["fact_hit"], st["fact_total"]),
        }
        for cat, st in sorted(cat_stats.items())
    }

    report = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "total": len(rows),
        "metrics": {
            "retrieval_hit_at_1": _rate(retrieval_hit, retrieval_total),
            "fact_exact_match": _rate(fact_hit, fact_total),
            "abstain_rate": _rate(abstain_count, len(rows)),
            "abstain_accuracy": _rate(abstain_hit, abstain_total),
            "route_accuracy": _rate(route_hit, route_total),
            "language_accuracy": _rate(lang_hit, lang_total),
            "script_accuracy": _rate(script_hit, script_total),
            "romanized_accuracy": _rate(roman_hit, roman_total),
            "mixed_accuracy": _rate(mixed_hit, mixed_total),
            "incorrect_english_rate": _rate(roman_misread_en, roman_total),
            "latency_p50_ms": round(percentile(latencies, 50), 3),
            "latency_p95_ms": round(percentile(latencies, 95), 3),
        },
        "counts": {
            "retrieval_labeled": retrieval_total,
            "fact_labeled": fact_total,
            "abstain_labeled": abstain_total,
            "route_labeled": route_total,
            "language_labeled": lang_total,
            "script_labeled": script_total,
            "romanized_labeled": roman_total,
            "mixed_labeled": mixed_total,
        },
        "by_category": by_category,
    }
    return report, records


def compare_reports(current: dict[str, Any], baseline: dict[str, Any]) -> dict[str, float]:
    deltas: dict[str, float] = {}
    cur_m = current.get("metrics", {})
    base_m = baseline.get("metrics", {})
    for key, cur_val in cur_m.items():
        base_val = base_m.get(key)
        if isinstance(cur_val, (int, float)) and isinstance(base_val, (int, float)):
            deltas[key] = round(cur_val - base_val, 4)
    return deltas


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run Non-NN Assistant evaluation.")
    parser.add_argument(
        "--dataset",
        type=Path,
        default=REPO_ROOT / "eval" / "questions.jsonl",
        help="Path to JSONL evaluation dataset",
    )
    parser.add_argument("--save-report", type=Path, default=None, help="Write JSON report to path")
    parser.add_argument("--compare", type=Path, default=None, help="Compare metrics against baseline JSON")
    parser.add_argument(
        "--fluency-md",
        type=Path,
        default=None,
        help="Write stratified 30-answer human fluency review sheet (Markdown)",
    )
    parser.add_argument(
        "--online",
        action="store_true",
        help="Enable live Wikipedia, Wikidata, and Open-Meteo adapters (rate-limited)",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=None,
        help="Optional persistent cache directory when running with --online",
    )
    parser.add_argument(
        "--fixture",
        type=Path,
        default=None,
        help="Optional offline JSON retrieval fixture snapshot for deterministic hit@1",
    )
    parser.add_argument(
        "--categories",
        default=None,
        help="Comma-separated category filter (e.g. factoid,live_data)",
    )
    args = parser.parse_args(argv)
    if not args.dataset.is_file():
        print(f"Dataset not found: {args.dataset}", file=sys.stderr)
        sys.exit(2)

    rows = load_dataset(args.dataset)
    if args.categories:
        allowed = {c.strip() for c in args.categories.split(",") if c.strip()}
        rows = [r for r in rows if r.get("category") in allowed]
    report, records = asyncio.run(
        evaluate(rows, online=args.online, cache_dir=args.cache_dir, fixture_path=args.fixture)
    )

    if args.compare:
        baseline = json.loads(args.compare.read_text(encoding="utf-8"))
        report["delta_vs_baseline"] = compare_reports(report, baseline)

    if args.save_report:
        args.save_report.parent.mkdir(parents=True, exist_ok=True)
        args.save_report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    if args.fluency_md:
        sample = select_fluency_sample(records, sample_size=30, seed=42)
        args.fluency_md.parent.mkdir(parents=True, exist_ok=True)
        args.fluency_md.write_text(
            render_fluency_markdown(sample, args.dataset), encoding="utf-8"
        )

    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
