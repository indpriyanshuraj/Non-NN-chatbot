# agent.md — working notes for Talvaar

A guide for anyone (human or AI) changing this repository. Read this before editing.

## What this is

Talvaar / Tvaarbot is a **frontend-only** chatbot. There is no server and no API key:
everything runs in the browser, works offline, and can be hosted on any static host.
The engine is a rule/regex + naive-Bayes + fuzzy pipeline — **there is no neural network
and no training anywhere**, and nothing may add one.

## Configuration — read this first

**`config/app.config.json` is the single source of identity, version and deployment.** The app name,
short name, version, description, base path and colours live there and nowhere else: the build reads
it (manifest, HTML title/meta), and the runtime reads it via `src/config.ts`.

```bash
BASE=/my-repo npm run build       # subpath deploy (flags override the config)
APP_NAME="Something" npm run build   # rebrand without editing the file
```

The `frozen` block is not decoration. `aira-db`, the `aira-backup` backup format and the
`AIRA` debug namespace **must not change** — renaming them orphans existing profiles, backups or
test suites, and the project has a no-migration rule. Display names may change freely; those may not.

## Validation

`src/schema/` holds valibot shapes for the profile document, chat, message, workspace and settings.
They are **loose** objects on purpose — the storage rule is that readers tolerate missing fields and
ignore unknown ones, so a schema that stripped unknown keys would silently rewrite data.

**Three modes**, defaulting to `enforce`:

| Mode | Behaviour |
|---|---|
| `enforce` | repair what is merely missing, quarantine what is unrecognisable (`enforce.ts`) |
| `report` | count and log mismatches; return the value byte-identical |
| `off` | do nothing |

The rule `enforceProfileDoc` is built around: **a read must always produce something usable.** A read
that throws takes the app down on boot; a read that returns garbage crashes three screens later,
which is worse. So a missing title or timestamp is filled in, and an unusable record is set aside
with a copy kept under `quarantine/<profileId>`.

Two invariants constrain it, and they are tested:
- **an AI message is never deleted** — a message missing its id is *given* one, not dropped; only
  something that is not a message at all is quarantined;
- **a reader never rewrites storage** — the fix happens on the value in memory.

`repairStats()` is shown in the Developer pane. Silent repair is indistinguishable from silent data
loss unless you can see it.

**Catalogs are validated at BUILD time** (`scripts/validate-catalogs.mjs`, run first by
`npm run build`): a malformed entry fails the build rather than shipping as a missing tool. The
script bundles the catalogs *and* the schemas so both come from the same source the app compiles, and
it exits non-zero so CI actually stops.

Validation belongs at **boundaries** (storage reads, catalog loads, network responses), never on the
render path.

## Commands

```bash
npm run dev          # Vite dev server (HMR), ~900ms
npm run build        # → dist/   (Vite 8 = rolldown + Oxc + lightningcss)
npm test             # 579 checks, 14 files (Vitest: engine in Node, UI in jsdom)
npm run test:engine  # just the engine project
npm run test:ui      # just the UI project
npm run coverage     # coverage report
npm run validate     # build-time catalog validation (also runs first inside npm run build)
npm run icons        # regenerate the icon set from public/icons/logo.svg
npm run lint:html    # html-validate on the composed output
npm run check        # verify-build + html-validate
npm run verify       # post-build: hashes, integrity attributes, subpath consistency
npm run test:browser # real Chromium: SRI tampering + boot + no 404s
npm run test:pwa     # real Chromium: the guard, the worker, offline
npm run typecheck    # advisory; the build and the tests are authoritative
npm run serve        # python3 -m http.server on dist/
BASE=/my-repo npm run build   # build for a subpath deployment
```

**If a build aborts with `memory allocation failed`**, that is rolldown's native binding
hitting a tight `ulimit -v`, not your code. `scripts/build.sh` already lifts it; when
running `node build.mjs` by hand, prefix `ulimit -v unlimited; NODE_OPTIONS=--max-old-space-size=384`.

## The build (Vite 8)

**Vite 8 already is our stack** — it depends on rolldown and lightningcss directly, defaults
`minify` to `'oxc'` and `cssMinify` to `'lightningcss'`. So the build is a consolidation, not a
swap, and `build.rolldownOptions` is the current option name (`rollupOptions` is a deprecated alias).

Four small local plugins, each owning one job:

| Plugin | Owns |
|---|---|
| `plugins/bundles.ts` | the optional libraries, as separate **IIFE** files in `plugins/` |
| `plugins/html.ts` | composing partials (PostHTML) + the identity placeholders |
| `plugins/app-shell.ts` | the web manifest, the worker and a build report |
| `plugins/integrity.ts` | hashing every written file + annotating the HTML |

`plugins/html-ast.mjs` holds the PostHTML **AST** helpers — plain JS so the Node scripts share
them. All HTML editing goes through it: setting `attrs.integrity` on a node cannot be broken by a
formatting change, which is exactly what happened to the old regex-and-placeholder approach.

## Repo map

```
src/api/            the API contract + client
  contract.ts         method list, error codes, envelope
  local.ts            the dispatcher ONLY — ~40 lines
  handlers/           one file per domain: app, tools, chat, scopes, memory, settings, plugins, dev
src/app/            cross-cutting app services (profiles, workspaces, memory, auth, theme, i18n, presets, log, scope)
src/engine/         the answer pipeline: analyze → routeIntent → skill → validate → finish
src/net/            the ONLY place that calls fetch(): providers, rate limits, cache
src/plugins/        APP plugins — the library registry
  registry.ts         what loads, when, and with what integrity
  entries/            one tiny entry per bundled plugin (sets the global)
  catalogs/           the app-customisation catalog (themes, languages, accessibility, libraries)
  tools/              TOOL plugins (the MCP-style marketplace) + per-function permissions
  loader.ts           tiered loader: memory → CacheStorage → IndexedDB → network
  integrity.ts        serves the build's integrity.json to the plugin loader
src/rag/            chunking + BM25 ranking for the retrieval contract
src/workers/        the bounded worker pool (pool.ts) + the worker side (task.worker.ts)
src/tools/          crypto, maths, zip, web tools, dispatch
src/ui/             all DOM: render, composer, overlays, palette, settings, onboarding…
  panes/              Settings panes, one file each (common.ts has the shared bits)
src/lib/            utils, storage, markdown, base (deployment base path), chunkmd
tests/              test6..test16 + run-all.mjs + harness-entry.ts
scripts/            build.sh, verify-build.mjs, dev.mjs
build.mjs           the whole build, in one readable file
```

## Invariants — do not break these

1. **Frontend-only, offline-capable, no keys, no neural nets.** Regex + Bayes + fuzzy only.
2. **Confidence is a match score, not a probability.** Never present it as calibrated.
3. **Branching.** Chat-level Branch = a new sidebar chat. Inline Branch = an alternate path in
   the *same* chat. Regenerate/edit create a new active continuation and preserve the originals
   *and their futures*.
4. **An AI message can never be deleted** — not by UI, not by logic.
5. **Storage never migrates.** Readers tolerate missing fields and ignore unknown ones. The
   schema version never bumps for a data-shape change. "Clear data" writes nothing back.
6. **`state.knowledge` is a live reference** into the active scope's array. Never reassign it;
   use the mutators in `src/app/scope.ts`.
7. **Settings is a full page**, never a modal over the app.
8. **Two plugin families, kept separate in Settings**: app customisation and tool plugins.

## The plugin system

There are four plugin *kinds* on two *shelves*:

- **App customisation** — `theme`, `locale`, `accessibility`, `library`
- **Tool plugins** — the MCP-style capability packs, with per-function allow/deny

**Optional libraries are bundled by our own build into `/plugins/<name>.js`** — one file each,
so the app stays divisible and a plugin can be replaced without rebuilding the app. They are
loaded at runtime by `registry.ts`, and the browser enforces their **Subresource Integrity**
natively (`<script integrity>`). To add one:

1. `npm i -D <lib>`
2. `src/plugins/entries/<name>.ts` → `import …; (globalThis as any).<global> = …;`
3. Add the entry to `PLUGIN_ENTRIES` in `build.mjs`
4. Add a `PluginDef` in `registry.ts` pointing at `asset('/plugins/<name>.js')`
5. Add it to the app catalog if it is user-facing

The build hashes every emitted file and writes `integrity.json`; nothing is hand-maintained.

## Build and the deployment base

**One `BASE` value drives everything** — HTML links, the PWA manifest's `start_url`/`scope`/icons,
the service-worker registration and its precache list and fallbacks, the plugin URLs. Nothing
hardcodes `/`.

- Default is the site root (`BASE=""`).
- `BASE=/repo npm run build` for a project page (`https://user.github.io/repo/`).
- `deploy.yml` derives it from the repository name automatically, and leaves it empty for a
  `<user>.github.io` page.

Never write a root-absolute path by hand; use `asset()` from `src/lib/base.ts`.

## Workers

`src/workers/pool.ts` is a bounded pool of **reused** workers, with three rules in order of
importance:

1. **Never reuse a worker that overran.** A hung task usually means the worker is wedged, so it is
   terminated and replaced rather than handed the next job.
2. **Bounded** (`min(hardwareConcurrency, 4)`). Oversubscribing a phone makes everything slower.
3. **A failure degrades the CALL, never the app.** The caller gets `{ ok: false, degraded: true,
   reason }` and falls back to running the work inline. `runOffThread()` never rejects and never
   throws — that is what makes it safe in a user-facing path.

**`spawn` is injected**, which is the whole reason the pool is testable: jsdom has no `Worker`, so
`tests/engine/test20.test.ts` drives the real queueing, timeout and replacement logic with a fake.
The worker side (`task.worker.ts`) must stay **pure and self-contained** — a worker has no DOM and no
app state.

The pool is used by the word-problem tool, and `workerStats()` is shown in the Developer pane.

## Permissions and the PWA

**Nothing is requested at boot.** `src/app/permissions.ts` is the registry of every capability the
app may ask for, and each entry states *when* it is asked for — that `when` is a promise the UI is
expected to keep. The counter `permissionRequestLog()` exists so "nothing is requested at boot" is a
testable claim; the browser's own `Notification.permission` is not evidence about us, because a
headless browser reports `denied` before we have asked for anything.

**Notifications have three gates** (`src/app/notify.ts`): the user switched them on (off by
default), the browser granted permission (asked for only when the toggle is flipped), and **the tab
is in the background**. The third is what makes them considerate, which is why `notify()` has no
"force" argument.

**The PWA guard.** `src/app/pwa.ts` suppresses the update and install prompts until onboarding is
dismissed, holding a pending prompt via `announce()`. A "reload for a new version?" bar over the
welcome is the worst possible first impression and the easiest thing here to break silently — there
is a regression test for it in `scripts/verify-pwa.cjs`.

**The worker is Workbox** (`src/sw.ts`, `injectManifest`), so the precache list is generated from
the build rather than hand-maintained. App-specific rules stay as ordinary code: the API is never
cached, plugin payloads are cache-first, navigations fall back to the shell.

## Icons

Generated from **one source** — `public/icons/logo.svg`, a 512×512 SVG — by
`@vite-pwa/assets-generator` (which uses sharp). `pwa-assets.config.ts` holds the preset;
`npm run icons` regenerates the set. Adding a size is a config change, not a trip to an image editor.
The manifest's icon list and `partials/head.html` reference the **generated** filenames, so renaming
output means updating those two places.

## HTML validation

`html-validate` runs on the **composed** output (`dist/index.html`), not the source partials, because
the composed document is what ships. Two style rules are off by necessity: PostHTML's serialiser
writes boolean attributes as `attr=""` and Vite writes `crossorigin=""` — both valid and neither is
markup we author. `.htmlvalidate.json` cannot carry comments (its schema rejects extra keys), which is
why the reasoning lives here.

It earned its place immediately by catching the integrity plugin annotating icon links.

## The tour (Phase H)

`src/ui/tour.ts` is its own module with its own DOM layer, and it OWNS the app while a step
runs. The three reported bugs — wrong highlighting, a Settings panel left open over the
next step, unclickable targets — were one missing thing: ownership.

- **Everything but the target is `inert`.** Not `inert` on the app (that would make the
  target inert too): walk from the target up to `<body>` marking every SIBLING along the
  way, which leaves the target's ancestry live and everything else untouchable.
- **The tour owns panels.** A step declares `open: { do, undo }`; the tour opens it on entry
  and UNDOES it on the way out.
- **It measures after layout settles** (`settle()` = two frames), which is why the highlight
  used to land in the wrong place. It re-measures on resize, scroll and orientationchange.
- **A step whose target is not on screen is SKIPPED**, not spotlighted — a ring around
  nothing is the bug. Visibility is asked via `checkVisibility()`/computed `display`, NOT the
  rect: every rect is 0×0 in a DOM without layout, and treating that as hidden skips the
  whole tour in the tests.
- **A done "do-it" step stays done across re-measures.** `draw()` rebuilds the card, so
  without `stepDone` the unlocked Next was re-created disabled every time the tour
  re-measured — exactly when a step is most likely to be mid-use.

## App-level messages (Phase I)

- **One place**: `#appBar`, driven by `src/app/messages.ts`. The update, the install offer
  and the first-visit suggestions all have the same shape — title, body, detail behind
  "Show more", actions, and an × that dismisses FOR GOOD (device-level, so it does not
  return when you switch profile).
- **The no-JS notice is CSS-driven**: in the HTML by default, hidden by `html.js`. The `js`
  flag is set by a tiny INLINE script in `<head>`, so it runs before first paint and cannot
  flicker.
- **Skipping setup names the profile Guest.**
- The manifest carries a clearly-marked **screenshot PLACEHOLDER** so the richer install UI
  can be exercised before real screenshots exist.

## Orientation and shortcuts (Phase J)

- **Orientation** (`src/app/orientation.ts`): `auto` follows the device AND the sensor (a
  media-query listener), portrait/landscape are forced overrides. The manifest declares
  `any` and the LAYOUT is done in CSS, because the manifest hint is often ignored.
  Landscape is a real layout — the sidebar is permanent, not a drawer.
- **Shortcuts** (`src/app/shortcuts.ts`): a registry of commands, each with a default
  binding, a user-editable spec, and **conflict detection that REFUSES rather than steals**.
  Every command also has a clickable Run in Settings → Appearance, because a shortcut with
  no visible route does not exist on a phone.

## Setup and the tour (Phases K, L, M)

### Setup is a sheet, not a welcome show (Phase K)

`src/ui/onboarding.ts` is now **setup**, and it is deliberately NOT the tour.

- **No orb, no typewriter.** The old welcome typed a greeting with an animated orb. It is gone.
  One sentence, a name field, a preset row, Start and Skip — nothing else. It does not load the
  tour and does not preload Settings.
- **ESCAPE COMPLETES THE SKIP.** It does not merely hide the card. A sheet you can dismiss
  without finishing comes back on the next launch, which was the bug. Escape = Skip = Guest.
- **An empty name is Guest, not "You".** Skip and an empty name both name the profile Guest.
- **A second sheet cannot stack** (`if (document.querySelector('.ob-back')) return`).
- **The preset is applied by the NEXT boot**, not at pick time — applying it here wrote it to
  the previous profile and the welcome came back. `sessionStorage['aira:preset']` carries it.
- **The tour is no longer auto-started.** Opening the app is not a reason to take it over. It is
  OFFERED by a banner (`offer-tour` in `src/app/messages.ts`), started from there or from Help.

### The tour is five steps (Phase K)

`src/ui/tour.ts`. The old eight-step walk taught the app; this one gets out of the way.
Profile, workspace and the answer trace moved to **Help** — they are reference, not a first walk.

1. Menu (phone) — `skipIf: () => sidebarVisible()`, so a desktop or forced landscape skips it.
2. New chat.
3. Theme — opens Settings on `appearance`, targets `.theme-grid`, closes Settings on the way out.
4. Composer — sending is optional, so Next is never trapped under the keyboard.
5. Command palette — **the shortcut is named only when there is a keyboard.** `body` may be a
   function, resolved at draw time, and `hasKeyboard()` asks `matchMedia('(pointer: coarse)')`.

`skipIf` is a SKIP, not a missing target: the step is simply not for this device.
`sidebarVisible()` reads the RECT (`width > 0 && left >= -1`) — in a DOM without layout every
rect is 0×0, which reads as not visible, so the step runs in the tests.

### Settings is a list, then a pushed section (Phase L)

On a **narrow** screen Settings is a LIST; choosing a section PUSHES it, and **Back returns to
that list** — it does not jump to the chat. `settingsBack()` is the whole rule, and it only
closes Settings when the list is already showing. On a wide screen the nav is permanent and the
push never happens.

The push decision is `isNarrow() && push`. A section passed by the CALLER is explicit and is
pushed; a section merely RESTORED from the last visit is not — opening Settings on a phone lands
on the list with the last section still marked.

### The settings finish (Phase M)

- **The menu button says Help**, not More. Help opens Help, FAQ, Privacy and Show me around;
  **About lives in Settings** (`openSettings('about')`), not in the Help window.
- **The marketplace is "Tool packs"** (`market.title`, `settings.section.plugins`).
- **Developer is HIDDEN until App status turns it on** (`state.settings.developerEnabled`, a
  checkbox in the status pane). The nav is built from `visibleGroups()`, which filters the
  section out, and `refreshSettingsNav()` rebuilds it live so the toggle is real immediately.
  A hidden section is not in the nav; `showSection` still renders it if asked directly.
- **Theme is a GALLERY, not a shop.** Three tall mode swatches (Match this device / Dark / Light)
  in one row that does not wrap, then a `.pal-grid` of palettes with *In use* on the active one.
  Create and Import are text buttons; Export and Delete are small words on a palette you made.
  **No Add button, no install list, no toast on apply** — the ring and *In use* are the
  confirmation. A palette is a colour file, not a plugin you install.
- **Language is a pack list.** The word "download" is gone (it is Add / Use / Remove), and the
  footer says a missing phrase is shown in English.
- Orientation has ONE home — Appearance, not Accessibility.

## The security model (Phase G)

    password  the ONLY thing that decrypts. Verification IS decryption.
    second factor  a second STEP, inside the encrypted document. Not a second secret.

- **No stored verifier.** A verifier is something an attacker can test guesses against
  offline, and a second place the password can disagree with the data. `unlock` decrypts and
  lets the AES-GCM tag decide. Wrong password → tag fails → nothing readable. Salt and KDF
  are untouched (the salt rides inside the ENC1 payload), so older profiles still open.
- **`save.now()` returns its promise.** It used to discard it, so `await save.now()` meant
  nothing and callers went looking for a document that had not been written yet.
- **`lock()` installs a GUARD transform, not `null`.** A null transform means "write the
  document as it is" — so locking and then saving wrote the profile in PLAINTEXT. This was a
  real bug, found by a test that failed differently on each run.
- **The second factor lives in the document**, so the lock screen cannot know whether a code
  is needed until the password has decrypted it. Hence `unlock` returns `{needsTotp:true}` and
  the lock screen asks in two steps. That is the honest consequence of the design.
- **`syncDocAuth()`** keeps `state.auth` in step with what was written. The document IS
  `state`, so a change made in storage and not in memory gets silently undone by the next
  queued save.
- **Biometric cannot unlock.** There is no `unlockBiometric` any more: WebAuthn returns no key
  material, so it could never decrypt, and a profile that opened on presence alone was not
  protected. It now only skips the one-time code.
- **The secret is generated by the app** (`newTotpSecret`), with a QR (`src/lib/qr.ts`, MIT
  qrcode-generator) and a reveal-key button — the reliable path, since a QR can fail to scan.
- **`scripts/check-imports.mjs`** exists because a bad named import surfaces as a misleading
  downstream ENOENT. Run `npm run check:imports`.

## Plugins and online-only (Phase F)

- **"Tool plugins" is just "Plugins"** in the UI. Themes and languages are plugins internally
  but are never called that on screen (they are Appearance and Language). Components stays a
  separate shelf.
- **`requiresOnline` is DECLARED** on the manifest, not inferred from a fetch failing. The web
  packs set it; the local ones (text-diff) do not.
- **Offline, such tools stay VISIBLE and disabled** with a plain reason (`offline`), never hidden —
  hiding them reads as the assistant being broken rather than the device being offline. The
  reasons are words in the UI (`tools.whyOffline` etc.); the handler emits stable keys
  (`offline`, `web-off`, `permission`, `plugin:<id>`), not raw capability names.
- **The engine does not reach for the network offline.** It skips the web path entirely and
  appends a line saying it is answering from local knowledge — a slow failing fetch ending in a
  generic answer reads as a bug.
- **Marketplace search reaches the tools.** The haystack used to cover only the pack's own text,
  so searching for the tool you wanted ("weather", "wikipedia", `lookup_encyclopedia`) found
  nothing even though the card lists it. It now includes each function's label and tool name, the
  category name, and the id.
- **Category counts follow the QUERY.** The rail used to show catalog totals while the list was
  filtered — a rail saying "Web & knowledge 4" beside one match is simply wrong.

## Language packs (Phase E)

`src/app/i18n.ts` holds the whole mechanism; `public/locales/<code>.json` holds the packs.

- **The swap is wholesale.** `t()` does ONE lookup against an in-memory `activePack` object.
  English is consulted only on a miss. There is no per-key fallback chain walked on every
  lookup — that is the point of the phase.
- **A miss is reported, not silent.** `noteMiss()` counts it and warns once per key; the
  Language pane lists the keys with counts. A half-translated pack otherwise shows English in
  places nobody looks and reads as "done".
- **Packs are versioned WITH the app.** `packUrl()` appends `?v=<APP_VERSION>`; there is no
  separate manifest, and the accepted trade is that a pack cannot update independently.
- **A pack that is not here asks to be downloaded.** `setLocale` returns
  `{ok:false, needsDownload:true}` rather than half-applying the choice.
- **The partials' own text never passes through `t()`**, so static HTML is marked
  `data-i18n` / `data-i18n-attr="attr:key"` and repainted by `applyStaticI18n()` at boot and on
  every language change. Without this a pack only half-applies — the sidebar button, the search
  placeholder and the composer stay English.
- Pack data lives in the `kv` store (`locale/<id>`) — an app-level asset, while the *choice* is
  per profile. Only string→string survives sanitising.

Note: the single-file build has no `/locales` next to the page, so a pack fetch there fails and
the app stays on English — the same honest fallback plugins already have in that build.

## The lifecycle (Phase D)

One model, shared by components, app components, themes and locales:

    disabled  the payload is still here; we stop using it. Fully reversible.
    deleted   the cached payload is GONE and the space is back. The only irreversible action.

`src/app/lifecycle.ts` holds it. `settings.lifecycle[id]` carries only what is new —
`autoUpdate` and `deleted`; installed/enabled still come from the existing stores, so
nothing else had to change.

- **Deleting is honest.** `deleteItem` evicts the URL from *every* Cache Storage bucket (the
  service-worker precache included, which is why it can remove more than one entry), then
  measures `navigator.storage.estimate()` before and after and reports what it freed. An item
  with no payload of its own (an app component — it is part of the build) says so rather than
  pretending it reclaimed something.
- **A deleted plugin is not enabled.** `isEnabled()` checks `isDeleted('lib-' + name)` FIRST —
  a deleted payload would 404 on load. So re-enabling a deleted item does nothing; it must be
  reinstalled (`restoreItem` + enable), which needs a connection.
- **A disabled item always offers Enable, on its own card.** Never only from a menu elsewhere.
- **"Update" is honest.** A bundled item cannot update itself, so there is no button — the row
  says it arrives with the app. Auto-update is per item and says it is a no-op until a remote
  catalog exists.
- **`lifeStateOf` returns `'on' | 'off' | 'deleted'` — `'off'` is DISABLED.** A badge that
  checked for `'disabled'` fell through to the deleted label and mislabelled every disabled
  item. The tests now assert the exact badge text, and that no raw i18n key leaks (a leaked key
  like `update.bundled` still contains the word "bundled", so a loose regex misses it).

Also removed: **`src/ui/panes/customise.ts`**, orphaned since the Phase A regroup — it was in
neither `PANES` nor `SETTINGS_GROUPS`. That dead pane was the "plugin list" the plan referred to
when it said syntax highlighting should move to Components.

## Accessibility (Phase C)

The split is the whole point: the **core** preferences are CSS and attributes on `<html>` and
work with nothing installed; the **component** (`a11y-pack`) adds the screen-reader layer.

- **The OS preferences are honoured by the stylesheet**, not by a script — `@media
  (prefers-reduced-motion)` and `@media (prefers-contrast: more)` mean they apply *before first
  paint*. The `<html>` attributes exist for the explicit choices, which must beat the OS in the
  direction the user asked for.
- **Colour-vision modes remap the semantic colours**, not the whole interface. A full-document
  filter is expensive and fights a custom theme; the colours that carry *meaning* are the ones a
  red-green or blue-yellow deficiency costs you. Hues are Okabe-Ito. Colour is never the only cue.
- **`forced-colors` yields deliberately.** The OS owns colour there, and backgrounds collapse to
  `Canvas` — so anything that relied on a background to separate itself vanishes. The palette
  switches to system keywords and borders are re-stated; media opts out of `forced-color-adjust`
  or photos flatten to two tones.
- **THE ONE THAT MATTERS: the message list is rebuilt on every render**, so putting `aria-live` on
  it would make a screen reader read the *entire conversation* on every re-render. The list gets
  `aria-live="off"` explicitly, and announcements go through a **separate**, visually-hidden
  `#a11yLive` region. One sentence per real event; a re-render is silent. There is a test and a
  browser proof for exactly this.
- There was a **duplicate reduced-motion block** in the stylesheet — an older blunt rule
  (`animation:none` on everything) plus the newer one scoped to the app's motion setting. The
  blunt one made `data-motion="more"` unable to do anything. Removed; one block remains.

## Audit invariants (v1.19)

Things found by auditing the app layer (not the engine or the tool plugins) and worth
not re-introducing:

- **The chat search memoises.** Lowercasing every message of every chat on every
  keystroke was the most expensive thing the sidebar did, for a query usually one or
  two characters long. `haystack()` keeps the lowercased text per chat until that chat
  changes; `renderCacheInfo().haystackBuilds` is the proof it is not rebuilt. Note it
  is built only when there IS a query — an empty search lowercases nothing.
- **Attachment object URLs are reused.** A blob URL is stable for a given blob, so
  re-creating one per render was churn *and* made media re-fetch and flash. They live in
  `attUrls` keyed by attachment id and are revoked only when the attachment leaves the
  screen (`pruneAttUrls`).
- **`send()` has a synchronous guard.** `generating` is set deep inside the reply path,
  several awaits after `send()` starts, so it cannot close the window between the first
  Enter and the reply beginning. `sending` is set before any await. There is a test that
  fails without it.
- **Backup import is atomic.** `applyBackup` decodes every file BEFORE clearing storage.
  Clearing first means one bad entry leaves you with neither the old data nor the new.
  A rejected `fetch` and a non-ok response both mean the same thing: nothing changed.
- **Focus is visible.** There was no `:focus-visible` indicator at all — inputs styled
  `:focus`, but a keyboard user could not see where they were. Icon-only buttons carry
  `aria-label`; `title` alone is not an accessible name.

## The palette system (Phase B)

A theme is **colours only** — that is what makes it a ~700-byte JSON file that means the same
thing on someone else's machine. `src/app/themes.ts` holds the store, the field list and the
artefact; `src/app/contrast.ts` holds the guard.

**The guard checks pairs, not colours.** A palette is a set of relationships — `--text` only
means anything against `--surface`. `PAIRS` lists the ones that actually co-occur, and the split
is deliberate: a **body-text** pair below 4.5:1 **blocks** the save (unreadable), everything else
**warns** and is the author's call, because low-contrast accent-on-accent is a legitimate style.
`--accent-text` is accent-COLOURED text on a dark surface, *not* a label for the accent button —
the button is white-on-`--accent`, a separate pair at 3:1 (WCAG 1.4.11). Getting that wrong made
every shipped theme warn, which is how the mistake was caught.

Display preferences (motion, links, contrast level) live beside a theme and travel **separately** —
exporting a palette must not carry someone's reduced-motion setting.

**Two independent selections**: the interface theme, and the code palette (`CODE_THEMES`, applied
via `data-code-theme` + a `--code-*` var set, offered only while `hljs` is installed). Read in
Paper, write code in One Dark, neither dragging the other.

## Identity

Everything that identifies the app is **Aira** now — the IndexedDB name (`aira-db`), the backup format
(`aira-backup`), the debug namespace (`AIRA`), the `aira:` storage prefix, the standalone filename
(`dist/aira-standalone.html`) and the package name. `config/app.config.json`'s `frozen` block records
them; renaming one orphans existing profiles or backups, which is why they are listed together.

They were renamed **once**, before release, when the app became Aira. That was a deliberate one-time
break and not a precedent: **the project is not backwards compatible, but it is forward compatible** —
readers tolerate missing fields and ignore unknown ones, so a future addition needs no migration. The
pre-Aira single-profile adoption path was deleted with the rename, since there is no pre-Aira data left
to adopt.

## Traps that have bitten before

- **`terminateAll()` must settle in-flight tasks.** Terminating a worker mid-call means its promise
  never settles, so the pool keeps a per-slot `cancel` — without it, queued *and running* tasks were
  left pending forever. Caught by a test, not by reading the code.
- **`virtual:pwa-register` breaks the single-file build.** `scripts/build-standalone.mjs` runs
  rolldown without Vite's plugin pipeline, so Vite's virtual modules must be stubbed there or the
  import survives as a bare identifier and throws at boot.
- **Integrity must run in `closeBundle`, not `writeBundle`.** vite-plugin-pwa writes `sw.js` after
  the bundle is written, so hashing in `writeBundle` silently left the worker out of the manifest.

- **Plugin bundles must be IIFE, not ESM.** The app is an ES module, but a plugin is injected as a
  classic `<script src>`, so a bundled plugin containing `import` fails with "Cannot use import
  statement outside a module". They are therefore their own pass (`plugins/bundles.ts`), because one
  Vite build has one output format.
- **Hash the files on disk, not `chunk.code`.** Hashing in `generateBundle` produced an integrity
  mismatch: Vite can still adjust what lands on disk. `integrity.ts` runs in `writeBundle` and reads
  the written files, so the hash is correct by construction.
- **Vite emits the entry script BEFORE the stylesheet.** Fine for a normal page; in a single file it
  means 500 KB of JS parses before the first style rule. `inlineDocument` moves the `<style>` to the
  top of `<head>` instead of replacing the link in place.
- **`index.html` serves two pipelines.** It points at the real sources (`/src/main.ts`,
  `/src/styles.css`) — what Vite expects natively — and `build.mjs` rewrites those references and
  resolves the PostHTML includes itself. Change one and check the other.

- **rolldown is stricter than esbuild.** It rejects a duplicate `import`, a type and a class with
  the same name, and an import of an export that does not exist — all of which esbuild silently
  tolerated. When you migrate a file, expect these to surface; they are real bugs.
- **rolldown 1.2 has no `define` option** — `build.mjs` injects `__TV_BASE__` with a one-file
  transform plugin, and the token must not sit on a `declare` line.
- **rolldown 1.2 does not handle CSS** — the stylesheet goes through lightningcss.
- **Dynamic imports code-split.** The app bundle uses `inlineDynamicImports: true`; the test
  harness too, or it emits chunks that `require` cannot find.
- **The single-file build is deliberately unminified** — the tests extract the boot function from
  it by name. The deployed app bundle is minified.
- **`caches.addAll` rejects atomically.** One bad URL in the precache list silently leaves an
  empty cache. Every entry goes through `at()`.
- **A menu's opening click also reaches the document listener that closes it.** `menuJustOpened()`
  in `overlays.ts` exists for exactly this; do not remove it.
- **`export { x } from '…'` does not create a local binding** — if the module also *uses* `x`,
  import it and re-export it.

## Testing

`tests/test6..test16.cjs`, run by `tests/run-all.mjs`. The engine tests use the CJS harness
(`.build/test-bundle.cjs`); the UI tests boot `dist/aira-standalone.html` in jsdom.

- jsdom lacks WebCrypto, `scrollIntoView`, `indexedDB` and `matchMedia` — polyfill in `beforeParse`.
- The first-run wizard appears at boot in tests; dismiss it with
  `w.document.querySelectorAll('.modal-back,.ob-back,.tour').forEach(m => m.remove())`.
- `AIRA` (from `src/devtools.ts`) exposes state, setters, actions and the `profiles`,
  `workspaces`, `memory`, `auth`, `net`, `plugins`, `log`, `loader` namespaces.

**After any change: `npm run build && npm test`, and re-run `node scripts/verify-build.mjs`.**
