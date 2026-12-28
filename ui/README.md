# Aira

A **frontend-only, offline-capable assistant** that runs entirely in your browser. No backend, no accounts, no telemetry — state, files, tools and the reasoning engine all live locally (IndexedDB).

> Previously called **Talvaar / Tvaarbot** (तलवार = sword). The name changed; the storage
> identifiers deliberately did not — see `config/app.config.json`'s `frozen` block.

![TypeScript](https://img.shields.io/badge/TypeScript-ESM-blue) ![PWA](https://img.shields.io/badge/PWA-offline--ready-violet) ![License](https://img.shields.io/badge/license-MIT-green)

## What it does

- **Zero-training rule engine** — regex + naive-Bayes + fuzzy routing over a curated example set. No neural model, no network calls for answers.
- **Word-problem solver** — natural-language arithmetic with a structured semantic representation (*"I have 7 books and buy 4 more"* → `{operation: addition, quantities: [7, 8], unknown: total}`), cross-validated answers, and one focused clarification when input is genuinely ambiguous.
- **Inline branches** — regenerating an answer or editing a message creates an alternate path *inside the same chat*. Originals and their futures are always preserved; switch alternatives with the ‹ n/m › control. Whole-chat branching (new sidebar chat) remains a separate feature.
- **@file references** — type `@` in the composer to pick any uploaded file; the engine scopes answers to it.
- **@»message references** — every message has a refer button; references render as boxed chips and feed the referenced content back into the engine's context.
- **Local tools** — calculator with steps, hashing (SHA family), AES-256-GCM, TOTP, zip/unzip, CSV stats, unit conversion, chemistry (molar mass, teachable elements), grammar analysis, sentiment, find & replace, downloadable file generation.
- **Teachable** — `learn:` / `remember:` with verification, stored separately from chat state.
- **API-first core** — every operation is named in one versioned contract (`app.info`, `tools.list`, `tools.call`, `chats.*`, `files.*`, `memory.list`, `settings.*`). The UI speaks only that contract; the built-in **LocalBackend** answers in-process and offline, and pointing Settings → *API base* at a server swaps the whole UI onto a real backend with no code change.
- **Tool registry** — every capability (commands *and* engine skills) is declared once with parameters, required runtime capabilities and an unlock level. The `/` popup, the Help catalogue and the command palette all read from it, so they can't drift apart.
- **Command palette** — `Ctrl/⌘ + K` to jump to a chat, run a tool, reference a file, or open a panel.
- **Chat mutations are API calls** — `chat.send`, `chat.edit`, `chat.branch`, `chat.branchChat`, `chat.regenerate` and `chat.delete` all go through the contract, so the composer and the message menus are backend-agnostic.
- **Plugins, not fallbacks** — optional libraries are declared once in a registry, loaded lazily on first need, individually switchable, and the app degrades to a built-in equivalent when one is off or unreachable.
- **Presets** — a first-run wizard offers Minimal / Balanced / Power / Work-Research setups (libraries, engine tuning, upload limits, tool visibility, drafts), re-appliable any time from Settings.
- **Profiles** — separate, isolated identities with their own photo, bio, workspaces, chats, files and settings. Optional **password lock that really encrypts the profile at rest** (PBKDF2-SHA256 ×150k → AES-256-GCM), optional **TOTP 2FA**, optional biometric gate, and an idle auto-lock.
- **Workspaces & projects** — a profile holds many workspaces; each workspace holds projects. Knowledge, memory and instructions live at the scope they belong to, and the sidebar filters to the active one.
- **Memory manager** — every remembered item with its provenance (shared / workspace / project / this chat), add, edit, delete, export. Workspace groups can opt in to sharing memory across their members.
- **Four plugin families behind two shelves.** *App customisation* covers **themes**, **interface languages**, **accessibility** and the **libraries** the app runs on; *Tool plugins* covers the MCP-style capability packs. All four share one manifest shape, one install/permission model and one tiered loader — only the `kind` differs. A theme is a plugin that hands over a palette; a language is a plugin that hands over a string table.
- **The service worker's cache is the plugin store.** Payloads are fetched once, verified against an SRI hash, then kept in memory, CacheStorage and IndexedDB — so the app degrades tier by tier (private browsing and `file://` included) instead of failing.
- **A first run that talks.** A new install opens with a chatty, animated welcome: it greets you, takes your name, offers a preconfigured setup, and lands you in a chat where it greets you by name. A **guided tour** then spotlights the menu, profile, workspaces, settings, composer and palette — and makes you actually click things rather than just read. Skippable, and re-runnable from the menu or the palette. A new *profile* gets the setup picker plus the tour.
- **Two plugin families, kept apart.** *App plugins* are the libraries the app itself runs on — they autoload when enabled and fall back to built-in equivalents when switched off. *Tool plugins* are MCP-style capability packs installed from a catalog, with **each function individually allow/deny-able**. They live in separate Settings sections.
- **Keyless web tools** — Wikipedia, Wiktionary, DuckDuckGo, Open-Meteo, World Bank, ExchangeRate, OpenAlex, Open Library, Sunrise-Sunset and PyPI, all browser-side with no API keys. A **runtime health check**, per-provider budgets, 429 cooldowns, TTL caching, 5-second aborts and a local fallback, all funnelled through one network layer.
- **Retrieval you can dial.** `tools.call` takes a `retrieval` block — `mode: snippet|full`, `topK`, `maxChars`, `synthesize` — and the result carries `output`, `passages`, `raw` and `meta` together, so a future model attached through the API base can ask for the whole payload instead of a pre-pruned paragraph.
- **Settings is a page, not a modal** — it takes over the whole viewport with its own header and menu: Profile, Workspaces, Projects, Memory, Instructions, Tools & libraries, Appearance, Language, Data, Backend, About.
- **Themes** — dark, light, or match-system, applied through CSS custom properties and remembered.
- **i18n-ready** — every string goes through `t()`; English ships today and a new language is one string table, not a code change.
- **Voice** — dictate into the composer and read answers aloud via the browser Speech APIs, shown only where the browser supports them.
- **PWA** — installable, service-worker cached (app shell + plugin payloads), works offline once visited.
- **PWA** — installable, service-worker cached (app shell + CDN libs), works offline once visited.

## Quick start

```bash
npm install
npm run dev        # → http://localhost:5173 (live rebuild)
```

```bash
npm run build      # → dist/: index.html + hashed assets + per-plugin bundles + sw.js + integrity.json
npm test           # 490+ checks across eleven suites, against the built artifacts
npm run serve      # python3 -m http.server on dist/ — the closest thing to production
```

**Aira needs HTTP.** Serving `dist/` from any static host is the supported deployment — the
service worker, the PWA, the CacheStorage tier and the plugin loader all require a real origin.
`dist/aira-standalone.html` is the same app in one file, useful for sharing and for reading the
source end to end; it is not a `file://` target, because plugins and the worker need HTTP.

### Build for a subpath

One value drives every path in the build — the HTML links, the PWA manifest's `start_url`, `scope`
and icons, the service-worker registration, its precache list and fallbacks, and the plugin URLs.

```bash
npm run build                  # root:   https://example.com/
BASE=/my-repo npm run build    # subpath: https://user.github.io/my-repo/
```

`deploy.yml` derives that value from the repository name and leaves it empty for a
`<user>.github.io` page, so a project page and a root site both work from one setting.

## Project layout

```
src/
  main.ts              boot + event wiring + SW registration
  state.ts             shared state, persistence, mutable-flag setters
  chat.ts              chat CRUD, whole-chat branching
  graph.ts             conversation graph: paths, permissions, inline branches, message refs
  devtools.ts          AIRA debug namespace (console + test harness)
  lib/                 utils, icons, storage (IndexedDB w/ memory fallback), markdown+sanitizer, drafts
  engine/              analyze, skills, orchestrator, word-problem solver
  tools/               crypto, math evaluator, zip, command dispatch
  api/                 contract, tool registry, LocalBackend, client (remote-backend swap)
  api/handlers/        one small module per API domain — local.ts is only a dispatcher
  plugins/             APP plugins: the library registry (markdown, math, POS, highlight, speech)
  plugins/catalogs/    the app-customisation catalog (themes, languages, accessibility, libraries)
  plugins/tools/       TOOL plugins: catalog, install state, per-function permissions
  plugins/loader.ts    the tiered loader: memory → CacheStorage → IndexedDB → network
  net/                 the only fetch path — consent, cache, budgets, cooldowns, timeouts
  rag/                 structural chunking + a compact BM25 ranker
  ui/                  render, composer, mention-popup (@ and /), editing, details, overlays, hints, help, palette, voice, account, settings (full page)
  app/                 settings/export/import, files, chatops, presets, profiles, workspaces, memory, auth, scope, theme, i18n
  styles.css
tests/                 engine suites + full-DOM branch matrix (jsdom)
public/                manifest, service worker, icon set
build.mjs              the whole build: rolldown (JS/TS) + lightningcss (CSS)
scripts/build.sh       build wrapper (lifts the virtual-memory limit rolldown needs)
scripts/verify-build.mjs  post-build checks: hashes, integrity attributes, subpath consistency
.github/workflows/     ci.yml (build + test) and deploy.yml (build + publish to Pages)
agent.md               working notes: repo map, invariants, commands, known traps
```

## Build, integrity and plugins

The build is one file (`build.mjs`) and does five things:

1. **Bundles the app** with rolldown (Oxc transform + minifier) — the ESM app for deployment, an
   IIFE copy for the single-file build, and a CJS harness for the engine tests.
2. **Bundles each optional library separately** into `plugins/<name>.js` — markdown, sanitize,
   highlight, math, pos. One file each, so the "backend" stays divisible: a plugin can be swapped
   or replaced without rebuilding the app, and the core bundle never absorbs it.
3. **Minifies the stylesheet** with lightningcss (rolldown does not handle CSS).
4. **Hashes every emitted file** with sha256, sha384 *and* sha512, writes `integrity.json`, and
   injects the full `integrity` attribute into the HTML tags. The browser enforces those hashes
   natively; the runtime plugin loader reads the same manifest and passes the attribute when it
   injects a plugin script. A tampered payload is refused by the engine, not by our code.
5. **Generates the service worker's precache list and version** from what was actually emitted.

Nothing in that list is hand-maintained, and `scripts/verify-build.mjs` re-checks all of it in CI —
including that a subpath build contains no stray root-absolute paths.

## Testing

**642 checks across 16 files, on Vitest**, in two projects: `engine` (Node, importing `src/`
directly) and `ui` (jsdom, booting the built artifact). Coverage includes the engine regressions, the
word-problem solver, a full-DOM branch/permission/@-reference matrix, the API contract with a mock
remote backend proving the swap, profile/workspace/memory scoping, a complete password-lock round
trip, the Settings page, the network layer (consent/cache/429/timeout/credentials), the plugin
systems, the worker pool, and validation enforcement.

`npm test` exercises the same artifacts you ship. Three further proofs run in **real Chromium**,
because jsdom cannot give them: `npm run test:browser` (SRI refusing a tampered plugin, a subpath
deploy, and heavy work leaving the main thread), `npm run test:pwa` (the onboarding guard, the
Workbox worker, and the app booting with the network off), and `npm run check` (integrity manifest +
HTML validation).

**Typing status:** the source is valid TypeScript and fully typed-checking is in progress (`npx tsc --noEmit` currently reports ~100 advisory errors from the auto-split; the build and tests are authoritative). `npm run typecheck` is informational.

## Changelog

**v1.25 — Phases H, I and J: the tour, app messages, and the device**

- **The tour now owns the app while it runs.** Everything except the step's target is inert,
  so you can look around but not wander into a state the tour does not expect. It opens any
  panel a step needs and closes it again on the way out, measures only after layout has
  settled (which is why the highlight used to land in the wrong place), re-measures on
  resize and rotation, and skips a step whose target is not on screen rather than drawing a
  ring around nothing.
- **One place for app-level messages** — an available update, the install offer, and the
  first-visit suggestions — each with an × that dismisses it for good and a "Show more"
  that reveals the detail.
- **The no-JS notice cannot flicker**: it is in the HTML by default and hidden by an inline
  script that runs before the first paint.
- **Skipping setup names the profile Guest.**
- **Orientation is a real layout**, not a manifest hint the OS ignores: auto follows the
  device and rotates with it, and landscape makes the sidebar permanent instead of a drawer.
- **Shortcuts are a registry** — rebindable, with conflicts refused rather than silently
  stolen, and every one has a clickable button so it exists on a phone too.

**v1.24 — Phase G: the security model**

- **The password is the only thing that decrypts, and verification *is* decryption.** The
  stored verifier is gone: it was something an attacker could test guesses against offline,
  and a second place the password could disagree with the data. Now the AES-GCM tag decides,
  and a wrong password leaves nothing readable in storage. Older profiles still open — same
  salt, same KDF, same key.
- **Two-factor is a second STEP, not a second secret.** It lives inside the encrypted
  document, so anyone who knows the password can bypass it. The app says so rather than
  implying more.
- **The app generates the secret**, with a QR code and a reveal-key button in its own prompt.
  Recovery codes come from there, behind "other method" — single-use, hashed inside the
  document, shown once.
- **Biometric can no longer unlock.** WebAuthn returns no key material, so it never could
  decrypt — and a profile that opened on presence alone was not protected by anything. It now
  does one thing: skips the one-time code. The password is still required.
- **Password, two-factor and biometrics moved to Account**, which asks for your password again
  before it shows anything. Being in an unlocked session is not enough.
- **Fixed a real bug: locking then saving wrote the profile in PLAINTEXT.** Locking cleared the
  save transform, and a cleared transform means "write it as it is". It now installs a guard
  that skips writes entirely.

**v1.23 — Phase F: plugins, marketplace, and online-only**

- **"Tool plugins" is now just "Plugins."** Themes and languages are plugins underneath but are
  never called that on screen. Components stays its own shelf.
- **A pack that needs a connection declares it** (`requiresOnline`), rather than the app guessing
  from a request that happened to fail.
- **Offline, those packs and tools stay visible and are disabled with a plain reason** — "needs a
  connection". Hiding them would read as the assistant being broken rather than your device being
  offline. Local tools keep working, and nothing needs the network to do so.
- **The engine doesn't reach for the web offline.** It skips the attempt and says it is answering
  from local knowledge, instead of failing slowly and looking like a bug.
- **The marketplace search actually finds things.** It previously searched only a pack's own text,
  so looking for the tool you wanted — weather, wikipedia — found nothing even though the card
  listed it. It now searches the functions a pack provides, its tags and its category.
- **The category counts describe your search.** They used to show whole-catalog totals next to a
  filtered list, which is just wrong.

**v1.22 — Phase E: language packs**

- **A pack replaces the string table wholesale** — one swap, not a per-key fallback chain
  walked on every lookup. English is consulted only for a string a pack is missing.
- **A missing string is reported, not silent.** The Language pane lists the keys that fell back
  to English, with counts — a half-translated pack otherwise shows English in the places nobody
  looks and reads as finished.
- **Packs are versioned with the app.** The URL carries the app version, so there is no separate
  pack manifest and no version to reconcile. The trade: a pack cannot update on its own.
- **A pack that is not here asks to be downloaded** rather than half-applying the choice, and an
  unpublished pack says so instead of failing quietly.
- **Hindi ships as a starter pack** — navigation, settings and the common actions — with its
  coverage shown honestly. Tamil remains unpublished, which is the state the honest path is for.
- **Static text in the page is translated too.** The sidebar button, search placeholder and
  composer text are hardcoded HTML that never passed through the string table; they are now
  marked and repainted on every language change.

**v1.21 — Phase D: the component lifecycle**

- **One lifecycle for components, themes and locales**: install, enable, disable, delete and
  per-item auto-update.
- **Disable and delete are different things.** Disable keeps the payload and stops the usage;
  delete reclaims the space. Delete is the only irreversible action here, so it reports what it
  actually freed — and an item that is part of the build says there was no separate payload to
  reclaim rather than pretending otherwise.
- **A deleted component is not quietly re-enabled.** Its payload is gone, so loading it would
  fail; it must be reinstalled, and the card offers Install as the way back.
- **A disabled item always shows Enable on its own card** — never only from a menu somewhere
  else.
- **"Update" tells the truth.** A bundled item cannot update on its own, so there is no button
  to press — the row says updates arrive with the app. Auto-update is offered per item and is
  honest that it does nothing until a remote catalog exists.
- **Syntax highlighting lives in Components**, which is where it belongs — and the dead
  "app customisation" pane left over from the Settings regroup is gone.

**v1.20 — Phase C: accessibility, split the way it should be**

- **The core preferences need nothing installed** — motion, contrast, link treatment, text
  emphasis and colour-vision modes, all plain CSS and attributes on `<html>`. The OS-level ones
  (`prefers-reduced-motion`, `prefers-contrast`) are honoured *by the stylesheet*, so they apply
  before the first paint, with no script involved.
- **Colour-vision modes remap the colours that carry meaning**, rather than filtering the whole
  interface. A full-document filter is expensive and fights a custom theme; the hues that matter are
  success, warning and danger, and those move to an Okabe-Ito set that stays distinguishable.
- **The accessibility component adds the screen-reader layer**: replies are announced once, the
  conversation and chat list are labelled, and focus stays where you put it.
- **The subtle part, and the one worth knowing**: the message list is rebuilt on every render, so a
  live region on it would read the *whole conversation* aloud every time anything re-rendered. The
  list is explicitly `aria-live="off"` and announcements go through a separate hidden region — one
  sentence per real event, and silence on a re-render.
- **`forced-colors` yields to the system** instead of fighting it: backgrounds collapse to `Canvas`
  there, so the palette switches to system colours, borders are re-stated, and photos opt out.
- **A "what is being applied" report** says what is in force *and where it came from* — the system,
  or you.
- **Fixed a duplicated reduced-motion rule** in the stylesheet that silently made "more animated"
  do nothing, and a flaky test caused by a fixed sleep waiting on a PBKDF2 unlock.

**v1.19 — an audit of the app layer: performance, bugs, UI**

Not the engine or the tool plugins — the app and its own components.

- **The chat search no longer re-lowercases the world on every keystroke.** It was
  scanning every message of every chat for a query usually one or two characters long.
  The text is now lowercased once per chat and kept until that chat changes — and an
  empty search does no work at all.
- **Attachment object URLs are reused across renders.** They were being created fresh
  every render and revoked at the top of the next one, which was churn and made images
  and video visibly flash. They are now created once and released when the attachment
  leaves the screen.
- **Two rapid Enters can no longer send twice.** The guard was `generating`, which is
  only set several awaits into the reply — too late to close the window. A flag set
  before the first await does. The test fails without the fix.
- **Backup import can no longer lose your data.** It cleared storage before writing, so
  one bad entry part-way through left you with neither the old data nor the new. Every
  file is now decoded first; nothing is cleared until the whole payload is good.
- **Keyboard focus is visible.** There was no focus indicator on buttons or links at all.
- **Icon-only buttons have accessible names** — copy, refer, read aloud and regenerate
  had only `title`, which is not an accessible name.

**v1.18 — Phase B: the palette system**

- **Custom themes.** Colours only, so a theme is a small JSON file that means the same thing
  anywhere. Create one, watch it apply to the real interface as you edit, export it, import it back.
- **A contrast guard that checks pairs, not colours.** A palette is a set of relationships:
  `--text` only means anything against `--surface`. Body-text pairs below 4.5:1 **block the save**
  and name the failing pair; everything else **warns** and is your call. All five shipped palettes
  pass or warn — none is blocked, which is the sanity check that the guard is not just strict.
- **Two independent selections.** The interface theme and the code palette are separate choices —
  read in Paper, write code in One Dark. The code palette is only offered while the highlighting
  component is installed, because without it a palette for code would be a setting that does nothing.
- **Display preferences are not part of a theme.** Motion, link treatment and contrast level sit
  beside a palette and travel separately: exporting a theme cannot carry someone's reduced-motion
  setting, and importing one cannot overwrite it.

**v1.17 — the identity is Aira everywhere, and two long-standing gaps close**

- **Every identifier is Aira**: `aira-db`, `aira-backup`, `AIRA` (the debug namespace), the `aira:`
  storage prefix, `aira-standalone.html`, the package name. **No migration path** — there is no
  pre-Aira data worth carrying, and the project is deliberately **forward** compatible rather than
  backward compatible: readers tolerate missing fields, so a future addition needs no migration pass.
- **`plugins/app-shell.ts` was carrying obsolete concepts** — a `swTemplate` option pointing at a
  `templates/sw.js` that no longer exists, a cache-version hash computed and then discarded, and a
  header comment claiming it generated the manifest and worker (vite-plugin-pwa does both). It is now
  what it actually is: a build report.
- **System is the default theme.** Following the OS is what you get with no expressed preference;
  `dark` is still an explicit choice. The subtlety: `system` must pin *no* palette, or the pinned
  palette decides the mode and the OS preference can never show through.
- **Deleting data asks for the password, and deletes only what it says.** More than one profile →
  it removes *that* profile. The last profile → there is nothing left to protect, so it wipes
  everything. Either way a locked profile needs its password first, because a profile you cannot open
  should not be one you can destroy.
- **Storage is now a real pane**: usage against quota, the profiles on the device and their lock state.

**v1.15 — Phase 7: the toolchain finishes, and `build.mjs` is gone**

- **`build.mjs` is deleted.** It survived Phase 2 as `build:legacy` for one release, as planned, and
  is no longer needed — Vite has carried the build across four phases.
- **Icons are generated, not hand-made**: one 512×512 `public/icons/logo.svg` produces the whole set
  (favicons, PWA icons, maskable, Apple touch) via `@vite-pwa/assets-generator` + sharp.
  `npm run icons` regenerates it. The icon directory went from 13 hand-made files to 10 derived ones.
- **`html-validate` runs in the pipeline** (`npm run lint:html`, and inside `npm run check`), against
  the **composed** output. It immediately found a real bug: the integrity plugin was writing
  `integrity` onto icon and manifest links, where SRI does not apply.
- **Markup fixes it also found**: every `<button>` now carries an explicit `type="button"` (so none
  can accidentally submit a form), boolean attributes are bare in the source, and the DOCTYPE is
  uppercase.
- **The rename finished**: the last user-visible "Talvaar" strings — including the SVG `aria-label`s
  a screen reader reads — are now Aira.

**v1.14 — validation enforces: repair or quarantine, and catalogs checked at build time**

- **`enforce` is now the default validation mode.** A storage read that finds a broken document
  **repairs** what is merely missing (a title, a timestamp, an id) and **quarantines** what is
  unrecognisable — keeping a copy under `quarantine/<profileId>`. The rule it is built around: a read
  must always produce something usable, because a read that throws takes the app down on boot.
- **Two invariants hold and are tested**: an AI message is never deleted (a message missing its id is
  *given* one, not dropped), and a reader never rewrites storage (the fix is in memory).
- **`report` mode remains available** — it is the right mode when investigating, and the property it
  established in Phase 0 (validation cannot corrupt) still holds.
- **Catalog validation moved to build time** (`npm run validate`, run first inside `npm run build`): a
  malformed catalog entry now fails the build instead of shipping as a missing tool. Cross-entry rules
  catch duplicate ids, unknown categories, a provided function with no tool name, and a theme with no
  palette.
- `repairStats()` is surfaced in the Developer pane — silent repair is indistinguishable from silent
  data loss unless you can see it.

**v1.13 — a bounded worker pool, and heavy work leaves the main thread**

- **`src/workers/pool.ts`**: a bounded pool of **reused** workers. Three rules — never reuse a worker
  that overran (terminate and replace instead), keep the pool bounded to
  `min(hardwareConcurrency, 4)`, and **degrade the call, never the app**: a task that times out or
  throws returns `{ ok: false, degraded: true, reason }` and the work runs inline instead.
- **`runOffThread()` never rejects and never throws**, which is what makes it safe in a user-facing
  path. `workerStats()` is surfaced in the Developer pane.
- **Word-problem solving now runs off the main thread** (the heaviest pure computation in the
  engine), with the sync path always available as the fallback. The trace records which was used.
- **`spawn` is injected**, so the pool's real queueing, timeout, termination and replacement logic is
  tested with a fake — jsdom has no `Worker`. **604 checks** now, plus a real-Chromium proof that the
  work genuinely leaves the main thread.
- **Fixed a bug the test found**: `terminateAll()` drained the queue but left *in-flight* tasks
  pending forever, because terminating a worker mid-call never settles its promise.

**v1.12 — Vitest, and the test scaffolding is gone**

- **The suite runs on Vitest**, in two projects: `engine` (Node, importing `src/` directly) and `ui`
  (jsdom, booting the built artifact). **579 checks across 14 files — exact parity** with the suites
  it replaced.
- **Deleted**: `run-all.mjs`, the CJS harness bundle, the HTML-scraping `extract.cjs`, and the
  harness build step. The engine tests no longer need a pre-built bundle — a setup file supplies the
  browser globals and they import the source.
- **Failures are collected, not thrown** (`tests/helpers/ok.ts`): every check runs and the whole list
  is reported, which is far more useful than aborting on the first one. Each file also logs its check
  count, so a suite that silently stopped asserting is visible.
- `npm run test:engine` / `test:ui` to run one project, `npm run coverage` for a report.

**v1.11 — Workbox, the PWA prompts, and every permission in one place**

- **The service worker is Workbox** (`injectManifest`), so the precache list is generated from the
  build instead of hand-maintained. App rules stay as code: the API is never cached, plugin payloads
  are cache-first, navigations fall back to the shell.
- **Update and install prompts**, with `registerType: 'prompt'` so a new version waits for you
  rather than taking over mid-sentence.
- **The first-visit guard**: both prompts stay suppressed until onboarding is dismissed. A "reload
  for a new version?" bar over the welcome is the worst possible first impression — there is a
  regression test.
- **A permission registry** (`src/app/permissions.ts`): notifications, persistent storage,
  microphone and clipboard, each stating what it is for and when it is asked for. **Nothing is
  requested at boot** — the permission is asked for at the point of use, or because you switched the
  setting on. Notifications are additionally suppressed while you are looking at the tab.
- **New Settings → Permissions** section: the notification switches, and a read-only table of what
  the app may ask for, with its live state.
- **Fixed two integration bugs**: `sw.js` was missing from the integrity manifest (integrity ran
  before Workbox wrote it), and the single-file build broke on Vite's virtual module.

**v1.10 — the production build moves to Vite**

- **Vite 8 is the build and the dev server.** It depends on rolldown and lightningcss directly, so
  this consolidated the engines already in use rather than replacing them. The dev server is up in
  ~900 ms with HMR.
- **`index.html` is a 14-line shell of seven PostHTML partials**, composed with `<include>` two
  levels deep, behind one replaceable `plugins/html.ts`.
- **All HTML editing is on the PostHTML AST** (`plugins/html-ast.mjs`) — integrity attributes, base
  rewriting and the single-file inlining are node operations, not string surgery.
- **The build is four small plugins**: library bundles, HTML, app shell, integrity.
- **Fixed three real bugs found by the swap**: plugin bundles were emitted as ESM and failed in a
  classic script tag; integrity was hashed from `chunk.code` and did not match the bytes on disk; and
  the single-file build inlined the JS before the CSS, causing a flash of unstyled content.
- **Two flaky tests made deterministic** — they waited a fixed 40/150 ms for async work; they now poll.
- `esbuild` and the hand-rolled dev server are gone. `build.mjs` survives as `npm run build:legacy`
  for one release so the swap stays reversible.

**v1.9 — one config, the rename to Aira, and report-only validation**

- `config/app.config.json` is the single source of identity, version and deployment; the manifest is
  generated from it and the version is no longer written twice. The rename to **Aira** touched ~20
  display strings while every storage identifier stayed frozen.
- `src/schema/` holds valibot shapes wired into the profile-document read in **report-only** mode:
  a corrupt record is counted and logged but returned byte-identical.

**v1.8 — rolldown build, per-plugin bundles, integrity everywhere, and one base path**

- **The build moved to rolldown** (Oxc transform + minifier) with lightningcss for CSS. The app
  bundle went from 344 KB to **165 KB** minified, and `build.mjs` is a single readable file that
  cleans `dist/` first, so superseded hashes no longer accumulate.
- **Each optional library is now its own bundled file** under `/plugins/`, replacing the CDN
  fetches — so the app works fully offline and every payload is first-party.
- **Subresource Integrity everywhere.** Every emitted file is hashed with sha256, sha384 and
  sha512; the HTML carries the full `integrity` attribute and `integrity.json` feeds the runtime
  plugin loader. The browser enforces it.
- **One `BASE` configuration** drives the HTML, the PWA manifest, the service-worker scope,
  precache list and fallbacks, the icons and the plugin URLs — so the same build works at the site
  root and under `/repo/` on GitHub Pages. `deploy.yml` sets it automatically.
- **CI and CD**: `ci.yml` builds both root and subpath, runs the suite and verifies the build;
  `deploy.yml` publishes `dist/` to GitHub Pages.
- **Semantic HTML and SEO**: `header`/`main`/`nav`/`section`/`footer`/`aside` instead of div soup,
  plus keywords, description and favicon.
- **Developer log filtering** — by level, and with user-chosen ignore rules so a noisy success
  line can be silenced without turning logging off.
- **Fixed**: the sidebar's profile, workspace and project chips did nothing on tap — the click
  that opened the menu also reached the document listener that closed it.
- **Fixed**: the service worker's precache list was not base-aware, and one bad URL made
  `caches.addAll` reject atomically — leaving an empty cache on every subpath deploy.
- **rolldown caught three real bugs esbuild had been silently tolerating**: a type and a class
  sharing a name, a duplicated import, and an import of an export that did not exist.
- **`agent.md`** added: repo map, invariants, commands and the traps worth knowing.

**v1.7 — scalable backend, four plugin families, and a real first-run**

- **Backend restructured.** `api/local.ts` went from 328 lines of mixed handlers to a ~40-line dispatcher; every method now lives in `api/handlers/<domain>.ts` (app, tools, chat, scopes, memory, settings, plugins, dev). Adding a method means editing one small file. Settings panes were split the same way.
- **Developer logging**, off by default: a Settings → Developer pane with the log, a toggle, copy/clear, and the plugin storage-tier report. Redaction is structural — method names, error codes and timings only, sensitive keys dropped, strings truncated — so a log is safe to paste.
- **Themes and languages are plugins**, in the app-customisation catalog alongside accessibility (an intentionally empty slot) and the app's libraries. Choosing a theme injects its palette; choosing a language swaps its string table.
- **Marketplace split into two shelves** — *App customisation* and *Tool plugins* — each with its own catalog, and both driven by the same install / enable / per-function-permission model.
- **One tiered loader for every plugin family**: memory → CacheStorage → IndexedDB → network, with SRI verification and a Blob-URL module mount (never `eval`).
- **Onboarding**: the chatty welcome (name → setup → greeting chat) and a guided tour that requires real clicks, is skippable, and can be re-run from the menu or the palette.
- **Docs/media tools skipped** for now, and one implementation per capability — the Documents and Media categories remain, empty, so the taxonomy is ready when the engine is.
- **Fixed**: the setup choice made during onboarding was applied to the *previous* profile, so the welcome returned on the next launch. It is now applied at boot, against the profile it belongs to.

**v1.6 — bug fixes, the plugin split, and the first working web tools**

- **Fixed: dialogs opened from Settings were invisible.** The Settings page sat at z-index 150 while every dialog sat at 60, so anything it opened rendered *beneath* it — alive but unclickable until you closed Settings. There is now one named z-index scale and the ordering is asserted by a test.
- **Fixed: a biometric lock was a one-click bypass.** `unlock()` only verified in the password branch, so a biometric-only profile opened with no WebAuthn assertion at all. It now refuses, the lock screen only offers methods that actually verify, `checkPassword` fails closed when no verifier is enrolled, and the idle watcher always runs and *extends* on activity instead of locking you out mid-work.
- **Biometrics are now an additional factor**: enrolment requires a password *and* 2FA, and ten **one-time recovery codes** are minted when a password is set, shown once, stored hashed, and consumed on use.
- **Plugin system split into two families**, separate in Settings: **App plugins** (autoloaded libraries, disable-able) and **Tool plugins** (a catalog-driven marketplace with categories — including empty ones — search, install/uninstall and per-function permissions).
- **Network layer + keyless web tools**, with a first-use consent prompt, an execution trace on every answer, and source links.

**v1.5 — Settings as a page, themes, i18n, accessibility, performance**

- **Settings is now a full page.** It covers the viewport with its own header and left-hand menu of eleven sections — Profile, Workspaces, Projects, Memory, Instructions, Tools & libraries, Appearance, Language, Data, Backend, About — so nothing behind it competes for attention. Everything that used to be a one-off modal (profile editor, memory manager, library toggles) is a section now, and the old entry points deep-link into the right one.
- **Themes** (`src/app/theme.ts`): dark / light / match-system, written to `<html data-theme>` and driven entirely by CSS custom properties, with a light palette that covers the previously hard-coded surfaces.
- **i18n** (`src/app/i18n.ts`): all Settings strings and the main UI chrome go through `t()`; a missing key returns the key itself, so a half-translated build is visibly incomplete rather than silently wrong.
- **Accessibility**: overlays carry `dialog`/`aria-modal` semantics, Tab is trapped inside them, focus is moved in and restored on close, and toasts are announced through a polite live region.
- **Performance**: the active conversation path is memoised against a mutation epoch, so repeated reads (render, details, chat list) are cheap and can never be stale.

**v1.4 — profiles, workspaces, projects and locks**

- **Profiles** (`src/app/profiles.ts`): a registry of identities, each stored as its own document under `state/<id>`. A pre-profiles document is adopted by the default profile — read-time, never rewritten. Switching or locking reloads, so there is exactly one initialisation path.
- **A password lock encrypts the profile at rest.** Choosing a password enrolls a PBKDF2 verifier *and* adopts the password for the session, so the very next save is ciphertext — no re-unlock needed. A verifier also rejects a wrong password on a profile whose document is not yet encrypted.
- **Biometric is honest about what it is**: WebAuthn proves presence, it does not hand over key material, so a biometric-only lock gates the profile without encrypting it — and the editor says so.
- **Workspaces and projects** (`src/app/workspaces.ts`) scope knowledge, memory and instructions; `state.knowledge` is a live reference to the active scope, so nothing else in the app had to learn about scopes. Workspace groups are visual, with an opt-in shared-memory view.
- **Memory manager** (`src/app/memory.ts`) lists every remembered item with its provenance and supports add/edit/delete/export per scope.
- Contract additions: `profiles.*`, `workspaces.*`, `projects.*`, `memory.*`.
- Fixed three real bugs found by the new tests and a live browser run: an async save could read its storage key *after* the encryption transform resolved (a write meant for one profile could land under another's key); a partial `auth` patch silently dropped the lock mode, salt and verifier; and a locked profile could still write plaintext.

**v1.3 — API-complete chat + plugins, presets and voice**

- **Phase 2 finished.** `chat.send / edit / branch / branchChat / regenerate / delete` are contract methods backed by `src/app/chatops.ts`; the composer, the edit banner and every message-menu action now call the API (a test spies on the backend to prove it).
- **Plugin registry** (`src/plugins/`): markdown, sanitizer, syntax highlighting, mathjs, compromise and speech are declared once with source, provided capabilities and fallback. The CDN `<script>` tags are gone from the shell — libraries load lazily on first need, report `idle → loading → ready/failed`, and can be toggled in Settings. `tools.list` availability and `app.capabilities` read from the same place, so a missing capability marks a tool unavailable instead of breaking it.
- **Presets + first-run wizard**: Minimal, Balanced, Power and Work/Research set libraries, engine tuning, upload limits, tool unlock level and draft behaviour — and can be re-applied from Settings.
- **Voice**: dictate into the composer (STT) and read answers aloud (TTS) via the browser Speech APIs, hidden when unsupported, with an honest notice where dictation streams audio off-device.
- The service worker precaches plugin payloads best-effort (a CDN outage cannot break install), and never touches `/api/*`.

**v1.2 — API-first core + command palette**

- **One API contract.** `src/api/contract.ts` names every operation and fixes the request/response envelope (`{ ok, apiVersion, result }` / `{ ok:false, error:{code,message} }`). `LocalBackend` implements it in-process; `client.ts` transparently switches to a real HTTP backend when *Settings → API base* is set. The service worker never caches or intercepts `/api/*`.
- **Tool registry** (`src/api/tools.ts`): 25 tools with parameters, capabilities, unlock levels and tags. `tools.list` paginates and filters; unavailable capabilities mark a tool *unavailable* rather than breaking it.
- **Command palette** (`Ctrl/⌘ + K`): chats, tools, files and app actions from the same API.
- **Help** now renders its tool catalogue from `tools.list`; the `/` popup reads the same registry, so the three surfaces are always consistent.
- Fixed a latent bug where a queued debounced save could re-write data immediately after a reset (the wipe is now guaranteed clean).

**v1.1 — UX batch + migration-free storage**

- The **welcome wall is gone** — a new chat opens with a one-line empty state; **Help** is its own entry in the sidebar.
- **Hover / long-press hints** on controls (non-blocking portal layer; flips to stay on screen, scrolls if long).
- **`/` command popup**, sharing one lifecycle-safe popup component with `@`. Popups now open only on a *freshly typed* trigger and stay closed once dismissed (Esc / selection / caret move).
- **Composer chrome click** returns the caret to the message field; **chat-header Details** button fixed.
- **Message ⋮ menu** auto-dismisses when its message scrolls out of view; the **jump-to-bottom** button now appears only after ~2s of scrolling and lingers ~3s.
- **Drafts** (per chat) and pending attachments survive a refresh via `sessionStorage`; an optional setting keeps them in the browser, still **per tab** so two tabs never clobber each other.
- **Reset is a true wipe** — stores are cleared and *nothing* is written back; the app stays empty until you act. **No more IndexedDB migration pass**: storage is read tolerantly (missing fields default, unknown fields are ignored, old linear chats get graph fields lazily on first write).

## Browser support

Any modern evergreen browser. Core functionality degrades gracefully when optional CDN libraries (marked, DOMPurify, mathjs, compromise, highlight.js) are unreachable — built-in fallbacks kick in.

## License

MIT — see LICENSE.
