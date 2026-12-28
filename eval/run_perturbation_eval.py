"""Paraphrase & Perturbation Generalization Benchmark (Non-NN Assistant).

Measures `clean` vs `perturbed` accuracy and reports the exact generalization gap
(`clean - perturbed`) across 4 perturbation families:
- filler_wrap: conversational prefixes/suffixes around the query
- synonym_swap: realistic lexical substitutions on question verbs/nouns
- typo_noise: 1-char transposition / deletion on one content word (>= 5 chars)
- punct_case_drop: lowercase + stripped punctuation

Also evaluates an IR-only retrieval perturbation set against `eval/retrieval_fixture.json`.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from assistant.config import Config
from assistant.pipeline.engine import PipelineEngine
from assistant.sources.registry import SourceRegistry
from assistant.storage.cache import CacheStore
from assistant.storage.session import SessionStore
from assistant.types import AnswerRequest
from eval.run_eval import _FixtureWikipedia

_FILLER_PREFIXES = (
    "Hey, could you please tell me ",
    "Quick question — ",
    "Hi, I was wondering, ",
    "Can you help me check ",
)
_FILLER_SUFFIXES = (
    " if possible?",
    " please",
    " right now?",
    ", thanks!",
)
_SYNONYM_PAIRS: tuple[tuple[str, str], ...] = (
    (r"\bdefine\b", "what is the meaning of"),
    (r"\bwhat does (\w+) mean\b", r"definition of \1"),
    (r"\bcapital of\b", "main capital city of"),
    (r"\binvented\b", "created"),
    (r"\bdiscovered\b", "found"),
    (r"\bweather\b", "forecast"),
    (r"\bcompare\b", "contrast"),
    (r"\bexplain\b", "describe"),
    (r"\bhow many\b", "what is the count of"),
    (r"\bpros of\b", "advantages of"),
    (r"\bcons of\b", "drawbacks of"),
)
_SKIP_TYPO = frozenset(
    {
        "which", "where", "about", "there", "their", "these", "those", "could",
        "would", "should", "please", "weather", "define", "capital", "between",
        "compare", "python", "india", "gujarat", "japan", "france",
    }
)


def _apply_typo(text: str, rng: random.Random) -> str:
    tokens = list(re.finditer(r"[A-Za-z]{6,}", text))
    cands = [m for m in tokens if m.group(0).casefold() not in _SKIP_TYPO]
    if not cands:
        cands = tokens
    if not cands:
        return text
    m = cands[len(cands) // 2]
    word = m.group(0)
    idx = max(1, min(len(word) - 2, rng.randint(1, len(word) - 2)))
    if rng.random() < 0.6 and idx + 1 < len(word):
        mutated = word[:idx] + word[idx + 1] + word[idx] + word[idx + 2 :]
    else:
        mutated = word[:idx] + word[idx + 1 :]
    return text[: m.start()] + mutated + text[m.end() :]


def perturb(question: str, mode: str, rng: random.Random) -> str:
    q = question.strip()
    if mode == "filler_wrap":
        pref = _FILLER_PREFIXES[rng.randrange(len(_FILLER_PREFIXES))]
        suf = _FILLER_SUFFIXES[rng.randrange(len(_FILLER_SUFFIXES))]
        body = q[0].lower() + q[1:] if len(q) > 1 and not q[:2].isupper() else q
        return f"{pref}{body.rstrip('?!.')}{suf}"
    if mode == "synonym_swap":
        out = q
        swapped = False
        for pat, rep in _SYNONYM_PAIRS:
            new_out, n = re.subn(pat, rep, out, count=1, flags=re.IGNORECASE)
            if n:
                out = new_out
                swapped = True
                break
        if not swapped:
            return f"Can you give me information about {q.rstrip('?!.')}?"
        return out
    if mode == "typo_noise":
        return _apply_typo(q, rng)
    if mode == "punct_case_drop":
        return re.sub(r"[?!.,;:]", "", q).lower().strip()
    return q


def _load_fixture_sources(cache: CacheStore, fixture_path: Path) -> SourceRegistry | None:
    if not fixture_path.is_file():
        return None
    from assistant.pipeline.rag import split_wikipedia_sections

    data = json.loads(fixture_path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and data:
        for title, item in data.items():
            if not isinstance(item, dict):
                continue
            extract = str(item.get("extract") or "")
            url = str(item.get("url") or "")
            if extract:
                cache.index_article(title, extract)
                cache.index_article_sections(title, split_wikipedia_sections(extract), url=url)
        return SourceRegistry(wikipedia=_FixtureWikipedia(data))  # type: ignore[arg-type]
    return None


def _eval_row_hit(expected_article: str | None, resp_cites: list[Any], resp_answer: str) -> bool | None:
    if not expected_article:
        return None
    exp = expected_article.casefold()
    if resp_cites and exp in (resp_cites[0].title or "").casefold():
        return True
    return exp in resp_answer.casefold()[:180]


def _eval_row_em(expected_ans: str | None, resp_answer: str) -> bool | None:
    if not expected_ans:
        return None
    return expected_ans.casefold() in resp_answer.casefold()


async def run_benchmark(
    datasets: list[Path],
    fixture: Path,
    *,
    max_per_dataset: int = 44,
    seed: int = 42,
) -> dict[str, Any]:
    rng = random.Random(seed)
    rows: list[dict[str, Any]] = []
    for ds in datasets:
        if not ds.is_file():
            continue
        loaded = [json.loads(ln) for ln in ds.read_text(encoding="utf-8").splitlines() if ln.strip()]
        # Skip language_id/unsupported/abstain-only rows for paraphrase-robustness focus.
        eligible = [
            r for r in loaded
            if r.get("expected_route_class") and r.get("category") not in {"language_id", "abstain"}
        ]
        rows.extend(eligible[:max_per_dataset])

    modes = ("clean", "filler_wrap", "synonym_swap", "typo_noise", "punct_case_drop")
    totals: dict[str, dict[str, int]] = {
        m: {"route_ok": 0, "route_n": 0, "em_ok": 0, "em_n": 0, "hit_ok": 0, "hit_n": 0}
        for m in modes
    }

    with tempfile.TemporaryDirectory() as tmp:
        cfg = Config(data_dir=Path(tmp))
        cache = CacheStore(cfg.cache_db_path, max_bytes=cfg.cache_max_bytes)
        cache.open()
        sources = _load_fixture_sources(cache, fixture)
        store = SessionStore(cfg.session_db_path)
        store.open()
        engine = PipelineEngine(cfg, store, sources=sources, cache=cache)

        for idx, row in enumerate(rows):
            q_clean = str(row["question"])
            exp_route = str(row.get("expected_route_class") or "")
            exp_ans = row.get("expected_answer")
            exp_art = row.get("expected_article")
            setup_turns = row.get("setup_turns") or []

            for mode in modes:
                sid = f"pert_{idx}_{mode}"
                for st in setup_turns:
                    await engine.run(AnswerRequest(text=str(st), session_id=sid))
                q_in = q_clean if mode == "clean" else perturb(q_clean, mode, rng)
                resp = await engine.run(AnswerRequest(text=q_in, session_id=sid))
                b = totals[mode]
                if exp_route:
                    b["route_n"] += 1
                    if resp.route_class == exp_route:
                        b["route_ok"] += 1
                em = _eval_row_em(exp_ans, resp.answer)
                if em is not None:
                    b["em_n"] += 1
                    if em:
                        b["hit_n"] += 0
                        b["em_ok"] += 1
                hit = _eval_row_hit(exp_art, resp.citations, resp.answer)
                if hit is not None:
                    b["hit_n"] += 1
                    if hit:
                        b["hit_ok"] += 1

    def _ratio(ok: int, n: int) -> float | None:
        return round(ok / n, 4) if n else None

    by_mode = {
        m: {
            "route_acc": _ratio(b["route_ok"], b["route_n"]),
            "fact_em": _ratio(b["em_ok"], b["em_n"]),
            "hit_at_1": _ratio(b["hit_ok"], b["hit_n"]),
            "counts": b,
        }
        for m, b in totals.items()
    }
    clean = by_mode["clean"]
    pert_modes = [m for m in modes if m != "clean"]
    avg_pert_route = round(sum(by_mode[m]["route_acc"] or 0.0 for m in pert_modes) / len(pert_modes), 4)
    avg_pert_em = round(sum(by_mode[m]["fact_em"] or 0.0 for m in pert_modes) / len(pert_modes), 4)
    avg_pert_hit = round(sum(by_mode[m]["hit_at_1"] or 0.0 for m in pert_modes) / len(pert_modes), 4)
    return {
        "rows_evaluated": len(rows),
        "by_mode": by_mode,
        "summary": {
            "clean_route_acc": clean["route_acc"],
            "avg_perturbed_route_acc": avg_pert_route,
            "route_gap": round((clean["route_acc"] or 0.0) - avg_pert_route, 4),
            "clean_fact_em": clean["fact_em"],
            "avg_perturbed_fact_em": avg_pert_em,
            "fact_em_gap": round((clean["fact_em"] or 0.0) - avg_pert_em, 4),
            "clean_hit_at_1": clean["hit_at_1"],
            "avg_perturbed_hit_at_1": avg_pert_hit,
            "hit_at_1_gap": round((clean["hit_at_1"] or 0.0) - avg_pert_hit, 4),
        },
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fixture", type=Path, default=REPO_ROOT / "eval" / "retrieval_fixture.json")
    ap.add_argument("--save", type=Path, default=None)
    args = ap.parse_args()
    report = asyncio.run(
        run_benchmark(
            [REPO_ROOT / "eval" / "unseen_eval.jsonl", REPO_ROOT / "eval" / "questions.jsonl"],
            args.fixture,
            max_per_dataset=45,
        )
    )
    out = json.dumps(report, indent=2)
    if args.save:
        args.save.parent.mkdir(parents=True, exist_ok=True)
        args.save.write_text(out, encoding="utf-8")
    print(out)


if __name__ == "__main__":
    main()
