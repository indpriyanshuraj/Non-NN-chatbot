# Non-NN Assistant

An online-first, classical-NLP assistant designed to run on Android (Termux) with a thin browser frontend — zero hosted or local neural networks/LLMs.

- Specification: [build-plan.md](build-plan.md)
- Progress tracker: [ROADMAP.md](ROADMAP.md)

## Quick Start

Requires Python 3.11+ with `sqlite3` (FTS5 enabled), `aiohttp`, `numpy`, `sympy`, `langid` (pretrained byte n-gram language classifier, non-neural), `pyspellchecker` (160k-word frequency dictionary, MIT), and `cmudict` (126k-entry ARPAbet pronouncing dictionary, GPL-3.0-or-later).

```bash
python3 -m assistant --host 127.0.0.1 --port 8080
```

Then open `http://127.0.0.1:8080` in your browser.

### Environment Variables

| Variable | Default | Purpose |
|---|---|---|
| `ASSISTANT_HOST` | `127.0.0.1` | Bind host |
| `ASSISTANT_PORT` | `8080` | Bind port (must be `>= 8080`) |
| `ASSISTANT_DATA_DIR` | `./data/runtime` | SQLite cache & session database directory |
| `ASSISTANT_USER_AGENT` | `NonNNAssistant/0.1 (local-dev; contact@example.invalid) aiohttp` | Compliant User-Agent for Wikimedia & Nominatim (set your own contact info before hitting live APIs) |
| `ASSISTANT_CACHE_MAX_BYTES` | `104857600` | Hard SQLite cache cap (100 MB) |
| `ASSISTANT_OFFLINE` | `0` | Set to `1` to disable online adapters (Wikipedia, Wikidata, Open-Meteo) |

> **Third-party notes:** Set a compliant `ASSISTANT_USER_AGENT` with contact details before making sustained Wikimedia requests. Open-Meteo's free tier is for non-commercial use — verify its terms before commercial shipping. Non-neural local pretrained resources bundled with zero runtime downloads: `langid` 1.1.6 (BSD License, `https://github.com/saffsd/langid.py`), `pyspellchecker` 0.9.1 (MIT License, 160k-word frequency lexicon), and `cmudict` 1.1.3 (GPL-3.0-or-later, 126k-entry CMU Pronouncing Dictionary).

## HTTP Protocol

| Endpoint | Method | Purpose |
|---|---|---|
| `/` | GET | Thin browser frontend (`web/`) |
| `/health` | GET | Backend liveness, RSS, cache stats, loaded tiers |
| `/answer` | POST JSON | Full response `{answer, trace, citations, confidence, ...}` |
| `/stream` | POST SSE | Streaming trace events & answer tokens (consumed via `fetch()`) |
| `/tasks` | POST JSON | Create an async task and return `task_id` |
| `/events/{task_id}` | GET SSE | Streaming events for `EventSource` clients |
| `/api/session/{session_id}` | GET / DELETE | Inspect or clear session state & turns |
| `/api/cache/stats` | GET | Cache size, entry count, and FTS status |

## Project Layout

```text
assistant/
  config.py          # Ports, budgets, source policies (TTL, stale_ttl, rate limits)
  types.py           # Typed dataclasses for pipeline & HTTP protocol
  cli.py             # Entrypoint (`python3 -m assistant`)
  server.py          # Single-process aiohttp daemon & SSE endpoints
  storage/
    cache.py         # SQLite cache + lazy FTS5 + canonical key + LRU + single-flight
    session.py       # Session & explicit-only profile store
  sources/
    base.py          # Token bucket, concurrency semaphore, backoff, Retry-After
  pipeline/          # 9-stage pipeline skeleton emitting real trace events
web/                 # Vanilla HTML/CSS/ES-module thin browser frontend
eval/                # Evaluation harness scaffold (Phase 0)
tests/               # unittest suite for storage, rate limits, pipeline, server
```

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```


## PWA and frontend modules

`web/manifest.webmanifest`, `web/sw.js` and `web/icons/` make the UI installable
and offline-capable: the service worker caches the app shell (index, modules,
styles, icons) and never caches `/api/*`, `/health`, `/stream` or `/events/*`.

The frontend is split into small ES modules:

| Module | Responsibility |
|---|---|
| `static/app.js` | UI wiring and state |
| `static/markdown.js` | Safe markdown rendering |
| `static/sse.js` | Incremental SSE parser for the streaming transports |
| `static/storage.js` | `localStorage` preferences and `sessionStorage` drafts |

The composer draft is kept in `sessionStorage` per chat, so it survives a reload
but not closing the tab. After each reply the UI makes one session request
instead of three, and static files are served with an ETag (304) and gzip.

## Operations

| Flag | Purpose |
|---|---|
| `--log-file PATH` | Rotating log file (2 MB × 3) alongside the console log |
| `--log-level LEVEL` | Log level, default `INFO` |
| `--cache-stats` / `--cache-purge` / `--cache-evict` | Inspect, purge or evict cache entries and exit |
| `--cache-renew` | Renew the freshness window of popular expiring entries |
| `--sessions-prune N` | Keep only the N most recent sessions |
| `--backup DIR` | Copy both SQLite databases with the SQLite backup API |

`/health` now also reports `metrics`: request count, error count, cache hits and
misses, and the hit rate. Every response carries an `X-Request-Id` header, and an
unhandled exception returns `{"error": "internal_error", "request_id": ...}` with
status 500 instead of an empty page.

`scripts/install_termux.sh` installs the packages, takes a wake lock and starts
the daemon on port 8080. CI (`.github/workflows/ci.yml`) runs the unit tests,
mypy and a smoke start of the daemon on every push.


## GitHub Pages UI

`.github/workflows/pages.yml` publishes `web/` to GitHub Pages on every push to
`main`, with the assets under `static/` so the page works on a project subpath.
Enable it once in the repository settings: **Settings → Pages → Build and
deployment → Source: GitHub Actions**.

Pages is static, so there is no backend on that origin. The UI shows the offline
banner and explains how to point it at your daemon: open **Settings → Backend
URL** and enter the address (for example `http://127.0.0.1:8080`).


## MCP tools

`POST /mcp` speaks the Model Context Protocol over JSON-RPC 2.0 (Streamable HTTP,
no SSE): `initialize`, `notifications/initialized`, `ping`, `tools/list` and
`tools/call`. Any MCP client can point at `http://127.0.0.1:8080/mcp`.

| Tool | Arguments |
|---|---|
| `maths` | `expression` |
| `text_tool` | `text` (count, palindrome, anagram, transform, hash, emoji) |
| `define` | `word` (Wiktionary) |
| `search` | `query`, `limit` (Wikipedia extracts, DuckDuckGo fallback) |
| `news` | `topic`, `limit` (RSS/Atom headlines) |
| `joke` | — |
| `weather` | `place`, `day_offset` |
| `time` | — |
| `lookup` | `category`, `query`, `limit` (keyless APIs: paper, mod, fact, quote, book, dictionary, package, anime, country, chemical) |


## Typing and native speedups

- `mypy assistant --ignore-missing-imports --disallow-untyped-defs` is clean; CI
  runs it on every push.
- `python3 scripts/build_extensions.py --check` reports the mypyc targets
  (`texttools`, `spelling`, `length_control`); `--build` compiles them in place
  when mypyc, setuptools and a C compiler are present (falls back to clang).
- `assistant/uvloop_setup.py` swaps in uvloop when installed; set
  `ASSISTANT_UVLOOP=0` to keep the default asyncio loop.


## Keyless APIs

`assistant/sources/keyless.py` is a declarative catalogue of free, keyless JSON
APIs with a per-category fallback chain. One `ApiEntry(...)` line adds an API;
the MCP `lookup` tool, its JSON Schema enum and the factoid fallback all read
the catalogue, so nothing is wired by hand.

| Category | Fallback order |
|---|---|
| paper | Semantic Scholar → OpenAlex → Crossref |
| mod | Modrinth |
| fact | uselessfacts → catfact |
| quote | zenquotes |
| book | Gutendex |
| dictionary | dictionaryapi.dev |
| package | npm → PyPI |
| anime | Jikan |
| country | REST Countries |
| chemical | PubChem |

An entry may carry `sunset=date(...)`; past that date it is skipped. The client
remembers which provider answered last per category and tries it first.


## Terminal CLI

```
python3 -m assistant --ask "what is 15% of 80"     # one question, then exit
python3 -m assistant --chat                         # REPL (commands: /help /new /route /thinking /json /exit)
python3 -m assistant --ask "..." --json            # full response
python3 -m assistant --ask "..." --thinking        # print thinking statements first
```
Colours are used when stdout is a terminal; `--session ID` picks the session.

## Profiles and password auth (server side)

Profiles live in SQLite on the daemon (`data/runtime/profiles.db`) with an
optional password (PBKDF2-HMAC-SHA256, 200k rounds, 16-byte salt). Unlocking
returns a token sent back as `X-Profile-Token`.

| Method | Path | Body |
|---|---|---|
| GET | `/api/profiles` | — |
| POST | `/api/profiles` | `{name}` |
| POST | `/api/profiles/{id}/activate` | token or `{token}` |
| POST | `/api/profiles/{id}/rename` | `{name}` |
| DELETE | `/api/profiles/{id}` | — |
| POST | `/api/profiles/{id}/password` | `{password}` |
| DELETE | `/api/profiles/{id}/password` | `{password}` or token |
| POST | `/api/profiles/{id}/lock` | — |
| POST | `/api/profiles/{id}/unlock` | `{password}` → `{token}` |
