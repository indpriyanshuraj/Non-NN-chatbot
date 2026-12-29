# Non-NN Assistant (`v1.0.0`)

An online-first, **strictly non-neural** classical-NLP assistant built for Android (Termux) with a thin browser frontend, terminal CLI, and MCP JSON-RPC endpoint — zero LLMs, zero Transformers, zero `eval()`/`exec()`.

- Specification: [build-plan.md](build-plan.md)
- Progress tracker & honest benchmarks: [ROADMAP.md](ROADMAP.md)

## Quick Start

Requires Python 3.11+ with `sqlite3` (FTS5 enabled), `aiohttp`, `numpy`, `scipy`, `sympy`, `langid` (BSD), `pyspellchecker` (MIT, 160k words), and `cmudict` (GPL-3.0-or-later, 126k entries).

```bash
# Check environment, SQLite FTS5, packages, offline artifacts, and RAM
python3 -m assistant --doctor

# Start server (Termux / Linux)
bash scripts/run_server.sh --host 127.0.0.1 --port 8080

# Start with auto-restart on file edits or crash
bash scripts/run_server.sh --reload --host 127.0.0.1 --port 8080
```

Open `http://127.0.0.1:8080` in your browser.

### Terminal CLI

```bash
python3 -m assistant --ask "what is 15% of 80"
python3 -m assistant --ask "tell me 7 joke and latest new and weather in my city delhi"
python3 -m assistant --chat                         # /help /new /model /route /thinking /json /exit
python3 -m assistant --ask "..." --json --thinking  # full response + trace
```

## Key Capabilities (`v1.0.0`)

- **9-stage traced pipeline** (`normalise → identify_language_and_script → understand → route → plan → execute → verify → realise → format`) with bounded re-entrant back-routing, explicit-only SQLite memory, and PSL/Łukasiewicz verification.
- **Generalizing Understanding (Tier 2 + Broken English):**
  - Word `(1,2)` + `char_wb` `(3,5)` TF-IDF calibrated `MaxEntIntentClassifier` (`T=0.7`)
  - Exact log-space Forward-Backward BIO Linear-Chain CRFs (draft headers + general `CITY`/`DATE`/`COUNT`/`STYLE`/`NEG`/`ENTITY` slots; `0.9833` unseen token acc, `0.231 ms/sent`)
  - POS-based SVO triple parser canonicalizing paraphrases (`"Iron's melting point?"`, `"What is the melting point of iron?"`, `"At what temperature does iron melt?"`)
  - English shorthand, typo, duplicate-word & broken-English grammar repair (`grammar_repair.py` + expanded `spelling.py`, keeping `norm.raw` intact and protecting Indic romanized text, math units, and code)
- **Classical IR v2 & Multi-Hop Retrieval (Tiers 1 & 3):**
  - **BM25F** field-weighted scoring + **char 3–5 gram TF-IDF** + **RM3 pseudo-relevance feedback**
  - **Personalized PageRank (PPR)** bipartite `Entity <-> Chunk` graph (`scipy.sparse`) for 2-hop bridging passages
  - **Linear Pairwise LTR** reranker over 10 signals including `WHO`/`WHEN`/`WHERE`/`HOW_MANY` answer-type fit
  - **MediaWiki artifact cleanup** (`== ==`, `__TOC__`, `[1]`, `()`, truncated `...`) + **4-bucket chronological sentence ordering** (`Definition → Origin/Early Life → Ascending Years → Context → Besides/However/Today`)
  - **Canonical Entity Lock** (prevents `"Mahatma Gandhi" → "Gandhi" → "Rahul Gandhi"` drift) and turn-matched suggestion chips
- **Offline Lexicon, Dictionary & Language Layer (all lazy-loaded, zero idle RAM):**
  - `data/lexicon/dictionary_mini.json.gz`: `16,000` Webster's 1913 entries (`680 KB`)
  - `data/lexicon/pos_lexicon.json.gz`: `4,000` nouns, `1,800` verbs (`s`/`ed`/`ing`), `1,800` adjectives, `567` adverbs, `53` pronouns, `316` names, `24` phrases (`47 KB`)
  - `data/lexicon/wordnet_graph.json.gz`: `24,000` WordNet 3.0 words, `34,798` modern senses, `20,932` synonym edges (`932 KB`)
  - `data/models/ppm_model.json.gz` (PPM-D) & `data/models/kneser_ney.json.gz` (`kn_int_v2` integer-packed Modified Kneser-Ney)
- **Creative Writing & Stateful Compositions:**
  - Mood-routed poetry (`spooky`, `romantic`, `melancholic`, `nature_calm`), CMUdict rhyme verification, POS/stopword filtering, quoted titles preserved (`### I remember, I remember`), Wikipedia hijack bypass, up to `32` stanzas (`~1,000` words)
  - Domain-routed essays (`philosophy`, `history`, `policy_tech`, `science_nature`) with dynamic section/beat expansion, `[referring to earlier answer: ...]` topic inheritance, `To`/`Cc`/`Bcc` draft revisions/diffs/restore, and Proposition-to-Text PCFG aggregation (`realiser_nlg.py`)
- **Files & Generalized Structured JSON QA:**
  - `@filename` smart mention detection, SQLite FTS5 chunk QA, CSV/TSV stats, and dataset-agnostic JSON collection rules (counts, `avg`/`sum`/`min`/`max`, boolean/equality/numeric `>`/`>=`/`<`/`<=`/`between` filters, superlatives `heaviest`/`densest`/`top N`, 2-entity comparison tables, `metadata.units` & `K↔°C↔°F` conversion)
- **Multi-Task Pairing & Customizable Keyless APIs:**
  - Split coordinated requests (`"tell me 7 joke and tell about some latest new and wheater in my city delhi"`), customizable `limit`/`count`/`category`/`city`/`facets`
  - Online keyless sources: Wikipedia, Wikidata, Wiktionary, **Free Dictionary API** (`api.dictionaryapi.dev`), Open-Meteo, Nominatim/Overpass/OSRM, Frankfurter, RSS news, JokeAPI v2 + icanhazdadjoke batch + chucknorris, DuckDuckGo, Semantic Scholar/OpenAlex/Crossref, Open Library/Gutendex, **Modrinth** (with `project_type`/`loader` facets), **Hacker News Algolia**, **GitHub Search**, **Spaceflight News v4**, **Advice Slip**, **Open Trivia DB**, **TVmaze**, npm, PyPI, Jikan, REST Countries, PubChem

## Environment Variables

| Variable | Default | Purpose |
|---|---|---|
| `ASSISTANT_HOST` | `127.0.0.1` | Bind host |
| `ASSISTANT_PORT` | `8080` | Bind port (must be `>= 1024`) |
| `ASSISTANT_DATA_DIR` | `./data/runtime` | SQLite cache, session & profile directory |
| `ASSISTANT_USER_AGENT` | `NonNNAssistant/1.0 (local-dev; contact@example.invalid) aiohttp` | Set your own contact info before sustained live API calls |
| `ASSISTANT_CACHE_MAX_BYTES` | `104857600` | Hard SQLite cache cap (100 MB) |
| `ASSISTANT_OFFLINE` | `0` | Set to `1` to disable online adapters |
| `ASSISTANT_UVLOOP` | `auto` | Set to `0` to force default `asyncio` loop |

## HTTP Protocol & Operations

| Endpoint | Method | Purpose |
|---|---|---|
| `/` | GET | Thin browser frontend (`web/`, PWA + offline LaTeX/Mermaid/syntax highlighting) |
| `/health` | GET | Liveness, `ready`, `version`, RSS, cache stats, artifact flags, MCP tool list |
| `/answer` | POST JSON | Full response `{answer, trace, citations, confidence, suggestions, ...}` |
| `/stream` | POST SSE | Streaming trace events & tokens (`fetch()`) |
| `/tasks` / `/events/{task_id}` | POST / GET SSE | Async task creation & `EventSource` stream |
| `/api/session/{session_id}` | GET / DELETE | Inspect or clear session |
| `/api/cache/stats` | GET | SQLite cache size & FTS5 status |
| `/api/profiles*` | GET/POST/DELETE | Optional password-protected server profiles (PBKDF2-HMAC-SHA256) |
| `/mcp` | POST JSON-RPC | Model Context Protocol (`2025-06-18`) |

Operations flags: `--doctor`, `--log-file PATH`, `--log-level LEVEL`, `--cache-stats`, `--cache-purge`, `--cache-evict`, `--cache-refresh-dry`, `--cache-renew`, `--sessions-prune N`, `--backup DIR`.

## Running Tests & Evaluations

```bash
python3 -m pytest tests/ -q
mypy assistant/ --ignore-missing-imports
python3 eval/run_eval.py --dataset eval/unseen_eval.jsonl --fixture eval/retrieval_fixture.json
python3 eval/run_perturbation_eval.py
```

## Honest Notes & Termux Limitations

- `cryptography` `Fernet` triggers `SIGILL` on this Android Termux CPU (`3` skipped tests in the encryption test group).
- `uvloop` triggers `SIGILL` on this CPU; `assistant/uvloop_setup.py` probes it safely in a subprocess and falls back to `asyncio`.
- `data/models/ppmi_svd.npz` is gitignored (rebuild locally via `scripts/fetch_corpus.py` + `scripts/build_language_layer.py`).
- Open-Meteo's free tier is non-commercial; review upstream API terms before commercial deployment.
- As a strictly non-neural classical pipeline, novel open-ended prose and heavy paraphrasing can still fall short of hosted LLMs — exact measured `clean` vs `perturbed` gaps are tracked in `eval/perturbed_*.json` and [ROADMAP.md](ROADMAP.md).
