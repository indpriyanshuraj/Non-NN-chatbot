// aira · tests/ui/test19.test.ts
// Converted from test19.cjs. The assertions are unchanged; only the scaffolding moved to
// tests/helpers (see ok.ts for why failures are collected rather than thrown).

import { describe, it } from 'vitest';
import { JSDOM } from 'jsdom';
import fs from 'node:fs';
import nodeCrypto from 'node:crypto';
import { ROOT, webcryptoRef, ok, sleep, assertClean } from '../helpers/ui.js';

describe('test19 (v1.11 / Phase 3): permissions, notification gates, the PWA guard', () => {
  it('test19', async () => {
// ---- test19 (v1.11 / Phase 3): permissions, notification gates, the PWA guard ----





  /* ================= the permission registry ================= */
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
  ok(!!$('#input'), 'app: boots with the permissions layer present');

  const reg = ev('JSON.stringify(AIRA.permissions.PERMISSIONS.map(p => ({id:p.id, why:!!p.why, when:!!p.when})))');
  const perms = JSON.parse(reg);
  ok(perms.length === 4, 'permissions: four capabilities declared', perms.length);
  ok(perms.every(p => p.why && p.when), 'permissions: each says why it is needed AND when it is asked for');
  ok(perms.some(p => p.id === 'notifications') && perms.some(p => p.id === 'persistent-storage') &&
     perms.some(p => p.id === 'microphone') && perms.some(p => p.id === 'clipboard-write'),
     'permissions: notifications, storage, microphone and clipboard are all registered');

  /* reading state must never trigger a prompt */
  await w.eval('(async () => { for (const p of AIRA.permissions.PERMISSIONS) await AIRA.permissions.permissionState(p.id); })()');
  ok(ev('AIRA.permissions.permissionRequestCount()') === 0, 'permissions: reading state requests nothing');
  const report = JSON.parse(await w.eval('(async () => JSON.stringify(await AIRA.permissions.permissionReport()))()'));
  ok(report.length === 4 && report.every(r => typeof r.state === 'string'), 'permissions: the report carries a live state per capability');

  /* ================= the three notification gates ================= */
  ok(ev('AIRA.notify.notifySettings().enabled') === false, 'notify: off by default');
  ok(ev('AIRA.notify.canNotify()') === false, 'notify: cannot notify while off');

  // gate 1 — the user has not switched it on
  ev('AIRA.state.settings.notify = { enabled: false, task: true, error: true, update: true }');
  ok((await w.eval('(async () => await AIRA.notify.notify("task","Aira","x"))()')) === false,
     'notify: refused when the user has not switched it on');

  // gate 3 — the tab is visible (jsdom reports "visible"), so nothing is shown
  ev('AIRA.state.settings.notify = { enabled: true, task: true, error: true, update: true }');
  ok(ev('AIRA.notify.canNotify()') === true || typeof Notification === 'undefined',
     'notify: enabled in settings is reflected');
  const whileVisible = await w.eval('(async () => await AIRA.notify.notify("task","Aira","x"))()');
  ok(whileVisible === false, 'notify: suppressed while the tab is in the foreground (never notify about what you are watching)');

  // per-kind switches are honoured independently
  const cfg = JSON.parse(ev('JSON.stringify(AIRA.notify.setNotifySettings({ error: false }))'));
  ok(cfg.error === false && cfg.task === true, 'notify: each kind has its own switch', JSON.stringify(cfg));

  /* ================= the PWA guard ================= */
  ok(ev('AIRA.pwa.isOnboardingDone()') === false, 'pwa: the guard starts closed');
  ok(ev('AIRA.pwa.pwaStatus().needRefresh') === false, 'pwa: no update pending initially');
  ok(ev('AIRA.pwa.pwaStatus().installAvailable') === false, 'pwa: no install offer initially');
  ev('AIRA.pwa.setOnboardingDone(true)');
  ok(ev('AIRA.pwa.isOnboardingDone()') === true, 'pwa: the guard can be released');

  /* ================= the settings surface ================= */
  ev('AIRA.openSettings("permissions")');
  await sleep(200);
  ok($$('#setPane .p-tog').length >= 4, 'settings/permissions: the notification toggles render', $$('#setPane .p-tog').length);
  ok(!!$('#setPane .perm-list'), 'settings/permissions: the permission registry renders');
  const rows = $$('#setPane .perm-row').length;
  ok(rows === 4, 'settings/permissions: every capability is listed with its state', rows);
  ev('AIRA.closeSettings()');
    assertClean('test19');
  });
});
