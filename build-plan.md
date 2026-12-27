# Building a Non-Neural Assistant — Implementation Plan

This document is the build specification for an online-first, classical-NLP
assistant that runs on a phone (Termux backend) with a thin browser frontend.
It covers the pipeline, the algorithms, what lives offline, what comes from
keyless APIs, fallbacks, edge cases, maths, formatting and language
identification (translation is deferred).

---

## 1. Goals and non-goals

**Goals**

- Answer encyclopedic and live-data questions from keyless APIs, with retrieval
  (RAG) and sentence-level answer assembly.
- Hold a basic conversation: greetings, memory of the session, self-reference,
  repair after a correction.
- Identify the language and script of any input, including romanized Hindi,
  Gujarati and other Latin-script languages, and mixed-language text.
- Produce a "thinking" trace from real intermediate pipeline decisions.
- Run on a 4 GB RAM Android device without lag.
- Work offline from a small cache, with a small local dataset for the non-fact
  layer (target: under about 30–60 MB on disk).

**Non-goals**

- The application does not host, load or invoke neural-network models or
  LLMs. Third-party service APIs are permitted, even where their own
  implementation uses neural networks; direct model-inference API calls are
  out of scope for the initial version.
- No translation in the initial version. Language detection is in; producing
  text in another language is deferred (section 13).
- No reasoning on the level of an LLM. The ceiling is: excellent on lookups,
  guided flows and closed tasks; weak on open-ended reasoning.
- No full offline Wikipedia copy. Knowledge comes from the network; the local
  disk holds only cache plus the language layer.

---

## 2. Architecture

```
┌─────────────────────────────────────────────┐
│ Browser (thin frontend, HTML/JS)            │
│   chat UI · thinking panel · streaming      │
└───────────────┬─────────────────────────────┘
                │ HTTP + JSON-RPC on 127.0.0.1
┌───────────────▼─────────────────────────────┐
│ Termux backend — one long-lived Python proc │
│                                             │
│  identify_language → understand → plan →    │
│  execute → verify → realise → format        │
│                                             │
│  SQLite cache + FTS5  ·  PPM  ·  vectors    │
└───────────────┬─────────────────────────────┘
                │ HTTPS (keyless APIs)
   Wikipedia · Wikidata · Wiktionary · Open-Meteo
   Nominatim · Overpass · OSRM · RSS · Crossref
```

### Process model

- One daemon process. Models load once at startup into numpy arrays and dicts.
  Never spawn a process or re-import a model per request.
- Index files are `mmap`'d through SQLite so the OS page cache is shared.
- Tiered loading: core tables and vectors first (under a second), the FTS
  index on first retrieval, the PPM model on first use.
- Resident set target: under about 300 MB, so Android does not kill Termux.
- Bind to a high port (8080 or above); Android blocks ports under 1024.

### Protocol

| Endpoint | Method | Purpose |
|---|---|---|
| `/answer` | POST JSON | Full response with trace |
| `/stream` | POST, streaming response | Trace events and answer tokens as they are produced |
| `/events/{task_id}` | GET, SSE | Alternative streaming path for `EventSource` |
| `/health` | GET | Frontend shows "backend not running" when it fails |

Request body: `{ "session_id": "...", "text": "...", "options": {...} }`.
Response body: `{ "answer": "...", "trace": [...], "citations": [...], "confidence": 0.0 }`.

**Streaming note.** Browser-native `EventSource` can only issue GET requests, so
`POST /stream` cannot be consumed with it. Either read the POST response body
with `fetch()` and parse the event stream yourself, or POST the question to get
a `task_id` and then open `EventSource` on `/events/{task_id}`. Do not specify
POST and `EventSource` together.

---

## 3. Budget

| Item | Size on disk | Resident RAM |
|---|---|---|
| SQLite cache (API responses + article text) | capped at 100 MB, LRU | ~10 MB |
| PPM character model | 15–25 MB | 20–50 MB |
| PPMI+SVD word vectors (20k words × 100 dims, int8) | ~2 MB | ~5 MB |
| Templates, frames, intent patterns | < 1 MB | < 5 MB |
| Pragmatic labelled examples | 5–10 MB | 5 MB |
| Lexicons (emotion, effort) + WordNet subset | 5 MB | 5 MB |
| Character n-gram language models, per language | ~2 MB total | ~2 MB |
| Function-word lists and script tables per language | < 1 MB | < 1 MB |
| CMU pronouncing dictionary (rhyme, syllables) | 4 MB | 4 MB |
| Session and profile store (SQLite) | kilobytes | kilobytes |

Total: about 40–60 MB of the language layer plus up to 100 MB of cache, so
roughly 140–160 MB of disk at the cap, before any optional expansion. RAM
targets: about 150 MB at steady state and under 300 MB peak, and both numbers
must be confirmed by measurement on the target device rather than assumed. The
cache cap is a hard limit enforced by the eviction job.

---

## 4. Technology choices

| Layer | Choice | Why |
|---|---|---|
| Orchestration, routing, templates | Python | Ecosystem, fast to change |
| Retrieval index | SQLite FTS5 | BM25 in C, mmap, tiny RAM, one file |
| Vectors, SVD, similarity | numpy | BLAS in C, no rewrite needed |
| Maths | SymPy | Exact symbolic computation |
| PPM scoring loop | Python first, Cython if profiling says so | Tight loop over a context table |
| Offline index build | Python on a laptop | Runs once, not on the phone |
| Frontend | HTML/JS | Thin client only |

Only compile (Cython, Termux clang) after profiling shows a specific loop
matters. Do not start with a polyglot stack.

---

## 5. Offline datasets

### 5.1 Required

| Dataset | Size | Used for |
|---|---|---|
| PPM character model, order 5–8, trained on 20–40 MB of prose | 15–25 MB | Sentence fluency scoring and reranking |
| PPMI+SVD word vectors, 20k words × 100 dims int8 | ~2 MB | Synonym matching, query expansion, word-sense overlap |
| Intent patterns (regex + examples) | < 1 MB | Social turns, routing |
| Semantic frame definitions | < 1 MB | Constraint and slot extraction |
| Template bank (answer, story, poem, opinion, repair) | < 1 MB | Sentence realisation |
| Pragmatic labelled examples (utterance → intent/reading) | 5–10 MB | Classifier for implicit intent, repair |
| Emotion and effort lexicons (NRC-style, WordNet-Affect subset) | 1–2 MB | Pragmatic reading without retrieval |
| CMUdict (rhyme sets, syllable counts, stress) | 4 MB | Poem generation |
| WordNet subset (synonyms, antonyms, hypernyms) | 3–5 MB | Query expansion, contradiction checks |
| Session and profile store | KB | Memory questions |

### 5.2 Optional, only if measured need appears

- Case base of past (query, good answer) pairs — grows from the query log.
- LSA topic space over cached abstracts — 10–20 MB, helps topic drift.
- A pruned Kneser-Ney n-gram model — only if PPM proves insufficient.

### 5.3 Explicitly excluded

- Any full or partial Wikipedia text dump.
- Any title index of the full 7.3M articles (the API's search endpoint does
  this online).
- Neural embeddings, transformer weights, or any model over ~50 MB.

---

## 6. Online sources (keyless)

| Source | Use | Endpoint shape | TTL | Rate rule |
|---|---|---|---|---|
| Wikipedia REST summary | Article intro text | `/api/rest_v1/page/summary/{title}` | 7 days | 200 req/min, ≤ 3 concurrent |
| Wikipedia Action API search | Title and snippet lookup | `action=query&list=search` | 1 day | 200 req/min, ≤ 3 concurrent |
| Wikipedia Action API extract | Article body text | `prop=extracts` | 7 days | 200 req/min, ≤ 3 concurrent |
| Wikidata SPARQL / entity | Exact facts (dates, capitals, populations) | `wbgetentities`, query service | 30 days | 2 req/s |
| Wiktionary | Word senses, definitions | `action=query&prop=extracts` | 30 days | 2 req/s |
| Open-Meteo | Weather, forecast | `/v1/forecast` | 10–30 min | 1 req/s |
| Nominatim | Geocoding | `/search` | 30 days | 1 req/s, user-agent required |
| Overpass | OSM features (POIs) | `/api/interpreter` | 7 days | 0.5 req/s |
| OSRM | Routing and distance | `/route/v1/driving/...` | 30 days | 1 req/s |
| Frankfurter | Currency rates | `/latest` | 12 hours | 1 req/s |
| RSS feeds | News headlines | feed XML | 30 min | 0.2 req/s |
| Crossref / Open Library | Papers and books | `/works`, `/search.json` | 30 days | 1 req/s |

Local clock and date arithmetic are never an API call.

**Wikimedia limits (2026).** Rate limits are per minute and per client
identity: an unidentified client gets about 10 requests a minute, while a
client sending a compliant `User-Agent` gets about 200 a minute, shared across
the Action API and the REST API. A compliant User-Agent must carry contact
information, for example
`MyAssistant/1.0 (https://example.org; me@example.org) python-requests/2.31`.
Keep concurrency to three or fewer and honour `Retry-After` on 429 and 503
responses; if it is missing, wait at least five seconds and back off. Do not
assume a flat 5 requests a second as earlier drafts of this plan did.
Open-Meteo's free tier is for non-commercial use, so check its terms before
shipping.

---

## 7. Cache design

### 7.1 Schema

```sql
CREATE TABLE cache (
  key         TEXT PRIMARY KEY,   -- sha256 of the canonical query + source
  source      TEXT NOT NULL,
  payload     TEXT NOT NULL,      -- JSON
  fetched_at  INTEGER NOT NULL,   -- unix seconds
  last_access INTEGER NOT NULL,   -- unix seconds, updated on every read
  ttl         INTEGER NOT NULL,
  stale_ttl   INTEGER NOT NULL DEFAULT 0  -- how long a stale entry may be served
);

CREATE VIRTUAL TABLE articles_fts USING fts5(
  title, body, tokenize = 'porter unicode61'
);
```

### 7.2 Rules

- **Cache key**: the canonical query hashed with the source name. The
  canonical form strips case and punctuation but keeps negation ("not", "no",
  "without"), numbers, dates, units and the locale, because dropping any of
  those merges questions whose answers differ.
- **LRU is by `last_access`**, not `fetched_at`: a popular entry stays even
  when it is old.
- **Single-flight**: one in-flight request per key; concurrent callers wait on
  the same future.
- **Token bucket per host**: as in the table above. A full bucket is required
  before a call; requests queue rather than fail.
- **Backoff**: on 429 or 5xx, wait 1 s, 2 s, 4 s, then give up and use stale
  cache or report failure.
- **Eviction**: LRU by `last_access`, oldest first, when total payload size
  exceeds 100 MB. Never evict unexpired entries if an expired one exists.
- **Stale serving is per source, not global.** A stale weather reading is
  useless after about 30 minutes and a stale exchange rate after a day, while
  an article summary stays valid for 30 days. Each source sets its own
  `stale_ttl`, and a value of zero means it is never served stale.
- **Refresh**: a background job refreshes the most-requested entries when
  their TTL passes; it never blocks a user request.

---

## 8. The pipeline

Stages run in order. Each emits a trace event with `{stage, decision, score, evidence}`.

```
normalise → identify_language_and_script → understand → route → plan → execute → verify → realise → format
```

| Stage | Input | Output | Budget |
|---|---|---|---|
| normalise | raw text | tokens, cleaned query; original text kept | 5 ms |
| identify_language_and_script | cleaned text | language, script, romanization, mixed spans, confidence | 5 ms |
| understand | tokens | intent, entities, constraints, unknown words | 20 ms |
| route | frame | question class + default source | 5 ms |
| plan | frame | task DAG | 5 ms |
| execute | DAG | results + confidences | up to 2 s |
| verify | candidate answer | pass/fail + reasons | 30 ms |
| realise | verified facts | sentences | 20 ms |
| format | sentences | markdown | 5 ms |

### 8.1 Normalise

- Lowercase for matching, keep the original for the answer.
- Expand contractions, strip punctuation, split into sentences.
- Spelling correction with SymSpell or edit distance against a frequency list.
- Never translate or transliterate the input during normalisation.

### 8.2 Identify language and script

- Script from Unicode Script properties; language from a character n-gram
  classifier; romanization and code-switching from token-level features
  (section 13).
- Record `{language, script, romanized, mixed, spans, confidence}` with the
  turn and carry it through the pipeline.
- If confidence is low or the input is too short, the detector abstains and
  the router asks one clarifying question.
- If the language is unsupported, keep the original text and say so; do not
  feed it into the English parser.
- Tokenisation and stemming are language-specific. SQLite's Porter stemmer is
  English-only, so use the matching Snowball stemmer or an FST analyser for
  another language.

### 8.3 Understand

- Intent classification with a MaxEnt (logistic regression) classifier over
  TF-IDF plus hand features.
- Slot extraction with CRF or regex per slot type (place, date, quantity,
  unit, name).
- Semantic frame filling: map the sentence onto a frame
  `{intent, target, constraint, outcome}`.
- Coreference: resolve pronouns against the dialogue state's last entities.
- OOV and word-sense resolution (see section 9.3).

### 8.4 Route

Question classes and default sources (the router's class list):

| Class | Example | Default source |
|---|---|---|
| factoid | who invented the telephone | Wikipedia → Wikidata |
| definition | what does pernicious mean | Wiktionary |
| live_data | weather in Junagadh tomorrow | Open-Meteo |
| place | how far is Gir from here | Nominatim → OSRM |
| computation | 18% of 2,400 | SymPy |
| comparison | Samsung vs Pixel camera | two retrievals + template |
| memory | what did I say earlier | session log |
| pragmatic | three hours to fix, five minutes to break | pragmatic layer |
| creative | a poem on monsoon | grammar + CMUdict |
| procedural | how to apply for a PAN | Wikipedia + step extraction |
| ambiguous | book it (no referent) | ask one clarifying question |
| unknown | score below threshold | say so plainly |

### 8.5 Plan

A plan is a DAG of tasks:

```json
{
  "tasks": [
    {"id": "t1", "type": "geocode", "args": {"place": "Junagadh"}, "depends_on": []},
    {"id": "t2", "type": "forecast", "args": {"day": "tomorrow"}, "depends_on": ["t1"]},
    {"id": "t3", "type": "rule", "args": {"name": "umbrella"}, "depends_on": ["t2"]},
    {"id": "t4", "type": "realise", "args": {"template": "advice"}, "depends_on": ["t3"]}
  ],
  "budget": {"max_tasks": 5, "max_retries": 2, "deadline_ms": 4000}
}
```

Task types: `retrieve`, `api`, `compute`, `rule`, `ask_user`, `realise`.

### 8.6 Execute

- Topological execution; independent tasks run concurrently with `asyncio`.
- Every task returns `{value, confidence, source, elapsed_ms}`.
- A task with `confidence < 0.4` is treated as failed and its fallback chain
  runs.

### 8.7 Fallback chains

| Task | Fallback order |
|---|---|
| factoid | Wikipedia summary → Wikidata → Wikipedia search → "I could not find this" |
| definition | Wiktionary → WordNet subset → spell-correct then Wiktionary |
| live_data | API → stale cache → "I cannot check this right now" |
| place | Nominatim → cached geocode → ask the user for a city |
| computation | SymPy → plain Python arithmetic → refuse rather than guess |
| retrieval miss | vector query expansion → reworded query → ask a clarifying question |

A second failure on the same task ends that branch and the answer degrades to
a hedge or a question. Never fabricate.

### 8.8 Verify — claim level, not sentence level

Token overlap cannot prove a sentence is supported by its source. A passage
mentioning two dates can hand the right date to the wrong event, and the
overlap looks perfect. Verify at the level of atomic claims instead.

1. **Split** the candidate answer into atomic claims, one fact each. A
   dependency parse plus the clause boundaries gives you the split points.
2. **Extract** from each claim the entities, quantities, dates, units and the
   relation between them (subject, predicate, object).
3. **Bind** each claim to the passage it came from, and keep that provenance
   with the sentence all the way to the response.
4. **Check** each extracted value against the source: the number appears in the
   same sentence or the same structured record, the date belongs to the right
   entity, the relation matches the direction (who did what to whom), and a
   Wikidata lookup confirms dates and quantities where the text is ambiguous.
5. **Reject** an unsupported claim outright. Do not lower its confidence and
   ship it anyway.

| Check | Method | On failure |
|---|---|---|
| claim support | every extracted entity, number and date appears in the bound passage | drop the claim, try the next candidate sentence |
| relation direction | subject and object match the source order | re-extract or drop the claim |
| number consistency | every numeral appears in the source or came from SymPy | recompute, or drop the number |
| constraint satisfaction | parsed slots (length, language, format) | re-realise from the template |
| contradiction | negation scope and WordNet antonyms against the source | hedge the sentence |
| confidence | retrieval score below threshold | answer "I could not find this" |

A groundedness failure is a gate, not a score: a fluent sentence that is not
supported must never be chosen over a plainer one that is.

### 8.9 Realise — candidate generation and multi-scorer ranking

Generate three to five candidates from the retrieved sentences and the
templates, then score them with independent signals instead of letting one
language model choose:

$$S(c) = w_1 R(c) + w_2 N(c) + w_3 P(c) + w_4 V(c) + w_5 G(c)$$

| Term | Signal | Source |
|---|---|---|
| R | retrieval relevance | BM25 / TF-IDF cosine against the query |
| N | word-level fluency | modified Kneser-Ney |
| P | character-level fluency | PPM |
| V | semantic similarity to the question | PPMI+SVD vectors |
| G | grammaticality | dependency parser or PCFG score |

Normalise each term to 0–1 before combining, because raw probabilities from
different models are not comparable, and calibrate the weights on the
evaluation set rather than picking them by feel.

**Two hard gates run before the score, not inside it:**

- claim support (section 8.8) — an unsupported candidate is rejected;
- constraint satisfaction — length, format, language, required slots.

A fluent hallucination must never outscore a plainer supported answer, which
is exactly what happens if groundedness is only one weighted term.

After ranking, fill the template and vary openers and closings from a small
pool so repetition is not obvious.

### 8.10 Format

- Apply the markdown shape the request implies: heading, list, table, code.
- A table only for a real grid; otherwise lists.
- Answer first, detail after; keep the whole reply under about 250 words
  unless the user asked for more.


---

## 9. Algorithms catalogue

### 9.1 Used, and where

| Algorithm | Used in | Why it earns its place |
|---|---|---|
| BM25 (SQLite FTS5) | retrieval | Standard, fast, zero RAM overhead |
| Unicode script properties | script detection | Table lookup, exact, no model |
| Character n-gram Naive Bayes / MaxEnt | language identification | Tiny, works on short text, can abstain |
| PPM-D (order 5–8, escape + exclusion) | character fluency scoring | Best fluency per byte; no vocabulary needed |
| Modified Kneser-Ney, word orders 3–5 | word-level fluency scoring | Proper smoothing for unseen sequences; strong baseline |
| CTW / prediction suffix tree | experimental, adaptive context | Compare against PPM and Kneser-Ney before deploying |
| PMI | word association | Cheap signal for collocations and query expansion |
| PPMI + SVD | word vectors | Word similarity without a neural net |
| TF-IDF cosine | sentence scoring | Cheap, effective, interpretable |
| MaxEnt classifier | routing, intent | Same family as logistic regression, tiny |
| CRF | slot extraction | Good on short spans |
| Lesk with PPMI overlap | word-sense disambiguation | Classical, adequate for dictionary senses |
| TextRank | extractive summary of session log | Gives "what did we talk about" |
| SymSpell / edit distance | spelling correction | Fast, deterministic |
| Finite-state transducer | morphology, transliteration | Rule-based, exact on covered forms |
| Centering theory | focus tracking | Cheap coreference support |
| Semantic frames | constraint extraction | Turns free text into structured slots |
| Case-based reasoning | answer reuse from logs | Improves with use, no retraining |
| Dialogue state tracking | memory, follow-ups | Small and reliable |
| Grammar + templates (Tracery-style) | stories, poems | Structurally correct output |
| CMUdict rhyme and syllable counts | poetry | Real rhymes, real meter |

### 9.2 Skipped, and why

| Algorithm | Reason |
|---|---|
| PCFG + CYK parsing | Cubic in sentence length; a hand-written grammar will not cover open-domain English |
| CCG / TAG parsing | Lexicon construction is a project in itself |
| Markov Logic Networks | Grounding and inference are too slow for a live reply |
| Bayesian networks, Dempster-Shafer | Same; useful only in background jobs |
| ACT-R, SOAR, OpenCog | Entire cognitive architectures, not components |
| ASP, Datalog, ILP, genetic programming | Heavy solvers; no measured gain here |
| Infini-gram | Needs a multi-terabyte suffix-array index |
| MCTS, simulated annealing for generation | No value function to search against |

### 9.3 Word-sense resolution (the uncertainty path)

1. The parser flags a word as ambiguous (multiple senses in WordNet, or low
   POS confidence).
2. Fetch the senses from Wiktionary (or the local WordNet subset).
3. Score each sense's gloss against the sentence context with PPMI vector
   cosine (Lesk with embeddings-free similarity).
4. Fix the winning sense, re-parse, and continue planning.

### 9.4 Symbolic inference layer

A small rule engine over the extracted facts, bounded so it can run inside the
request budget.

- **Typed intermediate representation**: every extracted fact becomes a tuple
  like `(entity, relation, value, source, confidence)`.
- **Entity and relationship graph**: the tuples are the edges; the dialogue
  state and the retrieved page contribute to the same graph.
- **Production rules**: hand-written implications over that graph, for example
  `owns(person, phone) ∧ charging(phone) ∧ overheating(phone) → possible_cause(charging, overheating)`.
- **Forward chaining**: fire rules until no new fact appears or a depth limit
  (3–5 iterations) is reached.
- **Backward chaining**: for a yes/no question, start from the goal and check
  whether the premises can be satisfied from the graph.
- **Constraint propagation**: slot constraints (length, language, units,
  numeric ranges) are checked against the candidate answer and narrowed when
  two constraints conflict.
- **Contradiction detection**: if a derived fact and a source fact disagree,
  prefer the higher-priority source and note the conflict in the trace.

Keep the rule base small and the iteration depth capped; this is where a
classical system can beat a small LLM on a well-defined task, and also where
an unbounded rule engine turns into a slow loop.

---

## 10. Memory and dialogue state

Keep per session:

- `last_entities` (list of resolved entities with types)
- `last_intent`
- `topic` (rolling top terms)
- `turns` (last 20, for summarisation)
- `profile` (name, city, preferences, explicitly stated facts)

| Question | Answer source |
|---|---|
| "who am I" | profile record |
| "what did we talk about" | TextRank over the last 20 turns |
| "and his wife?" | coreference against `last_entities` |
| "you said earlier…" | turn log lookup |
| "what do you know about me" | profile dump, in prose |

Profile facts are only written when the user states them explicitly. Never
infer and store.

---

## 11. Non-fact layer

### 11.1 Social turns

Intent patterns map to templates that read from state:

- greeting → persona opener, vary by turn count
- "who are you" → persona record (name, purpose, limits)
- thanks, goodbye → short closings
- repair ("no, I meant…") → reset the last intent and re-plan

### 11.2 Stories and poems

- **Poem**: pick a rhyme scheme (ABAB or AABB), choose a line template per
  line with slots for a topic noun and an image, filter candidate words by
  syllable count from CMUdict, verify the rhyme set matches, optionally check
  stress pattern for meter.
- **Story**: a plot grammar with steps setup → problem → attempt →
  complication → resolution, each a template with slots filled from the topic
  and a small narrative lexicon (characters, places, feelings, actions).
- **Markov chains**: allowed only at order 2–3 and mixed into templates; higher
  orders copy source sentences verbatim, which is plagiarism.

### 11.3 Pragmatics

- Sentiment from a lexicon, not a classifier, for speed.
- Sarcasm cue = positive word plus negative situation; treat as a hedge signal,
  not as understanding.
- Disproportion rules: two quantities plus an effort verb and a break verb
  ("three hours fixing, five minutes to break") → template about wasted effort.
- If a pragmatic reading is uncertain, say what you noticed rather than
  assuming the emotion.

---

## 12. Maths and tools

| Need | Tool | Notes |
|---|---|---|
| Arithmetic, algebra, equations | SymPy | exact, symbolic |
| Percentages, ratios | SymPy | parse "18% of 2,400" → `18/100*2400` |
| Unit conversion | a unit table + SymPy | km/miles, °C/°F, kg/lb |
| Word problems | a small grammar: numbers + units + operator keywords | "of" → multiply, "per" → divide, "more than" → add |
| Date arithmetic | Python `datetime` | never an API |
| Currency | Frankfurter | cache 12 h |

Verification is mandatory: recompute every numeric result, and check that any
number in the answer either appears in the source text or was produced by a
tool.

---

## 13. Language identification (and deferred translation)

The initial version identifies language and script; it does not translate,
transliterate, or silently convert the input.

| Capability | Initial version | Later |
|---|---|---|
| Script detection | yes | improve coverage |
| Language detection | yes | improve accuracy |
| Romanized language detection | yes | improve coverage |
| Mixed-language detection | basic | advanced |
| Transliteration | no | optional |
| Dictionary-based translation | no | optional |
| Rule-based translation | no | optional |
| Statistical translation | no | experimental |
| External translation API | no | optional |

### 13.1 Classical methods

- **Script**: Unicode Script properties per code point (Devanagari, Gujarati,
  Bengali, Tamil, Telugu, Latin) — a table lookup, not a model.
- **Language**: character n-gram Naive Bayes or MaxEnt classifier, 1–4 grams,
  trained on small per-language samples.
- **Supporting evidence**: word-frequency dictionaries and function-word
  patterns ("the", "and" for English; "hai", "nahi", "kya" for romanized
  Hindi; "chhe", "nathi" for romanized Gujarati).
- **Romanized text**: character n-grams plus lexical features, because Latin
  script does not mean English.
- **Code-switching**: classify per token or per segment and return spans.
- The detector may abstain: on a very short or ambiguous input it reports low
  confidence rather than guessing.

### 13.2 Examples the detector should distinguish

| Input | Expected identification |
|---|---|
| Hello, how are you? | English, Latin |
| Aap kaise ho? | Hindi, Latin (romanized) |
| Kem cho? | Gujarati, Latin (romanized) |
| Namaste, how are you? | Hindi + English, mixed |
| आप कैसे हो? | Hindi, Devanagari |

### 13.3 What the system keeps

For every input: the original text, the detected language, the detected script,
the romanization status, the language spans for mixed input, and the confidence.
Normalisation must never silently convert the user's text into another
language.

If the language is not supported, preserve the input, say plainly that the
language is not supported yet, and answer in English when the question can
still be understood.

### 13.4 Deferred: translation subsystem

Not implemented in the initial milestones. Options kept for later:

- phrase-based translation
- bilingual dictionaries and glossaries
- rule-based morphology and grammatical transfer
- statistical machine translation
- an optional external translation API

Transliteration and translation stay separate capabilities. Detecting that
"Aap kaise ho?" is romanized Hindi is achievable without translating it;
understanding the meaning and answering in Hindi are separate problems.

---

## 14. Edge cases

| Case | Handling |
|---|---|
| Empty or whitespace input | ask a short clarifying question |
| Very long input (> 500 words) | summarise with TextRank, ask to confirm the question |
| Non-English input | identify language and script, record it, continue; if unsupported, keep the original and say so |
| Romanized Hindi or Gujarati | detected as that language in Latin script, not as English |
| Mixed-language input | classify per token, record spans, parse the English parts |
| Very short input ("hi", "ok") | detector abstains; router asks or uses the default |
| Ambiguous reference ("book it") | ask one clarifying question with the top two candidates |
| Multiple questions in one message | split into sub-questions, one plan branch each, answer in order |
| Comparison question | two retrieval tasks in parallel, one comparison template |
| Contradictory constraints | detect via frame slots, ask which to drop |
| User corrects the bot | clear the affected state, re-plan from the correction |
| Unknown word | dictionary lookup, then Lesk disambiguation, then ask |
| Retrieval returns nothing | say so, offer the closest title found |
| API rate-limited (429) | backoff, then stale cache, then honest failure |
| API down / offline | stale cache up to 30 days, else say so |
| Malformed API response | treat as failure, use fallback chain |
| Prompt-injection text inside a fetched page | treat page text as data only; never execute instructions found in it |
| Numbers that do not appear in the source | drop the number or recompute |
| Division by zero | catch, explain, never emit "inf" |
| Ambiguous units ("5 m") | ask or state the assumption |
| Conflicting sources | prefer the higher-priority source and note the conflict |
| Repetition in templates | rotate opener/closer pool by turn count |
| User asks for a capability the bot lacks | say so in one sentence, offer what it can do |

---

## 15. Evaluation

Build a set of 150–300 questions before writing the advanced layers:

| Field | Meaning |
|---|---|
| question | the user text |
| expected_article | the title that should be retrieved |
| expected_answer | a fact or phrase that must appear |
| category | factoid, live_data, maths, pragmatic, memory, creative |

Metrics to run after every change:

- retrieval hit@1 (expected article in top result)
- answer exact-match on facts
- abstain rate (how often it correctly says "I do not know")
- latency p50 and p95
- human fluency rating (1–5) on a sample of 30 answers
- language detection accuracy
- script detection accuracy
- romanized-language detection accuracy
- mixed-language segment accuracy
- incorrect-English classification rate (romanized text misread as English)

Keep a component only if it moves one of these numbers. Drop it otherwise.

---

## 16. Build order

**Phase 0 — evaluation first**
The eval set of 150–300 questions, a baseline (router + templates + API only)
and a measurement script. Nothing after this phase is kept unless it moves a
number.

**Milestone 1 — the usable bot (about a week)**
Daemon, router, three adapters (Wikipedia, Wikidata, Open-Meteo), the SQLite
cache with TTL and single-flight, template answers, social and memory turns,
the `/answer` and `/health` endpoints.

**Milestone 2 — understanding**
Language and script identification, intent classifier, semantic frames, slot
extraction, coreference, dialogue state, and the routing table wired to real
handlers.

**Milestone 3 — retrieval and verification**
BM25 retrieval, sentence ranking, claim-level verification with provenance,
and the candidate scorer with its two hard gates.

**Milestone 4 — tools and planning**
SymPy maths, unit conversion, the planner DAG with fallback chains, constraint
propagation, the symbolic inference layer, streaming.

**Milestone 5 — the language layer**
PPM-D, modified Kneser-Ney, PPMI+SVD vectors, the pragmatic layer, story and
poem grammar, the thinking trace panel. Each of these goes in only if the eval
set improves; PPM in particular is an experiment until it proves otherwise.

**Milestone 6 — adaptation**
Query log, case-based answer reuse, periodic refresh job, and any optional
dataset the eval set justifies.

**Deferred — translation (not scheduled)**
Phrase tables, glossaries, rule-based and statistical translation, or an
external translation API. See section 13.4. None of it belongs in the initial
milestones.

---

## 17. What the review changed

| Change | Reason |
|---|---|
| Claim-level verification with provenance | token overlap cannot prove support |
| Multi-scorer ranking with rejection gates | one language model must not pick the answer; groundedness is a gate, not a weight |
| PPM-D for characters, modified Kneser-Ney for words, CTW as an experiment | separate responsibilities instead of one model doing everything |
| Wikimedia per-minute limits, compliant User-Agent, ≤ 3 concurrent | 2026 rate-limit policy replaced the flat 5 req/s assumption |
| `last_access` column, per-source stale window, key keeps negation/numbers/dates/units/locale | LRU and stale-serving rules were wrong as written |
| `fetch` streaming or GET `EventSource` on a task id | `EventSource` cannot POST |
| Language-specific tokenisation and stemming | Porter is English-only |
| Phase 0 evaluation, reordered milestones | stops algorithm collection becoming the project |
| Symbolic inference layer added | gives bounded multi-step reasoning the planner lacked |
| Language and script identification is its own stage; translation deferred | detection is useful alone and must not depend on a translator |

---

## 18. Honest limits

- The bot does not reason. It retrieves, plans, checks and assembles.
- Creative output is structurally correct and shallow; any subtle constraint
  will expose it.
- Pragmatic understanding covers the cases in the pattern bank and fails on
  novel ones.
- Translation is not implemented in the initial version: it identifies
  language and script only, and free-text translation later would need a
  network service.
- The thinking trace is real, but it is a trace of retrieval and planning, not
  of thought.
