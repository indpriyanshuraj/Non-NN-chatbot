# Non-NN Assistant — Roadmap

Derived from [build-plan.md](build-plan.md). Track progress by flipping `[ ]` to `[x]` when each item is completed and verified. Checkpoints are recorded as signed git commits (`git commit -s -S`).

> **Scope invariants:** No hosted/local neural networks or LLMs. Translation is deferred (language & script identification only). Keep RAM steady-state ~150 MB / peak < 300 MB, language layer ~40–60 MB, SQLite cache capped at 100 MB. Every component after Phase 0 must justify itself on the evaluation set.

---

## Base Infrastructure (Repo, Storage, Daemon, Website)

- [x] Repository structure, `.gitignore`, `pyproject.toml`, `README.md`, and `ROADMAP.md`
- [x] Git repository initialized with signed checkpoint commits (`-s -S`)
- [x] Core configuration (`assistant/config.py`): high port (`>= 8080`), `127.0.0.1` bind, compliant Wikimedia `User-Agent`, per-source TTL/`stale_ttl`/rate limits, 100 MB cache cap, budget targets
- [x] Typed schemas (`assistant/types.py`): `TraceEvent`, `LanguageInfo`, `SemanticFrame`, `TaskNode`, `TaskResult`, `Citation`, `AnswerRequest`, `AnswerResponse`, `SessionState`
- [x] SQLite cache store (`assistant/storage/cache.py`): `cache` table (`last_access`, `stale_ttl`), lazy `articles_fts` (FTS5 `porter unicode61`), canonical cache key (keeps negation, numbers, dates, units, locale), LRU eviction (expired first, 100 MB hard cap), single-flight coalescing
- [x] Session & profile SQLite store (`assistant/storage/session.py`): last 20 turns, `last_entities`, `last_intent`, `topic`, explicit-only `profile`
- [x] Async HTTP source base client (`assistant/sources/base.py`): per-host token bucket, concurrency cap (Wikimedia `<= 3`), retry/backoff (`1s, 2s, 4s` + `Retry-After`), per-source stale cache fallback, compliant `User-Agent`
- [x] 9-stage pipeline skeleton (`assistant/pipeline/`): `normalise → identify_language_and_script → understand → route → plan → execute → verify → realise → format` emitting real `{stage, decision, score, evidence}` trace events, with empty-input, >500-word, local clock/date, Unicode script detection, and basic social-turn handlers
- [x] Single-process daemon (`assistant/server.py`, `assistant/cli.py`): `GET /health`, `POST /answer`, `POST /stream` (`fetch` SSE), `POST /tasks` + `GET /events/{task_id}` (`EventSource` SSE), session inspect/clear endpoints, static serving for `web/`, tiered startup loading, RSS reporting
- [x] Thin browser frontend (`web/`): mobile-first responsive chat UI, live `/health` status banner, `fetch` POST streaming + optional GET `EventSource` transport + abort, safe DOM markdown rendering (XSS-safe), collapsible real-time thinking/trace panel, language/script pill, citations, confidence badge, session & connection settings dialog, light/dark mode
- [x] Evaluation runner scaffold (`eval/run_eval.py`, `eval/schema.md`) ready for Phase 0 dataset
- [x] Automated unit & integration tests (`tests/`): cache, rate limiter, pipeline skeleton, HTTP/SSE endpoints, validation & edge cases
- [x] End-to-end smoke test and baseline startup/RSS measurement on Termux (Android aarch64)

---

## Phase 0 — Evaluation First

- [x] Build evaluation set of 150–300 questions (`eval/questions.jsonl`: `question`, `expected_article`, `expected_answer`, `category`) covering `factoid`, `live_data`, `maths`, `pragmatic`, `memory`, `creative` (240 questions across 13 categories)
- [x] Add language, script, romanized, and mixed-language evaluation subset (English, Devanagari Hindi, romanized Hindi, Gujarati script, romanized Gujarati, code-switched)
- [x] Implement and compute metrics: retrieval hit@1, fact exact-match, abstain rate, latency p50/p95, language/script/romanized/mixed accuracy, incorrect-English classification rate
- [x] Generate 30-answer human fluency rating template (1–5 scale) (`eval/fluency_review.md`)
- [x] Record Phase 0 baseline scores (router + templates + API only) (`eval/baseline_phase0.json`)

---

## Milestone 1 — The Usable Bot

- [x] Wikipedia adapter: REST summary (`/api/rest_v1/page/summary/{title}`), Action API search (`list=search`), Action API extract (`prop=extracts`) with 2026 rate limits (200 req/min, `<= 3` concurrent, `Retry-After`)
- [x] Wikidata adapter (`wbgetentities` / `wbsearchentities` exact facts: dates, capitals, populations)
- [x] Open-Meteo adapter (`/v1/forecast`, 10–30 min TTL, non-commercial terms note)
- [x] Wire router to Wikipedia, Wikidata, and Open-Meteo with single-flight, TTL, and per-source stale serving
- [x] Template answer realisation with opener/closer rotation pool by turn count
- [x] Social turns: greetings (varied by turn count), "who are you" persona, thanks, goodbye, repair reset
- [x] Memory turns: "who am I", "what do you know about me", "you said earlier…", explicit-only profile writes
- [x] Verify `/answer` and `/health` end-to-end and compare against Phase 0 baseline

---

## Milestone 2 — Understanding

- [x] Enhanced normalisation: contraction expansion, sentence splitting, SymSpell / edit-distance spelling correction (original text preserved; never translate/transliterate)
- [x] Full Unicode Script detection (Devanagari, Gujarati, Bengali, Tamil, Telugu, Latin, Arabic, Cyrillic, etc.)
- [x] Character/byte n-gram language classifier using pretrained `langid` 1.1.6 (BSD, cached at import, restricted to `en`/`hi`/`gu`) with in-memory `CharNgramNaiveBayes` fallback and abstention on short/ambiguous inputs
- [x] Romanized language detection using function-word/frequency cues as deciding evidence for romanized Hindi/Gujarati (never overridden by `langid`) plus `langid`/n-gram confirmation for English
- [x] Basic mixed-language (code-switching) token/segment span classification and unsupported-language honest handling
- [x] Language-specific tokenisation and stemming (do not run English Porter stemmer on non-English text)
- [x] Intent classifier (MaxEnt / multinomial logistic regression via numpy over TF-IDF + hand features)
- [x] Slot extraction (regex for place, date, quantity, unit, comparison pair) and semantic frame filling (`{intent, target, constraint, outcome}`)
- [x] Coreference resolution (pronouns against `last_entities`, Centering theory focus tracking)
- [x] TextRank extractive summarisation for "what did we talk about" (last 20 turns) and >500-word input confirmation
- [x] Full 12-class routing table wired (live handlers active for `factoid`, `live_data`, `comparison`, `memory`, `pragmatic`, `ambiguous`, `social`, `unknown`; `definition`, `place`, `computation`, `procedural`, `creative` route cleanly and abstain honestly until M3–M5)
- [x] Edge cases: multi-question splitting, comparison dual retrieval, ambiguous reference clarification, contradictory constraint prompts, user correction repair

---

## Milestone 3 — Retrieval and Verification

- [x] SQLite FTS5 BM25 retrieval indexing and sentence ranking with passage provenance (plus offline FTS5 fallback)
- [x] Remaining keyless adapters: Wiktionary, Nominatim, Overpass, OSRM, Frankfurter, RSS feeds, Crossref / Open Library
- [x] Local WordNet subset (synonyms, antonyms, hypernyms) and Lesk WSD with IDF-weighted overlap (uncertainty path; PPMI+SVD arrives in M5)
- [x] Atomic claim splitter (clause boundaries) extracting entities, dates, quantities, units, and `(subject, predicate, object)`
- [x] Claim-level provenance binding and verification checks (claim support, relation direction, number consistency, constraint satisfaction, negation/antonym contradiction, confidence threshold)
- [x] Two hard rejection gates before candidate scoring (claim support & constraint satisfaction)
- [x] Multi-scorer candidate ranker (3–5 candidates): `S(c) = w1*R + w2*N + w3*P + w4*V + w5*G`, normalised 0–1 (baseline `N/P/V` signals upgraded to KN/PPM/SVD in M5)
- [x] Prompt-injection isolation checks (fetched text treated as data only) and conflicting-source handling

---

## Milestone 4 — Tools, Planning, and Streaming

- [x] SymPy maths module (arithmetic, algebra, equations, percentages, ratios, mandatory recomputation, division-by-zero handling)
- [x] Unit conversion table + SymPy (`km/miles`, `°C/°F`, `kg/lb`, ambiguous unit handling) and word-problem grammar
- [x] Local `datetime` date arithmetic and Frankfurter currency conversion (12h cache)
- [x] Task DAG planner (`retrieve`, `api`, `compute`, `rule`, `ask_user`, `realise`) with budgets (`max_tasks`, `max_retries`, `deadline_ms`)
- [x] Topological concurrent `asyncio` executor (`confidence < 0.4` failure trigger) with fallback chains (factoid, definition, live_data, place, computation, retrieval miss) and clean deadline timeout handling
- [x] Bounded symbolic inference layer: typed IR tuples, entity/relationship graph, production rules, forward chaining (depth 3–5), backward chaining (yes/no), constraint propagation, contradiction detection
- [x] Full incremental streaming of DAG progress (`event: dag`), verification gates (`event: gate`), trace events, and answer tokens over `POST /stream` and `GET /events/{task_id}`

---

## Future Plan — Multiline Composer, File Upload & `@filename` Tasks

- [x] Web multiline composer: `field-sizing` up to `12lh`, preserved newlines in user bubbles, inline newline button (`↵`), and configurable Enter-key behavior (`send` vs `newline`) in Settings
- [x] Client-side multi-file text attachment UI (up to 5 files, 100 KB total): button + drag-and-drop, removable `@filename` chips, keyboard/click `@` mention autocomplete listbox
- [x] Baseline `@filename` summarization handler using TextRank + prompt-injection sanitization (treats uploaded file text strictly as data)
- [x] Persistent server-side upload store across multiple turns in a session (`session_files` in `sessions.sqlite3`, up to 10 files / 200 KB each / 500 KB total, `GET/POST/DELETE /api/session/{id}/files`, synced with web UI tray)
- [x] Chunked SQLite FTS5 BM25 indexing over attached files with line/chunk provenance citations (lazy `session_chunks_fts`, overlapping 12-line chunks, `lines X–Y, chunk N` citations)
- [x] Cross-file Q&A, diffing, and multi-document comparison (`@a.md vs @b.md`, unified `diff @a @b`, `list files`, prompt-injection sanitization, zero spurious Wikipedia calls)
- [x] Optional local extractors for PDF / DOCX / OCR evaluated against RAM/disk budgets (`assistant/storage/extractors.py`: built-in stdlib `zipfile`+`xml.etree` `.docx` extractor with 2 MB zip-bomb guard; optional `pdftotext`/`pypdf` and `tesseract` probed dynamically and skipped honestly when absent to stay within ~105 MB RSS / 0 B extra deps)

---

## Milestone 5 — The Language Layer (Eval-Gated)

- [x] Offline dataset build scripts (`scripts/build_language_layer.py`) keeping total language layer within ~40–60 MB
- [x] PPM-D character fluency model (`assistant/lm/ppm.py`, order 5–8, escape + exclusion, gzip persistence) — ready for corpus training, eval-gated before default enable
- [x] Modified Kneser-Ney word-level fluency model (`assistant/lm/kneser_ney.py`, orders 3–5, estimated discounts) — ready for corpus training, eval-gated before default enable
- [x] PPMI+SVD word vectors (`assistant/lm/vectors.py`, `int8` quantized + per-row scales) wired optionally into ranker `V(c)`
- [x] Optional experiment: CTW / prediction suffix tree (`assistant/lm/ctw.py`) benchmarked alongside PPM-D and Kneser-Ney in `build_language_layer.py`
- [x] Pragmatic layer (`assistant/nonfact/pragmatics.py`): compact NRC/WordNet-Affect-style emotion/effort lexicon, sarcasm cue hedging, disproportion rules (`pragmatic` route accuracy reached `0.9333`)
- [x] CMUdict loader + built-in subset (`assistant/nonfact/creative.py`: rhymes, syllables, stress) + Tracery-style poem generator (ABAB/AABB + haiku) + 5-stage story plot grammar + order-2 Markov helper
- [x] Rich thinking-trace UI inspection (claim provenance, candidate `R/N/P/V/G` breakdown, rule firings, `dag`/`gate` streaming events, language spans)
- [x] Measure RAM & disk on 4 GB RAM Android device (`scripts/profile_runtime.py`: `103.0 MB` idle / `103.86 MB` active RSS, `p50=1.91 ms`, `p95=3.43 ms` — well under 150/300 MB; Cython not needed)

---

## Milestone 6 — Adaptation

- [x] Query log (`query_log`, bounded to last 2,000 rows) & case-based answer reuse (`case_base`, bounded to 500 entries, `confidence >= 0.85`, bypassed on custom length/detail or attachments) from past `(query, good answer)` pairs
- [x] Non-blocking background maintenance loop (`_maintenance_loop`, every 15 min) running `purge_expired()`, `evict_if_needed()`, and `popular_expiring_entries()` inspection *(unsolicited background upstream re-fetching is intentionally not triggered automatically to preserve offline/mobile data & rate limits)*
- [x] Periodic cache hard-limit eviction verification and maintenance CLI subcommands (`--cache-stats`, `--cache-purge`, `--cache-evict`, `--cache-refresh-dry`)
- [x] Evaluate optional expansions (LSA topic space, pruned Kneser-Ney) against eval set (`route_accuracy=0.9619`, `fact_exact_match=0.4435`, `p50=1.095 ms`, `p95=2.121 ms`, `active_rss_mb=105.26 MB`, `models_disk_bytes=0`) — deferred as not justified yet because remaining offline misses are live-API lookups

### Chat-History, Length Control & Web UI Optimizations

- [x] Real chat-history fixes: `local_datetime` combined date+time handler, `summarize_last` ("Summarize what you summarized"), inline `summarize_inline` + auto-detected pasted multiline prose (no `;` fragment splitting), `main` disambiguation preventing false `hi` detection on git/English text, live `procedural` Wikipedia delegation, HTML/CSS/script stripping before attachment summarization, `request_deadline_ms` raised to `10000`
- [x] Richer Wikipedia retrieval (`exchars=4000/6000` + `rank_multi_sentences` skipping article stubs) and customizable/auto length control (`assistant/nlp/length_control.py`: `approx`, `compulsory` incl. typo tolerance, per-section caps, `options` override, and source-scaled auto caps)
- [x] Sticky composer web layout fix (`web/styles.css`: fixed `100dvh` `.app-shell`, `flex: 1 1 0%; min-height: 0` `.chat-viewport`, capped scrollable textarea) so long chats never push the textbox or Send button off-screen
- [x] Fluency, accuracy & natural-length upgrades from latest chat (`s-6097d6ac` / `s-a70e9f7f`): bare single-word topic lookups (`History`, `Java`, `Junagadh`), `"tell me more"` follow-up expansion (`exchars=8000`, `8` sentences), comma-comparison `"What is A, what is B, tell difference"` dual retrieval with title-match hit sorting, richer 5-sentence / 520-word auto defaults, natural `smalltalk` acks / greeting explanations, `"summarize both"` across last 2 turns, SymSpell vocab guards (`difference`/`summary`/`helium`), clean-before-sanitize HTML/JS comment filtering with scaled `top_k` for 1000-word summaries, structured `.json` record Q&A with rarest-term entity filtering (no off-topic noise), and `route_class="files"` tagging
- [x] 20-step improvement loop ([eval/improvement_loop_20.md](eval/improvement_loop_20.md)): pretrained non-neural upgrades (`pyspellchecker` 0.9.1 MIT 160,572 words, `cmudict` 1.1.3 GPL-3.0-or-later 126,052 entries, activated `data/models/` PPM-D + Modified Kneser-Ney + PPMI+SVD `0.39 MB`), English word-number length parser & ranges/paragraphs/typos, topic-grounded Composition Studio (formal/informal letters, emails, descriptive/narrative/argumentative essays, diary writing, SMS, speech, notice, article, report, invitation with customizable parts/tone), character-aware expandable stories, expanded SymPy maths (word-numbers, natural division, long-division explanation, quadratics, systems, calculus, trig, primes, interest, stats), and expanded sarcasm/hyperbole/disagreement pragmatics
- [x] Safe AST maths, word-problem mastery, multi-turn variables, custom methods & richer memory: strict AST allowlist evaluator (`assistant/tools/safe_expr.py`, zero `eval()`/`exec()`): unary, binary, Python & C-style ternary, chained comparisons, short-circuit boolean logic, postfix factorial, implicit multiply, and safety bounds; structured maths & word-problem solver (`assistant/tools/maths_word.py`, renamed from `icse_math.py`: place/face value, expanded/standard form, words, Roman numerals, column carry/borrow, distributive, long division, fractions, money, unitary, time/calendar/duration, compound measurements, 2D/3D shapes, patterns, tables, mental keywords, natural word problems, and customizable `show_steps`/`method` options scoring `79/79` = `100%` on `eval/maths_benchmark.jsonl`); persistent session `vars` with online `ALTER TABLE` migration + follow-up `ans` arithmetic (`if a = 190` → `a + 10` → `let b = a * 2` → `b > a ? b - a : a - b` → `now add 5`); explicit profile attribute & fact memory (`my favorite color is blue`, `remember that ...`)
- [x] Creative storytelling (`grok` review), natural Markdown prose, server-first UI & model selector: 6 rotating story archetypes + 50+ unique scene fragments + genre-specific composition banks (`assistant/nonfact/story_library.py`) ranked by loaded `PPM-D` + `Modified Kneser-Ney` fluency and anti-repetition memory (zero robotic beat labels, zero repeated sentences, `unique_bigram_ratio >= 0.87`), secondary Wikipedia search-again enrichment with clean fallback (`\(\)` cleanup), `creative` prioritized above weather words (`"poem about monsoon rain"`), CMUdict rhyme filter using `pyspellchecker` frequency, explicit `N stanzas` parsing, tasteful `**bold**`/`*italic*`/`__underline__` highlighting + XSS-safe DOM rendering in `web/markdown.js` & `ui/src/lib/markdown.ts`, ANSI Markdown + `--model` / `/model` in `assistant/cli.py`, selectable classical server profiles (`assistant/models.py`, `GET /api/models`, `options.model`), server-first `ui/` routing with minimal client offline fallback + model selector dropdowns in both `ui/` and `web/`, safe `uvloop` subprocess probe (`assistant/uvloop_setup.py`), SQLite `temp_store=MEMORY` / `cache_size` / `mmap_size` tuning, `event_loop` telemetry in `/health`, honest capability/safety abstentions (`prompt_injection`, `private_device_access`, `unpredictable_future`, `unavailable_forecast`), and ironic duration pragmatics (`route_accuracy=0.9810`, `pragmatic=1.0`, `creative=1.0`, `abstain_accuracy=0.4762`)

---

## Continuity & Internal Architecture Plan (Planned)

Detailed design, gap analysis, and acceptance targets live in [CONTINUITY_PLAN.md](CONTINUITY_PLAN.md) (expands [sarvam](sarvam)).

- [x] **P0:** Typed `TurnIR` / `DiscourseState` ([assistant/types.py](assistant/types.py)), unified SQLite `memory_items` + `discourse` migration ([assistant/storage/session.py](assistant/storage/session.py)), source detection & deferred `"wait"` mode ([assistant/pipeline/source_detect.py](assistant/pipeline/source_detect.py), [assistant/pipeline/continuity.py](assistant/pipeline/continuity.py)), 4 unwired `suggestions.py` chip handlers, persisted creative anti-repetition keys, and `eval/continuity_dialogue.jsonl` (42 dialogues)
- [x] **P1:** Emoji & special-symbol semantic layer ([assistant/nlp/symbols.py](assistant/nlp/symbols.py), reusing `EMOJI_RE` in [assistant/tools/texttools.py](assistant/tools/texttools.py)) wired into `normalise → understand → pragmatics → maths → feedback`
- [x] **P2:** Bounded re-entrant back-routing loop in [assistant/pipeline/engine.py](assistant/pipeline/engine.py) (`max_hops=3`, `visited_routes`, `deadline_ms`, `back_route` trace events; pending-task merge, compound sub-task split forwarding `attachments` & live `on_trace`, verification-triggered fallback replan & ellipsis retry)
- [x] **P3:** Section-aware aspect RAG (`pros`/`cons`/`mechanism`/`examples`/`history`/`cost_scale`/`expand`): Wikipedia `== Heading ==` split + on-demand `action=parse&prop=sections` & `section=N` ([assistant/sources/wikipedia.py](assistant/sources/wikipedia.py)), `article_sections` FTS5 inside 100 MB LRU cap ([assistant/storage/cache.py](assistant/storage/cache.py)), unified `RAGChunk` + MMR + unread-sentence cursor ([assistant/pipeline/rag.py](assistant/pipeline/rag.py))
- [x] **Deep Reasoning Layer:** Replaced canned `"I am not sure how to handle that yet"` wall in [assistant/pipeline/realise.py](assistant/pipeline/realise.py) with [assistant/pipeline/reasoning.py](assistant/pipeline/reasoning.py) (causal, counterfactual, decision matrix, relation, quantitative, problem-solving, general synthesis; gathers local `session_chunks_fts` + `article_sections` + `articles_fts` + `memory_items` + `wordnet_lite` + live Wikipedia; symbolic causal/dependency/taxonomy forward chaining via `SymbolicEngine`; honest safety abstentions untouched)
- [x] **P4:** Heading-driven MMR question planner ([assistant/pipeline/suggestions.py](assistant/pipeline/suggestions.py)), local `feedback_log` ([assistant/storage/cache.py](assistant/storage/cache.py)) + eval-gated bounded ranker tuner ([assistant/pipeline/ranker.py](assistant/pipeline/ranker.py)), offline retrieval fixture benchmark (`--fixture` [eval/retrieval_fixture.json](eval/retrieval_fixture.json), `retrieval_hit_at_1=0.1846` on 12/12 seeded articles), lazy `sympy` import in [assistant/pipeline/execute.py](assistant/pipeline/execute.py) & [assistant/mcp.py](assistant/mcp.py) (`idle_rss_mb`: `108.03 MB → 73.39 MB`, **-34.64 MB**)
- [x] **Rich Markdown Formatting & Smart `@file` Parsing:** Upgraded [assistant/pipeline/format.py](assistant/pipeline/format.py), [assistant/pipeline/realise.py](assistant/pipeline/realise.py), and [assistant/pipeline/rag.py](assistant/pipeline/rag.py) (`###` headings, 2–3 sentence paragraph pacing, safe bold numbers/dates/currencies skipping code/URLs, italic notes); added `extract_file_mentions()` in [assistant/pipeline/files.py](assistant/pipeline/files.py) (ignoring emails, decorators, CSS `@media`, npm scopes, social handles) + structured CSV/TSV table/stats/aggregation & JSON schema/dot-path readers
- [x] **LaTeX, Mermaid SVG, Syntax Highlighting, Near-Target Caps, Deixis & Auto-Restart:** Offline XSS-safe LaTeX math (`$$...$$`, `$...$`, `\frac`, `\sqrt`, Greek, `^`/`_`), native SVG Mermaid (`flowchart`/`graph`, `sequenceDiagram`), language-aware syntax highlighting & Markdown tables in [web/markdown.js](web/markdown.js) / [web/styles.css](web/styles.css) (and LaTeX/syntax subset in [ui/src/lib/markdown.ts](ui/src/lib/markdown.ts)); protected LaTeX/Mermaid in [assistant/pipeline/format.py](assistant/pipeline/format.py); added `select_to_word_target()` in [assistant/nlp/length_control.py](assistant/nlp/length_control.py) (fills near requested word count instead of returning ~15w); added pointing/deictic resolver [assistant/nlp/deixis.py](assistant/nlp/deixis.py); added [scripts/run_server.sh](scripts/run_server.sh) (`--reload` crash & edit auto-restart)

- [x] **Sarvam P0–P7 Upgrades (Frames, Specialised Engines, RRF, Held-Out Eval, Trained Wikimedia LM, Multilingual Indic):**
  - P0 (`e09afb5`): real LM fluency APIs in `suggestions.py`, sparse `scipy.sparse` PPMI+SVD in `vectors.py`, lower-order continuation tables in `kneser_ney.py`, strict 2-of-2 comparison & claim-level `verified | derived | unverified` status in `verify.py`
  - P2/P3/P5: compositional semantic frames ([assistant/nlp/frames.py](assistant/nlp/frames.py)), specialised `TemporalEngine`/`SpatialEngine`/`DecisionEngine`/`CausalEngine` ([assistant/tools/reasoning_engines.py](assistant/tools/reasoning_engines.py)) wired into [assistant/pipeline/reasoning.py](assistant/pipeline/reasoning.py) & [assistant/pipeline/engine.py](assistant/pipeline/engine.py), Reciprocal Rank Fusion (`rrf_fuse`) across BM25 + exact title + WordNet/aliases + PPMI+SVD in [assistant/pipeline/rag.py](assistant/pipeline/rag.py)
  - P1/Eval: expanded [eval/retrieval_fixture.json](eval/retrieval_fixture.json) (`12 → 36` articles) and zero-overlap held-out [eval/unseen_eval.jsonl](eval/unseen_eval.jsonl) (`44` items); caught and fixed real safety regex gaps (`_INJECTION_REFUSAL_RE`, `_PRIVATE_DEVICE_RE`), Roman-numeral temporal collision (`I` vs `II`), `_is_relevant_wiki_hit()` over-rejection on paraphrased factoids, comparison trailing-context stripping, `"Call me ..."` / recall patterns, and aspect topic stripping (`questions.jsonl + fixture`: `hit@1=0.2125`, `fact_EM=0.6000`, `abstain_acc=0.6286`, `route_acc=0.9810`; `unseen_eval.jsonl`: `hit@1=1.0`, `fact_EM=1.0`, `abstain_acc=1.0`, `route_acc=0.975`)
  - P6 (Online Corpus & LM Cross-Entropy): added polite Wikimedia fetcher [scripts/fetch_corpus.py](scripts/fetch_corpus.py) (`120` EN = `1.74 MB`, `10` HI = `87 KB`, `10` GU = `79 KB`, `0` failures, cached under gitignored `data/runtime/corpus_cache/`); upgraded [scripts/build_language_layer.py](scripts/build_language_layer.py) with held-out multi-order sweeps & vector similarity checks; **strictly held-out results** vs old `0.40 MB` models: `PPM-D` order 5 pruned (`45k` ctx) `3.4662 → 1.8499` BPC (order 6: `1.7962` BPC; CTW depth 5: `2.9983` BPC), `Modified Kneser-Ney` order 3 unpruned `1116.575 → 593.901` PPL / `8.5338` BPW (`2,259 → 20,115` vocab; integer-interned 20-bit packed keys `kn_int_v2` + unified `(total, n1, n2, n3p)` tuples cut loaded RAM from `219.6 → 156.1 MB VmRSS` and `266.8 → 167.6 MB VmHWM` (**-99.2 MB** peak) with identical PPL!), `PPMI+SVD` `min_freq=3` `8,066 × 96` int8 (`3/3` pairs won, `rain → precipitation/rainfall/condensation`), `4.31 MB` total artifacts (`60 MB` budget)
  - P7 (Hindi/Gujarati Morphology & Intent): added [assistant/nlp/multilingual.py](assistant/nlp/multilingual.py) (matra-preserving Devanagari/Gujarati tokenization, suffix-stripping morphology, romanized normalization, native cues) wired into [assistant/nlp/intent_classifier.py](assistant/nlp/intent_classifier.py) with native-script & romanized training phrases
  - Static checks & tooling: installed `mypy 2.5.0` & `pytest 9.2.0` globally for Python 3.14; fixed all **7 `mypy` errors** (including a real latent `AttributeError` in [reasoning.py](assistant/pipeline/reasoning.py) calling `WordSense.definition`/`.antonyms` instead of `.gloss`/`antonyms_for()`), cleaned all **12 safe `ruff` findings** (`F401`/`F541`/`B033`, `0` remaining); `mypy assistant/` passes with **`0` issues in `81` files**
  - Context awareness & user-correction layer ([assistant/pipeline/repair.py](assistant/pipeline/repair.py)): `meaning_shift` (`"No, I meant Python, not Java"` rewrites & replays previous question), `fact_correction` (`"You're wrong, ... is ..."` persists to SQLite `memory_items` and recalls on future turns), `wrong_feedback` (context-aware recovery referencing previous topic/route/status + logs negative feedback), `action_override` (`"Instead, show the steps"`, sticky `"From now on be concise"` / `"reset style"`, `"Don't search Wikipedia, use my notes"`), `topic_switch_back` (`topic_stack` restore via `"Go back to Solar power"`), and `context_status` (`"What did I correct?"`, `"What context do you have?"`)
  - Stateful drafts, Speech-Act NLG & adaptive mixed Markdown ([assistant/nonfact/drafts.py](assistant/nonfact/drafts.py), [assistant/nonfact/compositions.py](assistant/nonfact/compositions.py), [assistant/pipeline/format.py](assistant/pipeline/format.py)): multi-recipient `To`/`Cc`/`Bcc`/`Reply-To` headers, Reiter & Dale content determination (emails/SMS/letters/invitations express speech acts instead of pasting Wikipedia definitions; essays/articles/reports/speeches keep grounding), persisted `DraftArtifact` revision/continuation/regeneration (`"add ... in cc"`, `"change subject to ..."`, `"add a paragraph saying ..."`, `"continue the email"`, `"write a new one"`), 40-name LRU pool (`CHARACTER_NAME_POOL` + `pick_fresh_name`) eliminating repetitive character names, and adaptive mixed Markdown formatting (bold salient numbers/proper nouns/keywords, subtle italic qualifiers, auto-bullets for 3+ enumerated parallel items)
  - Research-backed Phases B–D ([CONTEXT_NLG_PLAN.md](CONTEXT_NLG_PLAN.md)):
    - **Phase B:** exact log-space Forward-Backward **Linear-Chain CRF** ([assistant/nlp/crf_slots.py](assistant/nlp/crf_slots.py), `0.380 ms/sent`, `tok_acc=0.9659`, `slot_F1=0.9589` on small 12-sentence unseen [eval/crf_bio_eval.jsonl](eval/crf_bio_eval.jsonl)), RST discourse tree builder, Barzilay–Lapata entity-grid coherence scorer, and `diff_drafts()` ([assistant/nonfact/coherence.py](assistant/nonfact/coherence.py))
    - **Phase C:** tiny 4-node 2-slice **DBN** (`Dialogue2TBN`), factored belief-state **POMDP** (`DialoguePOMDP`), **Budget MDP** (`ToolBudgetMDP`), and narrow **1D scalar Kalman filter** for continuous preferred word-length smoothing ([assistant/pipeline/dialogue_bayes.py](assistant/pipeline/dialogue_bayes.py))
    - **Phase D:** query-local convex **PSL / HL-MRF** ([assistant/pipeline/psl_verify.py](assistant/pipeline/psl_verify.py), Łukasiewicz t-norms wired into [assistant/pipeline/verify.py](assistant/pipeline/verify.py)) and strictly offline human-reviewed **ILP / MIL** rule proposer ([scripts/induce_rules.py](scripts/induce_rules.py)) — MLNs rejected (`#P-complete`, replaced by PSL) and Kalman rejected for discrete language
    - **Live Wiring (Phases B–D):** wired `LinearChainCRF` fallback into [assistant/nonfact/drafts.py](assistant/nonfact/drafts.py) (`extract_email_headers`), `rank_by_coherence` into [assistant/nonfact/compositions.py](assistant/nonfact/compositions.py) (`_expand_to_target`), `draft_history` (`list drafts`, `compare draft v1 and v2` via `diff_drafts`, `restore draft v1`), persisted `bayes_state` (`Dialogue2TBN`, `DialoguePOMDP`, `ToolBudgetMDP`, and 1D `ScalarKalmanFilter` for continuous word-count preference) emitting live `dialogue_bayes` traces in [assistant/pipeline/engine.py](assistant/pipeline/engine.py), and generated human-gated [eval/induced_rules_review.json](eval/induced_rules_review.json) from `eval/retrieval_fixture.json` triples
    - **Live chat continuity & creativity fixes (`my7vcj67d5zjm5m`, `cli`):** fixed `format_topic_phrase()` so proper nouns never get `"a maya angelou"`; added biographical narrative mode in [assistant/nonfact/creative.py](assistant/nonfact/creative.py) (zero `"wax-sealed tin"` templates for real people) + tightened poem templates & word-boundary `grounded_note` stripping `()`; resolved `"her"`/`"him"`/`"she"`/`"he"` before P3 Aspect RAG & counterfactuals (`"Tell more about her"` / `"What if she would alive"` → `Maya Angelou`, never Wiktionary `"Her"`); intercepted `"Another one"` / `"One more"` after creative/composition/joke turns (never Wikipedia's Mac DeMarco album); guarded missing `@filename` mentions (e.g. `@elements.json` never leaks to Wikipedia `JSONP`); stripped redundant `"reminding for"` & trailing dots in email greetings (`Dear Myname,`, `Subject: Reminder: ...`, crisp `95w` default); routed `"i want to know about java"` to `factoid`
    - **Built-in Lexicon, Mini Dictionary & Free Dictionary API:** ran [scripts/build_lexicon.py](scripts/build_lexicon.py) from Public Domain Webster's 1913 compact JSON into [data/lexicon/dictionary_mini.json.gz](data/lexicon/dictionary_mini.json.gz) (`16,000` entries, `680 KB`) + [data/lexicon/pos_lexicon.json.gz](data/lexicon/pos_lexicon.json.gz) (`47 KB`: `4,000` nouns, `1,800` verbs with `s`/`ed`/`ing` inflections, `1,800` adjectives, `567` adverbs, `53` pronouns with `{person, number, gender, case, category}`, `316` names, `24` phrases; lazy RAM `+7.55 MB` steady / `+11.78 MB` peak); wired keyless `FreeDictionaryClient` ([assistant/sources/dictionary.py](assistant/sources/dictionary.py)) into [assistant/config.py](assistant/config.py), [assistant/sources/registry.py](assistant/sources/registry.py), [assistant/server.py](assistant/server.py), and [assistant/pipeline/execute.py](assistant/pipeline/execute.py) (fixed offline dispatch so `wordnet_lite` + `dictionary_mini` execute when `wiktionary` is absent: `Free Dictionary API -> Wiktionary -> WordNet modern -> built-in mini dictionary -> spell-correct retry`); added POS grammatical usage hints & `definition_dictionary` rendering in [assistant/pipeline/realise.py](assistant/pipeline/realise.py), expanded `get_character_name_pool()` (`316+` names) & POS-aware `format_topic_phrase()` in [assistant/nonfact/story_library.py](assistant/nonfact/story_library.py), and gender/number-aware `resolve_pronoun_candidate()` in [assistant/nlp/lexicon.py](assistant/nlp/lexicon.py) + [assistant/pipeline/engine.py](assistant/pipeline/engine.py) (`"What time is it?"` regression prevented)
    - *(Measured honestly: `319 passed, 3 skipped`; `ruff` clean; `mypy` `0` issues / `90` files; `unseen_eval.jsonl` `fact_exact_match=1.0`, `abstain_accuracy=1.0`, `route_accuracy=0.975` after updating row 32 `"Define resilience"` to `should_abstain: false` because it now defines offline; `questions.jsonl` `fact_exact_match=0.5913` restored by placing modern `wordnet_lite` ahead of 1913 `dictionary_mini`; Webster's 1913 heuristic POS tags words like `"harsh"` as `"noun"` without definition POS tags.)*
    - **Generalized JSON Collection QA (`elements.json`), Modrinth/Keyless APIs, Count/City Customization & Multi-Task Pairing:**
      - Upgraded [assistant/pipeline/files.py](assistant/pipeline/files.py) with dataset-agnostic collection rules (counts, avg/sum/min/max, boolean/equality/numeric `>`/`>=`/`<`/`<=`/`between` filters, superlative rankings `heaviest`/`densest`/`largest`/`top N`, 2-entity Markdown table comparisons, `metadata.units` formatting, temperature conversion `K↔°C↔°F`, synonym + stem matching) — tested read-only on `../elements.json` (`119` elements, heaviest `Ununennium` `315 u`, `11` Gas, `38` radioactive), a modified copy with `Vibranium` (`350.5 u`), and an unrelated `planets.json` schema
      - Expanded [assistant/sources/keyless.py](assistant/sources/keyless.py) with live-probed HTTP 200 keyless APIs (`hackernews`, `github`, `spaceflight_news`, `adviceslip`, `opentdb`, `tvmaze`), Modrinth `project_type`/`loader` facets + `"modrint"` typo handling + custom `limit`, and first-class `intent="keyless"` routing in [assistant/pipeline/route.py](assistant/pipeline/route.py), [assistant/pipeline/understand.py](assistant/pipeline/understand.py), [assistant/pipeline/execute.py](assistant/pipeline/execute.py), and [assistant/pipeline/realise.py](assistant/pipeline/realise.py) (verified live Modrinth: `Sodium`, `Sodium Extra`, `Reese's Sodium Options`)
      - Upgraded [assistant/sources/reference.py](assistant/sources/reference.py) `JokeClient.random_jokes(count=1..10, category=...)` using live-verified single-request batch endpoints (`jokeapi` `?amount=N&safe-mode` + `icanhazdadjoke.com/search?limit=N`, `official-joke-api` excluded due to live HTTP 503; `.random_joke()` fallback kept for minimal stubs) — verified live `7/7` unique jokes
      - Added `"wheater in my city delhi"` / `"latest new"` / `"7 joke"` typo & city/limit parsing plus multi-task action splitting in [assistant/nlp/slots.py](assistant/nlp/slots.py) and crisp `###` Markdown section headers in [assistant/pipeline/engine.py](assistant/pipeline/engine.py) (`_run_multi`), tested end-to-end on `"tell me 7 joke and tell about some latest new and wheater in my city delhi"` (while keeping `"pros and cons"`, `"compare"`, and `"email to A and B"` unsplit)
      - *(Measured honestly: `326 passed, 3 skipped`; `ruff` clean; `mypy` `0` issues across `88` source files.)*
  - *(Open honestly: `Fernet` & `uvloop` still hit `SIGILL` on this CPU — 3 skipped tests, `asyncio` fallback active; `data/models/ppmi_svd.npz` is gitignored.)*

---

## Deferred — Translation (Not Scheduled)

- [ ] Transliteration subsystem (kept separate from translation)
- [ ] Bilingual dictionaries and glossaries / phrase tables
- [ ] Rule-based morphology and grammatical transfer
- [ ] Statistical machine translation (experimental)
- [ ] Optional external translation API
