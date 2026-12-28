// aira · tests/ui/test16.test.ts
// Converted from test16.cjs. The assertions are unchanged; only the scaffolding moved to
// tests/helpers (see ok.ts for why failures are collected rather than thrown).

import { describe, it } from 'vitest';
import { JSDOM } from 'jsdom';
import fs from 'node:fs';
import { ROOT, webcryptoRef, ok, sleep, assertClean } from '../helpers/ui.js';

describe('test16 (v1.7): backend split, dev log, plugin families, loader, onboarding', () => {
  it('test16', async () => {
// ---- test16 (v1.7): backend split, dev log, plugin families, loader, onboarding ----







  const dom = new JSDOM(fs.readFileSync(ROOT + '/dist/aira-standalone.html', 'utf8'), {
    runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://localhost/',
    beforeParse(w) {
      try { Object.defineProperty(w, 'crypto', { value: webcryptoRef, configurable: true }); } catch (e) { }
      w.matchMedia = w.matchMedia || (() => ({ matches: false, addListener() { }, removeListener() { } }));
      w.scrollTo = () => { }; w.HTMLElement.prototype.scrollTo = () => { };
      w.fetch = () => Promise.reject(new Error('no network in test'));
    },
  });
  const w = dom.window;
  await sleep(900);
  const $ = s => w.document.querySelector(s);
  const $$ = s => [...w.document.querySelectorAll(s)];
  const ev = e => w.eval(e);
  const call = (m, p) => w.eval('AIRA.api(' + JSON.stringify(m) + ',' + JSON.stringify(p || null) + ')');
  w.document.querySelectorAll('.modal-back,.ob-back,.tour').forEach(m => m.remove());

  /* ================= backend restructure ================= */
  const info = await call('app.info');
  ok(info.ok && info.result.backend === 'local', 'backend: dispatcher still answers');
  const domains = ev('AIRA.handlerDomains()');
  ok(domains && Object.keys(domains).length >= 8, 'backend: handlers are split into domains', Object.keys(domains).join(','));
  ok(domains.plugins.length >= 10 && domains.dev.length === 3, 'backend: plugin + dev domains registered', domains.plugins.length + '/' + domains.dev.length);
  ok(Object.values(domains).reduce((a, b) => a + b.length, 0) >= 45, 'backend: every method still has a handler');
  const unsup = await call('nope.nope');
  ok(unsup.ok === false && unsup.error.code === 'unsupported_method', 'backend: unknown method refused');
  for (const m of ['plugins.app', 'plugins.tools', 'plugins.tiers', 'dev.log']) {
    const r = await call(m);
    ok(r.ok, 'backend: ' + m + ' answers');
  }

  /* ================= dev log ================= */
  ok(ev('AIRA.log.devLogEnabled()') === false, 'log: off by default');
  const off = await call('dev.log');
  ok(off.result.entries.length === 0, 'log: records nothing while off');
  await call('dev.set', { enabled: true });
  ok(ev('AIRA.log.devLogEnabled()') === true, 'log: can be switched on');
  await call('app.info');
  ev('AIRA.log.log("test", "info", "hello", { password: "hunter2", note: "x".repeat(400), count: 3 })');
  const on = await call('dev.log');
  ok(on.result.entries.length >= 1, 'log: records entries when on', on.result.entries.length);
  const apiEntry = on.result.entries.find(e => e.area === 'api' && /app\.info/.test(e.msg));
  ok(!!apiEntry && /app\.info/.test(apiEntry.msg), 'log: api calls are recorded with their method', apiEntry && apiEntry.msg);
  const t = on.result.entries.find(e => e.area === 'test');
  ok(t && t.data.password === '[redacted]', 'log: sensitive keys are redacted', JSON.stringify(t && t.data));
  ok(t && t.data.note.length <= 141, 'log: long strings are truncated', t && t.data.note.length);
  ok(t && t.data.count === 3, 'log: harmless values survive');
  await call('dev.clear');
  const afterClear = (await call('dev.log')).result.entries;
  ok(!afterClear.some(e => e.area === 'test'), 'log: clearing drops the previous entries (the clear call itself is logged)');
  await call('dev.set', { enabled: false });

  /* ================= app customisation family ================= */
  const kinds = ev('AIRA.APP_CATALOG.map(e => e.kind)');
  ok(kinds.includes('theme') && kinds.includes('locale') && kinds.includes('accessibility') && kinds.includes('library'), 'app plugins: four kinds declared', [...new Set(kinds)].join(','));
  const cats = ev('AIRA.APP_CATEGORIES.map(c => c.id)');
  ok(['themes', 'languages', 'accessibility', 'libraries'].every(c => cats.includes(c)), 'app plugins: categories include themes + languages + accessibility');
  const a11y = ev('AIRA.appCatalogByKind("accessibility")');
  /* The slot was a placeholder when nothing was behind it. Phase C filled it, so the
     assertion changes with the reality rather than being deleted. */
  ok(a11y.length === 1 && a11y[0].placeholder !== true, 'app plugins: the accessibility component is real, not a placeholder');

  /* themes are plugins */
  const themeCount = ev('AIRA.appCatalogByKind("theme").length');
  ok(themeCount >= 5, 'themes: the catalog offers several themes', themeCount);
  ok(ev('AIRA.appPlugins.activeThemeId()') === 'theme-dark', 'themes: dark is active by default');
  const before = w.document.getElementById('themeVars');
  ok(!before, 'themes: no custom palette injected for the built-in theme');
  ev('AIRA.appPlugins.setActiveTheme("theme-solarized")');
  await sleep(60);
  const styleEl = w.document.getElementById('themeVars');
  ok(!!styleEl && /--bg:\s*#002b36/.test(styleEl.textContent), 'themes: a theme plugin injects its palette', styleEl && styleEl.textContent.slice(0, 40));
  ok(ev('AIRA.resolvedTheme()') === 'dark', 'themes: the plugin decides dark/light');
  ok(ev('AIRA.appPlugins.activeThemeId()') === 'theme-solarized', 'themes: activation is persisted in settings');
  ev('AIRA.setTheme("dark")');
  await sleep(40);
  ok(!w.document.getElementById('themeVars'), 'themes: choosing a built-in mode removes the injected palette');

  /* locales are plugins */
  const locs = ev('AIRA.localeList()');
  ok(locs.length >= 3, 'locales: the catalog lists languages', locs.length);
  /* Tamil is still unpublished; Hindi became a real, downloadable pack. */
  ok(locs.some(l => l.code === 'ta-IN' && l.placeholder), 'locales: an unpublished language is marked, not offered');
  ok((await ev('AIRA.setLocale("en-IN")')).ok === true, 'locales: the built-in one can be activated');
  const hi = await ev('AIRA.setLocale("hi-IN")');
  ok(hi.ok === false && hi.needsDownload === true,
    'locales: a published pack that is not downloaded yet ASKS to be downloaded', hi);
  ok(ev('AIRA.t("settings.title")') === 'Settings', 'locales: strings still resolve through t()');

  /* ================= tiered loader ================= */
  const tiers = ev('AIRA.loader.assetTierReport()');
  ok(typeof tiers.caches === 'boolean' && typeof tiers.idb === 'boolean', 'loader: reports which tiers exist', JSON.stringify(tiers));
  let fetched = 0;
  w.fetch = async () => { fetched++; return { ok: true, status: 200, text: async () => 'export const x = 1;' }; };
  const l1 = await ev('AIRA.loader.loadAssetText("https://example.test/p.js")');
  ok(l1.ok && l1.tier === 'network' && fetched === 1, 'loader: fetches on a cold cache', l1.tier);
  const l2 = await ev('AIRA.loader.loadAssetText("https://example.test/p.js")');
  ok(l2.ok && l2.tier === 'memory' && fetched === 1, 'loader: second load comes from the memory tier', l2.tier + '/' + fetched);
  const sriBad = await ev('AIRA.loader.verifySri("body", "sha256-AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=")');
  ok(sriBad === false, 'loader: a bad integrity hash is rejected');
  await ev('AIRA.loader.clearAssetCache()');
  ok(ev('AIRA.loader.cachedAsset("https://example.test/p.js")') === null, 'loader: the cache can be cleared');

  /* ================= tool catalog trimmed ================= */
  ok(ev('AIRA.CATALOG.every(e => !e.placeholder)'), 'tools: no placeholder clutter (docs/media skipped)');
  ok(ev('AIRA.CATEGORIES.some(c => c.id === "docs")'), 'tools: the Documents category is still declared (empty)');
  ok(ev('AIRA.CATALOG.every(e => e.provides.length >= 1))'.replace('))', ')')), 'tools: every remaining entry provides something');

  /* ================= onboarding ================= */
  ev('AIRA.startWelcome()');
  await sleep(120);
  ok(!!$('.ob-back') && !!$('.setup-sheet'), 'onboarding: the setup sheet appears');
  ok(!!$('.setup-input') && !!$('.setup-preset.on'), 'onboarding: a name field and a selected starting setup');
  ok(!!$('.ob-skip'), 'onboarding: setup can be skipped');
  ok(!$('.ob-orb') && !$('.ob-line'), 'onboarding: no orb and no typewriter — setup is a quiet sheet');
  $('.ob-back').remove();

  // jsdom does no layout, so give the first target a real rect
  const btnMenu = $('#btnMenu');
  btnMenu.getBoundingClientRect = () => ({ left: 12, top: 12, width: 44, height: 44, right: 56, bottom: 56, x: 12, y: 12, toJSON() { } });
  ev('AIRA.startTour()');
  await sleep(120);
  ok(ev('AIRA.tourActive()') === true, 'tour: starts');
  ok(!!$('.tour') && !!$('.tour-card'), 'tour: renders a card');
  ok(!!$('.tour-ring') && !!$('.tour-shade'), 'tour: spotlights the first target (ring + cut-out shade)');
  const next1 = $('.tour-card [data-next]');
  ok(next1 && next1.disabled === true, 'tour: a do-it step blocks Next until you click the control');
  $('#btnMenu').click();
  await sleep(60);
  ok($('.tour-card [data-next]').disabled === false, 'tour: clicking the highlighted control unlocks Next');
  $('.tour-card [data-next]').click();
  await sleep(80);
  ok(/Step 2/.test($('.tour-card').textContent), 'tour: advances to the next step', $('.tour-card .tour-step').textContent);
  ok(!!$('.tour-card [data-back]'), 'tour: offers a Back button after the first step');
  w.document.dispatchEvent(new w.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
  await sleep(80);
  ok(ev('AIRA.tourActive()') === false && !$('.tour'), 'tour: Escape closes it');

  /* ================= hover help reached the settings menu ================= */
  ev('AIRA.openSettings("profile")');
  await sleep(80);
  const hinted = $$('#settingsPage .set-nav-item[data-hint]').length;
  ok(hinted === 16, 'hints: every visible settings section carries a hover hint', hinted);
  ok(!$('#settingsPage .set-nav-item[data-section="developer"]'), 'developer: the Developer section is hidden until App status turns it on');
  const profHint = $('#settingsPage .set-nav-item[data-section="profile"]').getAttribute('data-hint');
  ok(/identity/i.test(profHint || ''), 'hints: the profile hint explains itself', profHint);
  // the section is called Plugins now — themes and languages are plugins internally,
  // but only the tool packs are called that in the UI
  const plgHint = $('#settingsPage .set-nav-item[data-section="plugins"]').getAttribute('data-hint');
  ok(/allow or deny/i.test(plgHint || ''), 'hints: the plugins hint explains the permission model', plgHint);
  const compHint = $('#settingsPage .set-nav-item[data-section="components"]').getAttribute('data-hint');
  ok(/highlight|render/i.test(compHint || ''), 'hints: the components hint explains what a component is', compHint);
  ev('AIRA.closeSettings()');

  /* ================= onboarding: Skip must not loop ================= */
  ok(ev('AIRA.onboarded()') === false, 'onboarding: a fresh device is not marked onboarded');
  ev('AIRA.markOnboarded()');
  ok(ev('AIRA.onboarded()') === true, 'onboarding: skipping marks the device onboarded (so the welcome cannot loop)');

  /* ================= onboarding: the preset must reach the RIGHT profile ================= */
  // (regression: applying it at pick-time wrote it to the previous profile and the
  //  welcome reappeared on the next launch — it is now applied at boot instead)
  ev('AIRA.applyPreset("balanced")');
  await sleep(60);
  ok(ev('AIRA.state.settings.preset') === 'balanced', 'onboarding: a preset persists to the active profile');
  const saved = await ev('AIRA.profiles.loadProfileDoc(AIRA.profiles.activeProfileId())');
  ok(!!saved, 'onboarding: applying a preset writes the profile document');
  ev('AIRA.applyPreset("minimal")');
  await sleep(40);
  ok(ev('AIRA.state.settings.preset') === 'minimal', 'onboarding: presets can be changed later');
    assertClean('test16');
  });
});
