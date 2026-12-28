// aira · tests/ui/test18.test.ts
// Converted from test18.cjs. The assertions are unchanged; only the scaffolding moved to
// tests/helpers (see ok.ts for why failures are collected rather than thrown).

import { describe, it } from 'vitest';
import { JSDOM } from 'jsdom';
import fs from 'node:fs';
import nodeCrypto from 'node:crypto';
import { ROOT, webcryptoRef, ok, sleep, assertClean } from '../helpers/ui.js';

describe('test18 (v1.9 / Phase 0): one config, the rename, and log-only schemas', () => {
  it('test18', async () => {
// ---- test18 (v1.9 / Phase 0): one config, the rename, and log-only schemas ----




const cfg = JSON.parse(fs.readFileSync(ROOT + '/config/app.config.json', 'utf8'));
const pkg = JSON.parse(fs.readFileSync(ROOT + '/package.json', 'utf8'));


  /* ================= one configuration, one version ================= */
  ok(typeof cfg.name === 'string' && cfg.name.length > 0, 'config: the app name is defined', cfg.name);
  ok(typeof cfg.shortName === 'string' && cfg.shortName.length > 0, 'config: a short name is defined', cfg.shortName);
  ok(cfg.version === pkg.version, 'config: package.json agrees with the config version', cfg.version + ' vs ' + pkg.version);
  ok(typeof cfg.base === 'string', 'config: the base path has a home in the config');
  ok(!!cfg.frozen && cfg.frozen.dbName && cfg.frozen.backupFormat && cfg.frozen.debugNamespace,
     'config: the frozen storage/compat identifiers are declared');

  /* ================= the build consumed it ================= */
  const manifest = JSON.parse(fs.readFileSync(ROOT + '/dist/manifest.webmanifest', 'utf8'));
  ok(manifest.name === cfg.name, 'build: the manifest name comes from the config', manifest.name);
  ok(manifest.short_name === cfg.shortName, 'build: the manifest short_name comes from the config', manifest.short_name);
  ok(manifest.description === cfg.description, 'build: the manifest description comes from the config');
  ok(manifest.theme_color === cfg.themeColor && manifest.background_color === cfg.backgroundColor, 'build: the manifest colours come from the config');
  ok(manifest.start_url === '/' && manifest.scope === '/', 'build: a root build sets start_url and scope to /');
  // The icon set is GENERATED from public/icons/logo.svg (pwa-assets.config.ts), so
  // assert the properties a browser needs rather than a count that shifts when the
  // preset changes.
  const icons: any[] = Array.isArray(manifest.icons) ? manifest.icons : [];
  ok(icons.length >= 3, 'build: the manifest carries an icon set', icons.length);
  ok(icons.some(i => String(i.sizes).includes('192')), 'build: the manifest has a 192px icon', JSON.stringify(icons.map(i => i.sizes)));
  ok(icons.some(i => String(i.sizes).includes('512')), 'build: the manifest has a 512px icon');
  ok(icons.some(i => i.purpose === 'maskable'), 'build: the manifest has a maskable icon');
  ok(icons.every(i => typeof i.src === 'string' && i.src.length > 0), 'build: every icon has a src');

  const html = fs.readFileSync(ROOT + '/dist/index.html', 'utf8');
  ok(html.includes('<title>' + cfg.name), 'build: the title comes from the config', (html.match(/<title>([^<]*)/) || [])[1]);
  ok(html.includes('__APP_') === false, 'build: no config placeholder is left unreplaced in the HTML');
  ok(html.includes('content="' + cfg.description.slice(0, 40)), 'build: the meta description comes from the config');

  const sw = fs.readFileSync(ROOT + '/dist/sw.js', 'utf8');
  ok(/@@/.test(sw) === false, 'build: no unreplaced tokens in the service worker');

  /* ================= the rename reached the app, the identifiers did not ================= */
  const bundle = fs.readdirSync(ROOT + '/dist/assets').find(f => /^app\..*\.js$/.test(f));
  const appJs = fs.readFileSync(ROOT + '/dist/assets/' + bundle, 'utf8');
  ok(appJs.includes(cfg.shortName), 'rename: the app bundle carries the new short name');
  ok(!/I’m \*\*Talvaar/.test(appJs) && !/Welcome to Talvaar/.test(appJs), 'rename: no user-visible Talvaar string survives in the bundle');
  ok(appJs.includes('aira-backup'), 'rename: the frozen backup-format identifier is untouched');
  ok(/AIRA/.test(appJs), 'rename: the frozen debug namespace is untouched (the tests depend on it)');

  /* ================= the app still runs, and the schema layer is report-only ================= */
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
  const ev = e => w.eval(e);
  w.document.querySelectorAll('.modal-back,.ob-back,.tour').forEach(m => m.remove());
  ok(!!$('#input'), 'app: still boots after the config + rename change');

  ok(ev('AIRA.APP.APP_NAME') === cfg.name, 'runtime: the app reads the same config the build did');
  ok(ev('AIRA.APP.APP_VERSION') === cfg.version, 'runtime: the version has a single source');
  // Phase 6 flipped the default from 'report' to 'enforce' — repair-or-quarantine.
  ok(ev('AIRA.schema.validationMode()') === 'enforce', 'schema: runs in enforce mode by default');
  ok(ev('AIRA.schema.repairStats().mode') === 'enforce', 'schema: the repair stats report the live mode');

  /* a valid document passes */
  ev('AIRA.schema.setValidationMode("report")');
  ev('AIRA.schema.resetValidationStats()');
  const good = { chats: [], workspaces: [{ id: 'w1', name: 'Workspace', knowledge: [] }], activeWorkspaceId: 'w1', activeChatId: null, settings: {} };
  const r1 = ev('AIRA.schema.validateOnRead("profileDoc", AIRA.SHAPES.ProfileDocSchema, ' + JSON.stringify(good) + ', "test")');
  ok(JSON.stringify(r1) === JSON.stringify(good), 'schema: a valid document is returned unchanged');
  ok(ev('AIRA.schema.validationStats().issues') === 0, 'schema: a valid document raises no issue');

  /* report mode is still reachable, and still cannot corrupt — the property Phase 0
     established has to survive Phase 6 enabling enforcement */
  /* a broken document is REPORTED but returned byte-identical — the whole point of report mode */
  const bad = { chats: 'not-an-array', workspaces: [{ id: 5 }], settings: 42 };
  const r2 = ev('AIRA.schema.validateOnRead("profileDoc", AIRA.SHAPES.ProfileDocSchema, ' + JSON.stringify(bad) + ', "test")');
  ok(JSON.stringify(r2) === JSON.stringify(bad), 'schema: a broken document is returned UNCHANGED (report mode cannot corrupt)');
  const st = ev('AIRA.schema.validationStats()');
  ok(st.issues >= 1, 'schema: the problem is counted', st.issues);
  ok(st.byShape.profileDoc >= 1, 'schema: issues are attributed to a shape');
  ok(typeof st.lastIssue === 'string' && st.lastIssue.includes('profileDoc'), 'schema: the last issue is recorded for the dev panel', st.lastIssue);

  /* a validator that throws must not break a read */
  const weird = { get chats() { throw new Error('boom'); } };
  let threw = false;
  try { ev('AIRA.schema.validateOnRead("profileDoc", AIRA.SHAPES.ProfileDocSchema, ' + JSON.stringify({}) + ', "test")'); } catch (e) { threw = true; }
  ok(threw === false, 'schema: validation never throws into the read path');

  /* the encrypted envelope is recognised, so locked profiles are skipped */
  ok(ev('AIRA.SHAPES.isEncryptedShape({enc:1,iv:"a",ct:"b"})') === true, 'schema: an encrypted envelope is recognised');
  ok(ev('AIRA.SHAPES.isEncryptedShape(' + JSON.stringify(good) + ')') === false, 'schema: a plain document is not mistaken for an envelope');

  /* a corrupt STORED document must not stop the app from loading it */
  ev('AIRA.schema.resetValidationStats()');
  const key = ev('AIRA.profiles.stateKeyFor(AIRA.profiles.activeProfileId())');
  await w.eval('(async () => { await AIRA.Store.set("kv", ' + JSON.stringify(key) + ', { chats: "broken", workspaces: [], activeWorkspaceId: null }); })()');
  const loaded = await w.eval('(async () => { const d = await AIRA.profiles.loadProfileDoc(AIRA.profiles.activeProfileId()); return JSON.stringify(d); })()');
  ok(JSON.parse(loaded).chats === 'broken', 'schema: a corrupt stored document is returned as-is, not nulled', loaded.slice(0, 60));
  ok(ev('AIRA.schema.validationStats().issues') >= 1, 'schema: the corrupt read was reported');
    assertClean('test18');
  });
});
