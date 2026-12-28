# Continuity & Internal Architecture Plan

> **Origin:** Expands [sarvam](sarvam) and grounds it in the actual codebase (`HEAD 12b9b17`) alongside six core missing pillars: **rich internal IR**, **structured memory**, **source detection & wait-mode**, **aspect-aware RAG**, **emoji/symbol semantics**, and **bounded re-entrant back-routing**.
>
> **Scope invariants:** Strictly Non-NN / zero LLMs / zero `eval()` or `exec()`. Translation remains deferred. Keep steady-state RAM ~150 MB / peak < 300 MB, SQLite cache hard-capped at 100 MB. Reuse existing modules (`coref.py`, `suggestions.py`, `session.py`, `files.py`, `texttools.py`, `intent_classifier.py`, `textrank.py`, `ranker.py`) instead of duplicating them.

---

## 1. Critique of `sarvam` & Verified Codebase Gaps

| `sarvam` item | Current status in repo | Concrete gap to close |
|---|---|---|
| Discourse state & elliptical follow-ups | [coref.py](assistant/nlp/coref.py) (93 lines) resolves short pronoun follow-ups (`<= 10` words) against `last_entities` | No persisted `TopicFrame`, no noun-less ellipsis (*"its pros?"*, *"and disadvantages?"*, *"how does it work?"*), no unread-sentence cursor, `_RECENT_CREATIVE_KEYS` lives in RAM only |
| Answer-type router | [route.py](assistant/pipeline/route.py) routes coarse `QUESTION_CLASSES` (`factoid`, `definition`, `comparison`, ...) | No fine-grained `AspectSpec` (`pros`, `cons`, `mechanism`, `examples`, `history`, `cost_scale`, `steps`, `simplify`, `expand`, `provenance`) |
| Section-aware retrieval & knowledge cache | [wikipedia.py](assistant/sources/wikipedia.py#L150-L199) calls `prop=extracts&explaintext=1` with `exchars=200..8000` only | Deep sections (`Advantages`, `Criticism`, `Applications`, `History`) get truncated; no `== Heading ==` splitter, no `action=parse&prop=sections` / `section=N`, no `article_sections` cache |
| Question planner & chips | [suggestions.py](assistant/pipeline/suggestions.py) (157 lines) emits grounded chips | Four emitted chips have **no dedicated handlers**: `"Where did you read that?"`, `"Explain that more simply"`, `"Explain the numbers"`, `"Walk me through the steps"` |
| Feedback log & ranker re-weighting | [ranker.py](assistant/pipeline/ranker.py#L29-L36) uses fixed `DEFAULT_WEIGHTS` (`R=0.50, N=0.10, P=0.10, V=0.20, G=0.10`) | No local feedback table capturing chip clicks, `👍`/`👎`, retries, or accept/reject signals to tune weights safely |
| Normalisation & symbol preservation | [normalise.py](assistant/pipeline/normalise.py) (110 lines) keeps raw text separately but `_TOKEN_RE` drops emojis, emoticons, and most math/arrow operators | Meaningful emojis (`👍`, `👎`, `😡`, `⏳`, `❓`), emoticons, and symbols (`×`, `÷`, `≈`, `→`, `±`, `₹`) are never surfaced as structured turn signals |
| Pipeline control flow | [engine.py](assistant/pipeline/engine.py) (459 lines) does pre-stage `split_multi_questions()` then linear 1-pass `_run_single()` | Stages cannot route **back** to `understand`/`route`/`plan`/`execute`; `_run_multi()` drops `attachments`, loses live `on_trace` during execution, and does not share state across sub-questions |
| Internal representation | [types.py](assistant/types.py) (283 lines) has `SemanticFrame`, `TaskPlan`, `SessionState`, `AnswerResponse` | Missing a unified `TurnIR` — downstream modules repeatedly re-run ad-hoc regexes on raw text instead of reading shared typed fields |

---

## 2. Pillar A — Rich Internal Representation (`assistant/types.py`)

Introduce a single typed intermediate representation (**`TurnIR`**) plus a persisted **`DiscourseState`**, so every stage reads and enriches structured fields instead of re-parsing raw strings.

```text
Raw text + attachments + SessionState + DiscourseState
        │
        ▼
  ┌──────────────────────────────────────────────────────────┐
  │ TurnIR                                                   │
  │  • raw_text, clean_text, sentences, tokens, language     │
  │  • symbols: SymbolSignals                                │
  │  • source_bindings: list[SourceBinding]                  │
  │  • input_topology: str                                   │
  │  • aspect: AspectSpec                                    │
  │  • memory_ops: list[MemoryOp]                            │
  │  • relevant_memories: list[MemoryRecord]                 │
  │  • resolved_topic: str | None                            │
  │  • frame: SemanticFrame                                  │
  │  • sub_tasks: list[SubTaskSpec]                          │
  │  • pending_action: str  (none|wait|bind|pause|clear)     │
  │  • control: ControlFlowState  (hop, visited, reason)     │
  │  • provenance_refs: list[ProvenanceRef]                  │
  └──────────────────────────────────────────────────────────┘
```

### Core dataclasses to add
- **`SymbolSignals`**: `emojis: list[EmojiSignal]` (char, category, polarity, count), `emoticons: list[str]`, `reaction: str | None` (`confirm|reject|thanks|humor|anger|sadness|thinking|question|emphasis|cancel|wait`), `operators: list[str]` (`×`, `÷`, `−`, `≈`, `≤`, `≥`, `≠`, `→`, `±`, `√`, `π`, `²`, `³`, `∞`), `currencies: list[str]`, `units: list[str]`, `markers: list[str]` (`@file`, `#tag`, `/cmd`, `!`, `?`), `sentiment_hint: float` (`[-1.0, +1.0]`), `is_symbol_only: bool`.
- **`SourceBinding`**: `origin` (`inline_text | uploaded_file | session_file | prev_turn_text | prev_assistant_answer | pending_user_supply | local_memory | local_cache_section | online_api`), `ref_id` (filename / `turn_id` / cache key / URL), `span` (char range or line range `L1-L12`), `role` (`primary | secondary | comparison_a | comparison_b | context_only`), `text_preview`, `confidence`.
- **`AspectSpec`**: `primary` (`overview | pros | cons | pros_and_cons | mechanism | examples | history | cost_scale | comparison | definition | steps | simplify | expand | provenance | transform_artifact | feedback`), `secondary: list[str]`, `section_aliases: list[str]`, `sentence_budget: int`, `is_elliptical: bool`, `resolved_from_discourse: bool`.
- **`MemoryRecord`**: `id`, `category` (`profile | fact | preference | correction | math_var | artifact | creative_seen | feedback_hint`), `key`, `value`, `scope` (`turn | session | persistent`), `explicit: bool`, `confidence: float`, `created_at`, `updated_at`, `expires_at: int | None`, `pinned: bool`, `supersedes: str | None`, `source_turn_id: str`.
- **`PendingExpectation`**: `task_id`, `intent`, `aspect`, `missing_slot` (`text | file | clarification | confirmation`), `target_question`, `instruction_summary`, `created_turn: int`, `ttl_turns: int = 3`, `waiting_mode: bool = True`, `bound_refs: list[str]`.
- **`TopicFrame`**: `topic`, `entity_type` (`person | tech | place | concept | event | media | unknown`), `source_title`, `source_url`, `available_headings: list[str]`, `covered_sections: list[str]`, `unread_sentence_hashes: list[str]`, `last_answer_type`, `last_citations: list[dict]`, `last_artifact: dict | None` (`kind`, `title`, `text_preview`, `turn_id`), `open_questions: list[str]`.
- **`SubTaskSpec`**: `id`, `text`, `route_hint`, `aspect_hint`, `depends_on: list[str]`, `source_bindings: list[SourceBinding]`, `status` (`pending | running | done | failed | abstained`).
- **`ControlFlowState`**: `hop_count: int = 0`, `max_hops: int = 3`, `visited_routes: set[str]`, `reenter_target: str | None` (`understand | route | plan | execute | ask_wait`), `reenter_reason: str`, `deadline_ms: int`, `history: list[dict]`.
- **`DiscourseState`**: `active_topic: TopicFrame | None`, `topic_stack: list[TopicFrame]` (capped, e.g. 5), `pending: PendingExpectation | None`, `recent_creative_keys: list[str]` (moved out of RAM in `execute.py`), `last_suggestions: list[str]`, `last_user_feedback: str | None`, `updated_at: int`.

---

## 3. Pillar B — Better Memory Handling (`assistant/storage/session.py` + `assistant/memory/`)

Replace fragmented storage (flat `profile` JSON, separate `vars` JSON, RAM-only `_RECENT_CREATIVE_KEYS`, unpersisted `last_artifact`) with a unified, explicit, auditable memory layer while keeping `profile` and `vars` backwards-compatible.

### Schema (online migration on existing `sessions.sqlite3`)
- Add `discourse TEXT NOT NULL DEFAULT '{}'` column to `sessions`.
- Add `memory_items` table:
  - `id`, `session_id`, `category`, `key`, `value`, `scope`, `explicit`, `confidence`, `pinned`, `supersedes`, `source_turn_id`, `created_at`, `updated_at`, `expires_at`, `active` (`1|0`).
  - Unique partial/active lookup index on `(session_id, category, key)` where `active = 1`.
- Optional lazy FTS5 index `memory_fts` over active `key + value` for relevance recall.
- Keep `sessions.profile` and `sessions.vars` mirrored on write for existing API/tests until migration completes.

### Capabilities
1. **Explicit write & conflict superseding:** *"Actually, my favorite color is green"* marks the old `blue` record `active=0`, inserts `green` with `supersedes=<old_id>`, and acknowledges the update naturally.
2. **Scoped / temporary memory:** distinguish *"for this question, assume x = 5"* (`scope=turn`) vs *"let a = 190"* (`scope=session`) vs *"remember that my exam is on Monday"* (`scope=persistent`).
3. **Grouped recall & selective forgetting:** *"what do you remember about me?"*, *"what variables are set?"*, *"forget my exam date"*, *"forget everything except my name"*, *"clear variables"*.
4. **Pinning & TTL expiry:** `turn`-scoped items expire after the turn; non-pinned ephemeral notes expire cleanly; pinned items survive turn-window pruning (`max_turns=20`).
5. **Relevance-scored retrieval into `TurnIR`:** pull only the top matching `MemoryRecord` entries (FTS5/keyword overlap + active `math_var`s + pinned `profile` basics) instead of injecting every stored record blindly.
6. **Persist discourse artifacts:** store `recent_creative_keys`, `last_artifact` (`email`, `letter`, `essay`, `story`, `summary`, `math`), and `last_citations` in `sessions.discourse` so follow-ups (*"make that email shorter"*, *"where did you read that?"*) survive daemon restarts.
7. **Privacy guardrail:** never silently infer sensitive personal attributes; require explicit user statement for profile/fact writes.

---

## 4. Pillar C — Source Detection & Deferred Input / "Wait" Mode (`assistant/pipeline/source_detect.py`)

Classify **how the user delivered (or plans to deliver) source material** before calling any external API.

### Input Topology Matrix
| Topology | Example | Behavior |
|---|---|---|
| `file_attached_with_query` | `@notes.md summarize key risks` | Bind uploaded/session file as `primary`; skip web search |
| `file_attached_only` | Uploads `report.txt` with empty/minimal prompt | Acknowledge filename, word/line count; store `PendingExpectation(missing_slot="clarification")`; ask what to do (summarize / Q&A / diff) |
| `inline_text_then_query` | Long pasted paragraph(s) + trailing *"summarize this in 3 lines"* | Split source block vs instruction span via line/sentence boundary + cue words; bind inline block as `primary` |
| `query_then_inline_text` | *"Find the main pros from this:\n<pasted text>"* | Split leading instruction vs trailing payload; bind payload as `primary` |
| `asked_first_text_later` | Turn 1: *"Summarize the text I'm about to send"* → Turn 2: pastes text or uploads file with no question | Turn 1 stores `PendingExpectation(intent="summarize", missing_slot="text")`; Turn 2 auto-binds payload and **re-enters `understand/route`** to run Turn 1's task immediately |
| `deferred_wait_signal` | *"Wait, I'll paste it in a second"*, *"hold on, uploading the file"*, *"sending next message"*, standalone `⏳` | **Zero Wikipedia/API calls.** Reply briefly acknowledging wait; set `PendingExpectation(waiting_mode=True, ttl_turns=3)` |
| `reference_previous_source` | *"From that file"*, *"in the text I pasted earlier"*, *"from your last answer"* | Bind `session_file`, cached inline snippet (`last_artifact`), or `prev_assistant_answer` as `primary` |
| `mixed_external_and_local` | *"Compare @spec.md with standard HTTP/2"* | Bind `@spec.md` as `comparison_a` (`session_file`) and `HTTP/2` as `comparison_b` (`online_api`/`local_cache_section`) |

### Cancel / Pause / Override Rules
- Explicit cancel (*"never mind"*, *"cancel"*, `🛑`, `❌`): clear `pending` and confirm briefly.
- Unrelated self-contained question while `waiting_mode=True` (e.g., *"what is 12 * 8?"*): answer the question normally **without** hijacking it into the pending slot; decrement `ttl_turns` (or keep `pending` paused and mention it lightly if still fresh).
- TTL expiration (`ttl_turns == 0`): expire `pending` quietly without nagging.

---

## 5. Pillar D — Aspect-Aware RAG & Unified Section Corpus (`assistant/sources/wikipedia.py`, `assistant/storage/cache.py`, `assistant/pipeline/rag.py`)

Solve *"pros of rain"*, *"cons of solar energy"*, *"how does TCP work"*, *"examples of osmosis"* using the **same chunk/section index** across Wikipedia, user uploaded files (`session_chunks_fts`), and inline pasted text.

### Unified `RAGChunk` Schema
`(source_kind, doc_id, title, heading, line_start, line_end, section_idx, url, text, stale)`

- Reuse `chunk_document()` from [session.py](assistant/storage/session.py#L22-L38) for user files and inline text blocks.
- Add `== Heading ==` / `=== Subheading ===` local splitter for Wikipedia `explaintext=1` extracts.
- Add on-demand MediaWiki `action=parse&prop=sections` + `action=parse&prop=wikitext|text` or `section=N` fetch in [wikipedia.py](assistant/sources/wikipedia.py) when requested aspect heading is missing from the initial extract.
- Add SQLite `article_sections` + lazy `article_sections_fts` (FTS5 `porter unicode61`) inside [cache.py](assistant/storage/cache.py), **counted inside the existing 100 MB LRU cap** (evict stale section bodies before lead summaries and before `cache` entries).

### Aspect Alias Map & Retrieval Strategy
| `AspectSpec.primary` | Section Heading Aliases / Query Expansion | Sentence Budget |
|---|---|---|
| `pros` | `advantages`, `benefits`, `uses`, `applications`, `importance`, `positive effects`, `merits`, `role`, `ecological role`, `value` | 4–6 sentences |
| `cons` | `disadvantages`, `drawbacks`, `risks`, `limitations`, `hazards`, `criticism`, `negative effects`, `flooding`, `erosion`, `damage`, `challenges` | 4–6 sentences |
| `pros_and_cons` | Dual pass (`pros` + `cons`) rendered as balanced Markdown | 3–4 each |
| `mechanism` | `how it works`, `operation`, `mechanism`, `process`, `cycle`, `working`, `principles`, `formation`, `production` | 4–7 sentences |
| `examples` | `examples`, `types`, `uses`, `applications`, `notable`, `instances`, `varieties` | 3–5 sentences |
| `history` | `history`, `origin`, `etymology`, `development`, `discovery`, `timeline`, `background` | 4–6 sentences |
| `cost_scale` | `cost`, `economics`, `price`, `efficiency`, `performance`, `scale`, `capacity` | 3–5 sentences |
| `steps` | `procedure`, `steps`, `method`, `algorithm`, `instructions` | ordered steps |
| `provenance` | Read `TopicFrame.last_citations` directly (`"Where did you read that?"`) | exact refs |
| `simplify` | Re-realise `last_artifact` with shorter sentences + plain synonym hints (`wordnet_lite`) | 2–4 short sentences |
| `expand` | Pull **unread sentences** using `unread_sentence_hashes` cursor (never repeats already-shown lines) | 5–8 new sentences |

### Ranking & Fallback Chain
1. **Stage 1 (target section):** Exact/alias heading match in cached `article_sections` (or `session_chunks_fts` for local source) → BM25 + aspect keyword boost.
2. **Stage 2 (all-section expanded RAG):** If no heading matches (common for natural topics like *"rain"* → `"ecological benefits"`, `"agriculture"`, `"flooding"`), run aspect-expanded BM25 across ALL sections of the article + `TextRank` + MMR diversity + existing claim/constraint gates in [ranker.py](assistant/pipeline/ranker.py).
3. **Stage 3 (on-demand full section fetch):** If cached extract truncated the article (`exchars=8000` hit limit), fetch `action=parse&prop=sections`, match alias heading, fetch that `section=N`, cache it, and re-run Stage 1–2.
4. **Stage 4 (alternate source fallback):** Query DuckDuckGo / Semantic Scholar / Wikidata with `"<resolved_topic> <aspect_terms>"` (respecting offline/model mode and cache budgets).
5. **Stage 5 (honest abstain):** Say clearly what was checked and that no grounded passage for that aspect was found.

---

## 6. Pillar E — Emoji & Special-Symbol Semantic Layer (`assistant/nlp/symbols.py`)

Reuse `EMOJI_RE` from [texttools.py](assistant/tools/texttools.py#L21-L26) (keeping `strip_emojis` / `count_emojis` / `emoji_inventory` untouched) and extract a rich `SymbolSignals` object **before** `casefold()` / token stripping in [normalise.py](assistant/pipeline/normalise.py).

### Categories & Downstream Wiring
- **Reaction / conversational emojis:**
  - `👍`, `✅`, `👌`, `💯`, `✔️` → `confirm` / positive feedback (accept pending action or log chip approval)
  - `👎`, `❌`, `✖️` → `reject` / disagree / repair (trigger alternative strategy or ask what went wrong)
  - `❤️`, `🙏`, `😊`, `🥰` → `thanks` / appreciation
  - `😂`, `🤣`, `😄` → `humor` (joke/creative positive feedback)
  - `😡`, `😤`, `🤬` → `anger` / frustration (empathetic, concise pragmatic reply)
  - `😢`, `😭`, `😔`, `💔` → `sadness`
  - `🤔`, `🧐` → `thinking` / uncertainty / clarification cue
  - `❓`, `❔` → `question` booster (helps elliptical turns like `"Rain? ❓"`)
  - `🔥`, `⭐`, `🌟`, `👏` → `emphasis` / praise
  - `⚠️`, `🛑`, `⛔`, `🚫` → `cancel` / stop / warning (clears `waiting_mode` or marks constraint)
  - `⏳`, `⌛`, `⏱️` → `wait` cue (reinforces `deferred_wait_signal`)
  - `🙄`, `😏`, `🙃` → **sarcasm / irony marker** (fed directly into `pragmatics.py` so `"Great 😡"` or `"5 stars 🙄"` is never misread as sincere praise!)
- **Emoticons:** `:)`, `:-)`, `:D`, `;)`, `:(`, `:-(`, `:/`, `:'(`, `¯\_(ツ)_/¯`.
- **Semantic symbols & operators (never dropped before maths/units/routing):**
  - Maths & logic: `×`, `÷`, `−`, `≈`, `≤`, `≥`, `≠`, `±`, `√`, `π`, `²`, `³`, `∞`, `∀`, `∃`, `∑`, `∫` (normalized into clean canonical operators for [safe_expr.py](assistant/tools/safe_expr.py) / [maths.py](assistant/tools/maths.py) while keeping raw text intact)
  - Arrows & flow: `→`, `⇒`, `=>`, `->`, `↔` (steps, conversions, cause/effect, `"5 km → m"`)
  - Currency & units: `₹`, `$`, `€`, `£`, `¥`, `%`, `°C`, `°F`, `K`
  - Structural markers: `@file`, `#heading`, `/command`, `!` (intensity), `??` (strong confusion/question)
- **Standalone / symbol-only turns:** `"👍"` → confirm pending task or log positive feedback; `"👎"` → re-answer differently or ask clarification; `"⏳"` → enter/extend wait mode; `"?"` / `"??"` → elaborate on `last_artifact`; never fall through to `empty_input` or Wikipedia!

---

## 7. Pillar F — Bounded Re-Entrant / Back-Routing Pipeline (`assistant/pipeline/engine.py`)

Upgrade `_run_single()` from a strictly linear 9-stage pass into a **bounded state-machine loop** (`max_hops=3`, `visited_routes` guard, `deadline_ms` budget). Every back-route emits a real `TraceEvent(stage=from_stage, decision="back_route", evidence={"to": ..., "reason": ..., "hop": ...})` so the thinking panel stays fully transparent.

```mermaid
flowchart LR
    N[normalise + symbols] --> L[language]
    L --> U[understand + source_detect + discourse]
    U --> R[route]
    R --> P[plan]
    P --> E[execute]
    E --> V[verify]
    V --> RL[realise]
    RL --> F[format]

    U -- "pending fulfilled: merge TurnIR" --> U
    U -- "compound question: split sub-tasks" --> P
    E -- "tool revealed sub-questions / new aspect" --> R
    V -- "low support / missing section -> fallback strategy" --> P
    V -- "unresolved ellipsis / source mismatch" --> U
    E -- "wait_mode / missing slot" --> RL
```

### Valid Re-Entry Transitions (All Guarded)
1. **`understand → understand` (pending-task merge):** Turn 2 supplies payload (paste/file) for `PendingExpectation`; merge Turn 1's intent/aspect with Turn 2's `SourceBinding` and re-understand once.
2. **`understand/route → plan` (sub-question decomposition):** Divide a single compound message (e.g., *"Pros and cons of rain, plus convert 5 km to m"* or *"Compare @a.md and @b.md then summarize the biggest risk"*) into `SubTaskSpec` nodes sharing `TurnIR`, `attachments`, `discourse`, and live `on_trace` callbacks (fixing the current `_run_multi()` limitations).
3. **`execute → route/plan` (discovery escalation):** e.g., an inline text analysis discovers a named comparison target needing external lookup, or a math variable check discovers a referenced unit conversion.
4. **`verify → plan` (fallback replan):** When verification rejects candidates (`passed_claim_gate=False`, low BM25 overlap, or truncated section), bounce back to `plan` with the next strategy in the escalation ladder (`target section` → `all-section expanded RAG` → `parse section=N` → `DuckDuckGo/Semantic Scholar/Wikidata` → `honest abstain`).
5. **`verify → understand` (re-interpretation):** If retrieval fails because an elliptical noun or aspect alias missed, attempt one safe discourse re-resolution pass before abstaining.

### Loop-Safety Guarantees
- Hard cap: `control.max_hops = 3`.
- Duplicate guard: `(to_stage, strategy_key)` recorded in `control.visited_routes` — never repeat the same transition/strategy twice.
- Time guard: check remaining `deadline_ms` before every back-route; skip escalation if budget is nearly spent and return best grounded result or honest abstain.

---

## 8. Additional Improvements & Remaining Optimizations

### Unwired Features & Quick Wins
- **Wire the 4 existing `suggestions.py` chip handlers:**
  - `"Where did you read that?"` → format `TopicFrame.last_citations` with exact section/line provenance
  - `"Explain that more simply"` → re-realise `last_artifact` with shorter sentences + `wordnet_lite`
  - `"Explain the numbers"` → extract numbers/units/dates from `last_artifact` and explain context
  - `"Walk me through the steps"` → re-render `last_artifact` / math / procedural result as ordered steps
- **Persistent feedback log (`feedback_log` table in SQLite):** record chip clicks, `👍`/`👎`, follow-up retries, and abandoned turns locally; feed a small bounded bandit / weight-nudger over `ranker.py` (`R/N/P/V/G`) — eval-gated before changing defaults.
- **Heading-driven MMR question planner:** generate next-step chips directly from unread `TopicFrame.available_headings` (skipping `covered_sections`, `References`, `External links`, `See also` noise except as secondary related topics) with MMR diversity so chips progress naturally through a topic.
- **Offline retrieval fixture eval:** add a small cached Wikipedia/document snapshot fixture in `eval/` so `retrieval_hit_at_1` stops reading `0.0` offline and aspect RAG changes can be measured deterministically.

### Codebase & Performance Optimizations (Remaining)
- **Lazy-import `sympy`:** currently imported eagerly at [maths.py](assistant/tools/maths.py#L20) (line 20) — lazy-loading cuts startup time and `active_rss_mb` (currently `189.42 MB` vs `106.51 MB` idle).
- **Decompose oversized modules gradually (as each phase touches them):**
  - [execute.py](assistant/pipeline/execute.py) (**1617** lines) → split `execute_creative`, `execute_files`, `execute_rag`, `execute_memory`, `execute_math`
  - [maths.py](assistant/tools/maths.py) (**1014** lines) & [icse_math.py](assistant/tools/icse_math.py) (**768** lines)
  - [understand.py](assistant/pipeline/understand.py) (**785** lines)
  - [session.py](assistant/storage/session.py) (**708** lines) → extract `memory_store.py` & `file_store.py`
  - [compositions.py](assistant/nonfact/compositions.py) (**695** lines), [files.py](assistant/pipeline/files.py) (**642** lines), [realise.py](assistant/pipeline/realise.py) (**601** lines)
- **Language-layer quality:** retrain `PPM-D` / `Modified Kneser-Ney` / `PPMI+SVD` on a larger clean corpus (still keeping disk footprint compact inside the 40–60 MB budget) and keep eval-gated.
- **Termux native binaries (user-side):** rebuild `uvloop` with `CFLAGS="-O2" pip install --no-binary :all: --force-reinstall uvloop` (auto-detected by `assistant/uvloop_setup.py`) and install `pkg install python-cryptography` to resolve the local `Fernet` `SIGILL`.
- **Frontend parity & typing:** keep `web/` and `ui/` feature-aligned (note `ui/node_modules` is absent in Termux) and run `mypy` on all newly introduced typed modules (`types.py`, `symbols.py`, `source_detect.py`, `rag.py`, `memory/`).

---

## 9. Phased Execution Roadmap & Exit Gates

- [x] **P0 — Typed IR, Unified Memory, Source/Wait Detection & Chip Handlers**
  - Added `TurnIR`, `SymbolSignals`, `SourceBinding`, `AspectSpec`, `MemoryRecord`, `MemoryOp`, `PendingExpectation`, `TopicFrame`, `SubTaskSpec`, `ControlFlowState`, `DiscourseState` to [assistant/types.py](assistant/types.py)
  - Online SQLite migration in [assistant/storage/session.py](assistant/storage/session.py) (`sessions.discourse`, `memory_items`, lazy `memory_fts`, mirrored `profile`/`vars`, persist `recent_creative_keys` & `last_artifact`)
  - Implemented [assistant/pipeline/source_detect.py](assistant/pipeline/source_detect.py) & [assistant/pipeline/continuity.py](assistant/pipeline/continuity.py) covering all 8 input topologies, `waiting_mode`, cancel/override rules, and the 4 `suggestions.py` chip handlers
  - Fixed `"My city is ..."` in [assistant/pipeline/understand.py](assistant/pipeline/understand.py)
  - Added [eval/continuity_dialogue.jsonl](eval/continuity_dialogue.jsonl) (42 multi-turn dialogues) and [tests/test_continuity_p0.py](tests/test_continuity_p0.py) (7/7 passing; `route_accuracy=0.981`, `p50=1.381 ms`)
- [x] **P1 — Emoji & Special-Symbol Semantic Layer**
  - Implemented [assistant/nlp/symbols.py](assistant/nlp/symbols.py) reusing `EMOJI_RE` from [assistant/tools/texttools.py](assistant/tools/texttools.py) (emojis, emoticons, irony markers, wait/cancel cues, Unicode math/logic/arrow operators, currencies, units, `@`/`#`/`/`/`??` markers)
  - Surfaced `SymbolSignals` in [assistant/pipeline/normalise.py](assistant/pipeline/normalise.py) (preserving raw text/symbols) and wired into [assistant/pipeline/engine.py](assistant/pipeline/engine.py), [assistant/pipeline/continuity.py](assistant/pipeline/continuity.py), [assistant/nonfact/pragmatics.py](assistant/nonfact/pragmatics.py), [assistant/tools/safe_expr.py](assistant/tools/safe_expr.py), and `discourse.last_user_feedback`
  - Added [tests/test_symbols_p1.py](tests/test_symbols_p1.py) (4/4 passing)
- [x] **P2 — Bounded Re-Entrant Back-Routing Engine**
  - Refactored [assistant/pipeline/engine.py](assistant/pipeline/engine.py) into a bounded loop (`max_hops=3`, `visited_routes`, `deadline_ms`, `back_route` trace events)
  - Wired `understand → understand` (pending merge), live `_run_multi` sub-task dispatch forwarding `attachments` & `on_trace`, `verify → understand` (safe generic ellipsis retry), and `verify → plan` (aspect-expanded fallback guarded against weather hijacking)
  - Added [tests/test_backroute_p2.py](tests/test_backroute_p2.py) (4/4 passing)
- [x] **P3 — Section-Aware Aspect RAG & Unified Corpus**
  - Added `== Heading ==` splitter + on-demand `action=parse&prop=sections` & `section=N` in [assistant/sources/wikipedia.py](assistant/sources/wikipedia.py)
  - Added `article_sections` + lazy `article_sections_fts` inside the 100 MB LRU cap in [assistant/storage/cache.py](assistant/storage/cache.py) (evicts section bodies before lead summaries)
  - Implemented [assistant/pipeline/rag.py](assistant/pipeline/rag.py) with `RAGChunk`, aspect alias map (`pros`/`cons`/`pros_and_cons`/`mechanism`/`examples`/`history`/`cost_scale`/`expand`), lexical MMR, unread-sentence cursor, and multi-stage fallback chain wired into [assistant/pipeline/engine.py](assistant/pipeline/engine.py) & [assistant/pipeline/continuity.py](assistant/pipeline/continuity.py)
  - Added [tests/test_aspect_rag_p3.py](tests/test_aspect_rag_p3.py) (5/5 passing; `"pros of rain"` / `"and its disadvantages?"` / `"how does it work?"` verified offline without weather hijacking)
- [x] **P4 — Heading-Driven Question Planner, Feedback Log & Optimizations**
  - Upgraded [assistant/pipeline/suggestions.py](assistant/pipeline/suggestions.py) to MMR-diverse heading-driven follow-ups skipping covered and noise sections
  - Added bounded `feedback_log` table (last 2,000 rows) + `feedback_summary()` in [assistant/storage/cache.py](assistant/storage/cache.py) and eval-gated bounded `suggest_tuned_weights()` in [assistant/pipeline/ranker.py](assistant/pipeline/ranker.py); wired emoji feedback & chip-click logging in [assistant/pipeline/engine.py](assistant/pipeline/engine.py)
  - Added [eval/retrieval_fixture.json](eval/retrieval_fixture.json) + `--fixture` flag in [eval/run_eval.py](eval/run_eval.py) (`retrieval_hit_at_1=0.1846` on 12/12 seeded factoids, `fact_exact_match=0.2154`, `route_accuracy=1.0`, `p50=1.992 ms`)
  - Lazy-imported `sympy` in [assistant/pipeline/execute.py](assistant/pipeline/execute.py) and [assistant/mcp.py](assistant/mcp.py) (`idle_rss_mb`: **`108.03 MB → 73.39 MB`**, `-32%`)
  - Added [tests/test_p4_planner_feedback.py](tests/test_p4_planner_feedback.py) (3/3 passing)
  - *Follow-up backlog:* gradually decompose oversized modules (`execute.py`, `session.py`, `maths.py`) and retrain language models on a larger clean corpus

### Acceptance Targets
- **No regressions:** `route_accuracy >= 0.98`, `language_accuracy >= 0.94`, `incorrect_english_rate == 0.0`, `icse_class3_maths == 79/79`, existing creative quality invariants (`repeated_sentences == 0`).
- **Continuity eval (`eval/continuity_dialogue.jsonl`):** `>= 90%` pass across ellipsis resolution, `waiting_mode` (zero spurious API calls), ask-first/supply-later binding, file-first/ask-later binding, memory correction/forgetting, emoji feedback/irony, and aspect-specific `pros`/`cons`/`mechanism` hits.
- **Resource budgets:** idle RSS ~105–120 MB, active RSS well under 300 MB (improved after lazy `sympy`), SQLite cache `<= 100 MB`, `p50` latency under 5 ms for local/cached/wait/symbol turns.
