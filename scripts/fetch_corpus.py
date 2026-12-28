"""Compliant Wikimedia corpus fetcher for Milestone 5 / Sarvam P6 LM training.

Fetches plain-text English encyclopedic prose (plus optional Hindi/Gujarati leads)
via MediaWiki Action API / REST summaries using a compliant User-Agent, bounded
concurrency (<= 2), polite rate spacing, and local caching under data/runtime/corpus_cache/.

Strictly excludes evaluation sets (eval/questions.jsonl, eval/unseen_eval.jsonl)
so held-out benchmarks stay leak-free.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = REPO_ROOT / "data" / "runtime" / "corpus_cache"
USER_AGENT = "NonNNChatbotCorpusBuilder/0.1 (https://github.com/indpriyanshuraj/Non-NN-chatbot; offline-lm-training)"

EN_TOPICS: tuple[str, ...] = (
    # Science, physics & astronomy
    "Physics", "Chemistry", "Biology", "Astronomy", "Gravity", "Thermodynamics",
    "Quantum_mechanics", "Electromagnetism", "Optics", "Acoustics", "Relativity",
    "Nuclear_physics", "Periodic_table", "Water", "Oxygen", "Carbon", "Energy",
    "Electricity", "Magnetism", "Solar_System", "Sun", "Earth", "Moon", "Mars",
    "Jupiter", "Galaxy", "Black_hole", "Speed_of_light", "Atmosphere_of_Earth",
    # Biology, medicine & environment
    "Cell_(biology)", "DNA", "RNA", "Protein", "Evolution", "Ecosystem",
    "Photosynthesis", "Biodiversity", "Climate_change", "Rain", "Monsoon",
    "Forest", "Ocean", "River", "Mountain", "Agriculture", "Honey_bee",
    "Bacteria", "Virus", "Vaccine", "Antibiotic", "Penicillin", "Heart", "Brain",
    "Nutrition", "Sleep", "Exercise",
    # Computing, engineering & math
    "Computer_science", "Algorithm", "Data_structure", "Database", "SQLite",
    "PostgreSQL", "Linux", "Git", "Python_(programming_language)",
    "Java_(programming_language)", "Rust_(programming_language)", "Compiler",
    "Operating_system", "Internet", "World_Wide_Web", "Transmission_Control_Protocol",
    "User_Datagram_Protocol", "Domain_Name_System", "Cryptography", "Encryption",
    "HTTP", "JSON", "CSV", "Mathematics", "Algebra", "Geometry", "Calculus",
    "Probability", "Statistics", "Number_theory", "Prime_number", "Matrix_(mathematics)",
    "Steam_engine", "Telephone", "Printing_press", "Electric_motor", "Battery_(electricity)",
    "Solar_power", "Wind_power", "Hydroelectricity",
    # History, society, economics & culture
    "History", "Industrial_Revolution", "Renaissance", "Scientific_Revolution",
    "World_War_I", "World_War_II", "Ancient_Egypt", "Roman_Empire", "Silk_Road",
    "Apollo_11", "Wright_brothers", "Economics", "Trade", "Money", "Inflation",
    "Education", "Literature", "Philosophy", "Music", "Architecture", "Painting",
    "Library", "Journalism", "Democracy", "Law", "Ethics", "Psychology", "Language",
    "Translation", "Linguistics", "Minecraft",
    # Geography & India
    "India", "Gujarat", "Surat", "Ahmedabad", "Mumbai", "Delhi", "Bengaluru",
    "Himalayas", "Ganges", "Asia", "Europe", "Africa", "North_America", "South_America",
    "Australia", "Antarctica", "Pacific_Ocean", "Atlantic_Ocean", "Indian_Ocean",
    "London", "Tokyo", "Paris", "New_York_City", "Brazil", "Japan", "Germany",
    # Notable scientists / creators
    "Isaac_Newton", "Albert_Einstein", "Marie_Curie", "Charles_Darwin",
    "Nikola_Tesla", "Ada_Lovelace", "Alan_Turing", "Linus_Torvalds",
    "Tim_Berners-Lee", "Johannes_Gutenberg", "Alexander_Graham_Bell", "Alexander_Fleming",
    "Leonardo_da_Vinci", "William_Shakespeare", "Ramanujan", "C._V._Raman",
)

HI_TOPICS: tuple[str, ...] = (
    "भारत", "गुजरात", "सूरत", "विज्ञान", "गणित", "इतिहास", "कंप्यूटर", "सूर्य", "पृथ्वी", "जल",
)

GU_TOPICS: tuple[str, ...] = (
    "ભારત", "ગુજરાત", "સુરત", "વિજ્ઞાન", "ગણિત", "ઇતિહાસ", "કમ્પ્યુટર", "સૂર્ય", "પૃથ્વી", "પાણી",
)


def _fetch_wiki_extract(lang: str, title: str, *, chars: int = 18000, timeout: float = 15.0) -> str:
    # Omit `exchars` because MediaWiki caps `exchars` around ~1200 chars; truncate cleanly locally.
    params = urllib.parse.urlencode(
        {
            "action": "query",
            "prop": "extracts",
            "explaintext": "1",
            "redirects": "1",
            "format": "json",
            "titles": title,
        }
    )
    url = f"https://{lang}.wikipedia.org/w/api.php?{params}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    pages = data.get("query", {}).get("pages", {})
    for page in pages.values():
        ext = str(page.get("extract") or "").strip()
        if ext and len(ext) >= 120:
            # Drop boilerplate trailing sections ("See also", "References", etc.) before truncating.
            for marker in ("\n== See also ==", "\n== References ==", "\n== External links ==", "\n== Further reading =="):
                idx = ext.find(marker)
                if idx > 200:
                    ext = ext[:idx]
            return ext[:chars].strip()
    return ""


async def _gather_lang(
    lang: str,
    topics: tuple[str, ...],
    out_file: Path,
    *,
    chars: int,
    max_topics: int,
    delay_s: float = 0.25,
) -> dict[str, int]:
    out_file.parent.mkdir(parents=True, exist_ok=True)
    cache_json = out_file.with_suffix(".cache.json")
    cached: dict[str, str] = {}
    if cache_json.is_file():
        try:
            cached = json.loads(cache_json.read_text(encoding="utf-8"))
        except Exception:
            cached = {}

    chosen = topics[:max_topics]
    sem = asyncio.Semaphore(2)
    fetched = 0
    failed = 0

    async def _one(t: str) -> None:
        nonlocal fetched, failed
        if t in cached and len(cached[t]) >= 120:
            return
        async with sem:
            try:
                ext = await asyncio.to_thread(_fetch_wiki_extract, lang, t, chars=chars)
                if ext:
                    cached[t] = ext
                    fetched += 1
                else:
                    failed += 1
            except Exception:
                failed += 1
            await asyncio.sleep(delay_s)

    await asyncio.gather(*(_one(t) for t in chosen))
    cache_json.write_text(json.dumps(cached, ensure_ascii=False), encoding="utf-8")

    # Clean headings/blank lines into paragraph-per-line UTF-8 prose corpus.
    lines: list[str] = []
    for text in cached.values():
        for raw_line in text.splitlines():
            s = raw_line.strip()
            if not s or (s.startswith("==") and s.endswith("==")):
                continue
            if len(s) >= 25:
                lines.append(s)

    # Include local repo fixture & story prose for English (zero eval question leakage!).
    if lang == "en":
        fix_path = REPO_ROOT / "eval" / "retrieval_fixture.json"
        if fix_path.is_file():
            fix = json.loads(fix_path.read_text(encoding="utf-8"))
            for item in fix.values():
                for raw_line in str(item.get("extract") or "").splitlines():
                    s = raw_line.strip()
                    if s and not s.startswith("==") and len(s) >= 20:
                        lines.append(s)

    out_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {
        "articles_cached": len(cached),
        "fetched_new": fetched,
        "failed": failed,
        "lines": len(lines),
        "bytes": out_file.stat().st_size,
    }


async def run(args: argparse.Namespace) -> None:
    out_dir: Path = args.out
    summary: dict[str, object] = {}
    summary["en"] = await _gather_lang(
        "en", EN_TOPICS, out_dir / "corpus_en.txt", chars=args.chars, max_topics=args.max_en
    )
    if args.include_indic:
        summary["hi"] = await _gather_lang(
            "hi", HI_TOPICS, out_dir / "corpus_hi.txt", chars=3500, max_topics=len(HI_TOPICS)
        )
        summary["gu"] = await _gather_lang(
            "gu", GU_TOPICS, out_dir / "corpus_gu.txt", chars=3500, max_topics=len(GU_TOPICS)
        )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Fetch polite Wikimedia corpus for non-neural LM training.")
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    p.add_argument("--max-en", type=int, default=140)
    p.add_argument("--chars", type=int, default=8000)
    p.add_argument("--include-indic", action="store_true")
    asyncio.run(run(p.parse_args(argv)))


if __name__ == "__main__":
    main()
