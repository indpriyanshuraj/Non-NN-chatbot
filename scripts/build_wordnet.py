"""Build compact offline WordNet 3.0 synonym + gloss graph (`data/lexicon/wordnet_graph.json.gz`).

Downloads `zaibacu/thesaurus` `en_thesaurus.jsonl` (WordNet synsets with `pos`,
`word`, `synonyms`, `desc`) into gitignored `data/runtime/en_thesaurus_raw.jsonl`,
filters to clean ASCII single-word entries prioritized by common vocabulary
(`pyspellchecker` frequency) plus entries with synonyms, and writes a compact
gzip JSON dictionary under `data/lexicon/wordnet_graph.json.gz`.
"""

from __future__ import annotations

import gzip
import json
import re
import urllib.request
from pathlib import Path
from typing import Any

RAW_URL = "https://raw.githubusercontent.com/zaibacu/thesaurus/master/en_thesaurus.jsonl"
REPO_ROOT = Path(__file__).resolve().parent.parent
RAW_CACHE = REPO_ROOT / "data" / "runtime" / "en_thesaurus_raw.jsonl"
OUT_PATH = REPO_ROOT / "data" / "lexicon" / "wordnet_graph.json.gz"

_WORD_RE = re.compile(r"^[a-z]{2,24}$")
_POS_MAP = {"n": "noun", "noun": "noun", "v": "verb", "verb": "verb", "a": "adjective", "adj": "adjective", "s": "adjective", "r": "adverb", "adv": "adverb"}


def _download_if_missing() -> Path:
    if RAW_CACHE.is_file() and RAW_CACHE.stat().st_size > 1_000_000:
        return RAW_CACHE
    RAW_CACHE.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(RAW_URL, headers={"User-Agent": "NonNNAssistant/0.1 (lexicon-builder)"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        RAW_CACHE.write_bytes(resp.read())
    return RAW_CACHE


def build(max_words: int = 24_000) -> dict[str, Any]:
    raw_path = _download_if_missing()
    try:
        from spellchecker import SpellChecker

        freq = SpellChecker().word_frequency.dictionary
    except Exception:
        freq = {}

    # Aggregate up to 2 concise senses per clean single-word headword.
    senses_by_word: dict[str, list[list[Any]]] = {}
    with raw_path.open("r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            raw_w = str(obj.get("word") or "").strip().casefold()
            if not _WORD_RE.match(raw_w):
                continue
            pos = _POS_MAP.get(str(obj.get("pos") or "").strip().casefold(), "noun")
            desc_list = obj.get("desc") or []
            gloss = str(desc_list[0]).strip() if desc_list else ""
            if not gloss:
                continue
            syns: list[str] = []
            for s in obj.get("synonyms") or []:
                sc = str(s).strip().casefold().replace("_", " ")
                if sc and sc != raw_w and _WORD_RE.match(sc) and sc not in syns:
                    syns.append(sc)
                if len(syns) >= 5:
                    break
            bucket = senses_by_word.setdefault(raw_w, [])
            if len(bucket) >= 2:
                continue
            # Prefer senses that bring synonyms and distinct POS.
            if any(b[0] == pos and b[1][:40] == gloss[:40] for b in bucket):
                continue
            bucket.append([pos, gloss[:180], syns])

    # Rank headwords: frequency first, then presence of synonyms (so rich IR links survive!).
    def _rank_key(w: str) -> tuple[int, int, int, str]:
        f_cnt = int(freq.get(w, 0))
        has_syn = 1 if any(s[2] for s in senses_by_word[w]) else 0
        syn_n = sum(len(s[2]) for s in senses_by_word[w])
        return (-f_cnt, -has_syn, -syn_n, w)

    selected = sorted(senses_by_word.keys(), key=_rank_key)[:max_words]
    compact = {w: senses_by_word[w] for w in selected}
    # Count unique synonym edges.
    syn_edges = sum(len(s[2]) for senses in compact.values() for s in senses)

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(compact, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    with gzip.open(OUT_PATH, "wb", compresslevel=9) as gf:
        gf.write(payload)

    return {
        "words": len(compact),
        "senses": sum(len(v) for v in compact.values()),
        "synonym_edges": syn_edges,
        "bytes_gz": OUT_PATH.stat().st_size,
    }


if __name__ == "__main__":
    print(json.dumps(build(), indent=2))
