// aira · tests/ui/test17.test.ts
// Converted from test17.cjs. The assertions are unchanged; only the scaffolding moved to
// tests/helpers (see ok.ts for why failures are collected rather than thrown).

import { describe, it } from 'vitest';
import { JSDOM } from 'jsdom';
import fs from 'node:fs';
import nodeCrypto from 'node:crypto';
import { ROOT, webcryptoRef, ok, sleep, assertClean } from '../helpers/ui.js';

describe('test17 (v1.8): rolldown build, integrity, base path, log filter, menu fix', () => {
  it('test17', async () => {
// ---- test17 (v1.8): rolldown build, integrity, base path, log filter, menu fix ----





  /* ============ build artifacts: integrity is generated, not hand-written ============ */
  const manifest = JSON.parse(fs.readFileSync(ROOT + '/dist/integrity.json', 'utf8'));
  const files = Object.entries(manifest.files || {});
  ok(files.length >= 20, 'build: integrity.json covers the emitted files', files.length);
  ok(files.every(([, h]) => h.sha256 && h.sha384 && h.sha512), 'build: every file carries all three SHA values');
  ok(files.some(([p]) => p.startsWith('/plugins/')), 'build: plugin bundles are hashed too');
  ok(files.some(([p]) => p === '/sw.js'), 'build: the service worker is hashed');

  const html = fs.readFileSync(ROOT + '/dist/index.html', 'utf8');
  const tagAttrs = [...html.matchAll(/(?:src|href)="([^"]+)"[^>]*integrity="([^"]+)"/g)];
  ok(tagAttrs.length >= 2, 'build: HTML tags carry integrity attributes', tagAttrs.length);
  ok(tagAttrs.every(m => m[2].split(' ').length === 3), 'build: each attribute lists sha256 + sha384 + sha512');
  // and those hashes must match the bytes actually on disk
  let allMatch = true, checked = 0;
  for (const m of tagAttrs) {
    const rel = m[1].replace(/^\//, '');
    const f = ROOT + '/dist/' + rel;
    if (!fs.existsSync(f)) { allMatch = false; continue; }
    checked++;
    const got = 'sha256-' + nodeCrypto.createHash('sha256').update(fs.readFileSync(f)).digest('base64');
    if (got !== m[2].split(' ')[0]) allMatch = false;
  }
  ok(checked >= 2 && allMatch, 'build: the HTML integrity hashes match the files on disk', checked);

  const sw = fs.readFileSync(ROOT + '/dist/sw.js', 'utf8');
  ok(/@@/.test(sw) === false, 'build: no unreplaced template tokens remain in sw.js');
  // The worker is Workbox-generated (injectManifest). What matters is that it
  // precaches the real shell with per-file revisions, so a changed build cannot
  // serve a stale one.
  ok(sw.includes('index.html'), 'build: the worker precaches the app shell');
  ok(/"revision"/.test(sw), 'build: precache entries carry revisions (so a stale shell cannot persist)');
  ok(/__TV_BASE__/.test(sw) === false, 'build: the worker has its deployment base baked in, not a token');

  const plugins = ['markdown', 'sanitize', 'highlight', 'math', 'pos'];
  ok(plugins.every(n => fs.existsSync(ROOT + '/dist/plugins/' + n + '.js')), 'build: every optional library is a separate bundle');
  ok(plugins.every(n => manifest.files['/plugins/' + n + '.js']), 'build: every plugin bundle is in the manifest');

  /* ============ the app still boots and works ============ */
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
  w.document.querySelectorAll('.modal-back,.ob-back,.tour').forEach(m => m.remove());
  ok(!!$('#input'), 'app: boots from the built artifact');

  /* ============ regression: the quick-switch chips must open their menu ============ */
  ok($('#menu').style.display !== 'block', 'menu: starts closed');
  $('#profBtn').click();
  await sleep(60);
  ok($('#menu').style.display === 'block', 'menu: tapping the profile chip opens the menu (was closing instantly)');
  ok($$('#menu button').length >= 4, 'menu: the profile menu has its items', $$('#menu button').length);
  // and an outside click still dismisses it
  await sleep(140);
  $('#msgList').click();
  await sleep(40);
  ok($('#menu').style.display === 'none', 'menu: a later click outside still dismisses it');

  $('#wsBtn').click(); await sleep(60);
  ok($('#menu').style.display === 'block', 'menu: the workspace chip opens its menu');
  w.eval('AIRA.closeMenus()');
  $('#projBtn').click(); await sleep(60);
  ok($('#menu').style.display === 'block', 'menu: the project chip opens its menu');
  w.eval('AIRA.closeMenus()');

  /* ============ message buttons carry hover hints ============ */
  await ev('AIRA.send') === undefined;
  ev('document.querySelector("#input").value = "hello"');
  ev('AIRA.send()');
  await sleep(1200);
  const hints = $$('#msgList .bq-btn').map(b => b.getAttribute('data-hint')).filter(Boolean);
  ok(hints.length >= 2, 'hints: message buttons carry hover hints', hints.length);
  ok(hints.some(h => /copy/i.test(h)), 'hints: the copy button explains itself', hints[0]);
  ok(hints.some(h => /reference/i.test(h)), 'hints: the reference button explains itself');

  /* ============ developer log: level filter + ignore rules ============ */
  ev('AIRA.log.setDevLog(true)');
  ev('AIRA.log.log("net","info","wikipedia · ok · 120ms")');
  ev('AIRA.log.log("net","error","wikipedia · http-503")');
  ev('AIRA.log.log("api","info","chat.send · ok · 3ms")');
  const all = ev('AIRA.log.entries().length');
  ok(all >= 3, 'log: entries are recorded', all);

  ev('AIRA.log.setLogFilter({level:"error"})');
  ok(ev('AIRA.log.filteredEntries().every(e => e.level === "error")'), 'log: the level filter narrows to errors');
  ok(ev('AIRA.log.hiddenCount()') >= 2, 'log: hidden entries are counted', ev('AIRA.log.hiddenCount()'));

  ev('AIRA.log.setLogFilter({level:"all"})');
  const before = ev('AIRA.log.filteredEntries().length');
  ev('AIRA.log.addIgnore("chat.send")');
  const after = ev('AIRA.log.filteredEntries().length');
  ok(after === before - 1, 'log: an ignore rule drops matching entries', before + '→' + after);
  ok(ev('AIRA.log.filteredEntries().every(e => !e.msg.includes("chat.send"))'), 'log: the ignored entry is gone from the view');
  ok(ev('AIRA.log.getLogFilter().ignore.length') === 1, 'log: the ignore list is exposed for persistence');
  ev('AIRA.log.removeIgnore("chat.send")');
  ok(ev('AIRA.log.filteredEntries().length') === before, 'log: removing an ignore rule restores the entries');
  ok(ev('AIRA.log.addIgnore("net")') === true, 'log: an ignore rule can be added');
  ok(ev('AIRA.log.addIgnore("net")') === false, 'log: the same rule is not added twice');
  ev('AIRA.log.setLogFilter({level:"all", ignore:[]})');

  /* ============ the dev pane exposes the filter UI ============ */
  ev('AIRA.openSettings("developer")');
  await sleep(140);
  ok($$('#setPane .dev-levels .chip').length === 4, 'settings/developer: four level chips render', $$('#setPane .dev-levels .chip').length);
  ok(!!$('#setPane .dev-ign-input'), 'settings/developer: an ignore input renders');
  ev('AIRA.closeSettings()');
    assertClean('test17');
  });
});
