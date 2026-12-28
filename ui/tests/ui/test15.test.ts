// aira · tests/ui/test15.test.ts
// Converted from test15.cjs. The assertions are unchanged; only the scaffolding moved to
// tests/helpers (see ok.ts for why failures are collected rather than thrown).

import { describe, it } from 'vitest';
import { JSDOM } from 'jsdom';
import fs from 'node:fs';
import { ROOT, webcryptoRef, ok, sleep, assertClean } from '../helpers/ui.js';

describe('test15 (v1.6): z-scale, lock hardening, plugin split, net layer, retrieval', () => {
  it('test15', async () => {
// ---- test15 (v1.6): z-scale, lock hardening, plugin split, net layer, retrieval ----






const HTML = fs.readFileSync(ROOT + '/dist/aira-standalone.html', 'utf8');

/* ---------- structural: the z-index scale is ordered ---------- */
const rootVars = (() => {
  const m = HTML.match(/:root\{([\s\S]*?)\}/);
  const out = {};
  if (m) for (const line of m[1].split(';')) {
    const kv = line.split(':');
    if (kv.length === 2 && kv[0].trim().startsWith('--z-')) out[kv[0].trim()] = parseInt(kv[1].trim(), 10);
  }
  return out;
})();


  ok(rootVars['--z-dialog'] > rootVars['--z-page'], 'z-scale: dialogs sit ABOVE the settings page (the overlap bug)', JSON.stringify(rootVars));
  ok(rootVars['--z-toast'] > rootVars['--z-dialog'], 'z-scale: toasts sit above dialogs');
  ok(rootVars['--z-palette'] > rootVars['--z-page'], 'z-scale: the palette sits above the settings page');
  ok(rootVars['--z-lock'] > rootVars['--z-toast'], 'z-scale: the lock screen sits above everything');
  ok(!/z-index:\s*\d\d\b/.test(HTML.replace(/--z-[a-z]+:\s*\d+/g, '')), 'z-scale: no stray hard-coded z-indexes left');

  const dom = new JSDOM(HTML, {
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
  w.document.querySelectorAll('.modal-back').forEach(m => m.remove());

  /* ================= lock hardening ================= */
  const prof = await ev('AIRA.profiles.createProfile("Locked2")');
  await ev('AIRA.profiles.switchProfile("' + prof.id + '")');
  ev('AIRA.profiles.applyProfileDoc(AIRA.profiles.activeProfile(), null)');

  // biometric mode must NOT be openable from the password form
  await ev('AIRA.profiles.updateProfile("' + prof.id + '", { auth: { mode: "biometric" } })');
  const bioBypass = await ev('AIRA.profiles.unlock(AIRA.profiles.activeProfile(), "", "")');
  ok(bioBypass.ok === false, 'lock: a biometric profile cannot be opened from the password form (bypass closed)', JSON.stringify(bioBypass));

  /* Phase G: there is no verifier to check, so a profile that SAYS password but has no
     ciphertext on disk refuses rather than waving anyone through. */
  await ev('AIRA.profiles.updateProfile("' + prof.id + '", { auth: { mode: "password" } })');
  const failOpen = await ev('AIRA.profiles.unlock(AIRA.profiles.activeProfile(), "anything", "")');
  ok(failOpen.ok === false, 'lock: password mode with nothing encrypted FAILS CLOSED', JSON.stringify(failOpen));

  // biometric enrollment requires a password AND 2FA — checked in that order
  await ev('AIRA.profiles.updateProfile("' + prof.id + '", { auth: { mode: "none" } })');
  const gate0 = await ev('AIRA.profiles.canEnrollBiometric(AIRA.profiles.activeProfile())');
  ok(gate0.ok === false && /password/i.test(gate0.error), 'lock: biometrics need a password first', JSON.stringify(gate0));
  /* set a real password: the gate and the second factor both read the DOCUMENT now */
  await ev('AIRA.profiles.setPassword("' + prof.id + '", "pw123")');
  const gate1 = await ev('AIRA.profiles.canEnrollBiometric(AIRA.profiles.activeProfile())');
  ok(gate1.ok === false && /two-factor/i.test(gate1.error), 'lock: biometrics also need 2FA', JSON.stringify(gate1));
  /* the second factor lives in the DOCUMENT now, so it is set there */
  await ev('AIRA.profiles.setSecondFactor("' + prof.id + '", { enabled: true, secret: "JBSWY3DPEHPK3PXP", digits: 6, period: 30, hash: "SHA-1" })');
  const gate2 = await ev('AIRA.profiles.canEnrollBiometric(AIRA.profiles.activeProfile())');
  ok(gate2.ok === true, 'lock: with password + 2FA, biometric enrollment is allowed', JSON.stringify(gate2));

  /* Phase G: recovery codes come from the TWO-FACTOR setup, not from setting a password,
     and they live inside the encrypted document. They replace the CODE — never the
     password, which is still what decrypts. */
  ok((await ev('AIRA.profiles.recoveryCount()')) === 0, 'lock: setting a password mints NO recovery codes');
  const minted = await ev('AIRA.profiles.setSecondFactor("' + prof.id + '", { enabled: true, secret: "JBSWY3DPEHPK3PXP", digits: 6, period: 30, hash: "SHA-1" }, { mintRecovery: true })');
  ok(minted && Array.isArray(minted.recoveryCodes) && minted.recoveryCodes.length === 10, 'lock: ten recovery codes are minted with two-factor', minted && minted.recoveryCodes && minted.recoveryCodes.length);
  ok((await ev('AIRA.profiles.recoveryCount()')) === 10, 'lock: the count is read from the document');

  ev('AIRA.profiles.lock()');
  const code = minted.recoveryCodes[0];
  const alone = await ev('AIRA.profiles.unlock(AIRA.profiles.activeProfile(), "", "", "' + code + '")');
  ok(alone.ok === false, 'lock: a recovery code ALONE does not unlock — the password still decrypts');
  const withCode = await ev('AIRA.profiles.unlock(AIRA.profiles.activeProfile(), "pw123", "", "' + code + '")');
  ok(withCode.ok === true && withCode.recoveryUsed === true, 'lock: password + recovery code unlocks', JSON.stringify(withCode));
  ok((await ev('AIRA.profiles.recoveryCount()')) === 9, 'lock: the code is consumed');
  ev('AIRA.profiles.lock()');
  const reused = await ev('AIRA.profiles.unlock(AIRA.profiles.activeProfile(), "pw123", "", "' + code + '")');
  ok(reused.ok === false, 'lock: a used recovery code is refused', JSON.stringify(reused));
  const badCode = await ev('AIRA.profiles.unlock(AIRA.profiles.activeProfile(), "pw123", "", "AAAA-BBBB-CCCC")');
  ok(badCode.ok === false, 'lock: an invented recovery code is refused');

  /* With two-factor ON, the password alone correctly cannot finish the unlock. */
  const pwWithTf = await ev('AIRA.profiles.unlock(AIRA.profiles.activeProfile(), "pw123", "")');
  ok(pwWithTf.ok === false && pwWithTf.needsTotp === true,
    'lock: with two-factor on, the password alone asks for the code', JSON.stringify(pwWithTf));

  /* Still locked. Get in with a second recovery code to turn two-factor off, and then
     the password alone is enough again. */
  await ev('AIRA.profiles.unlock(AIRA.profiles.activeProfile(), "pw123", "", "' + minted.recoveryCodes[1] + '")');
  await ev('AIRA.profiles.setSecondFactor("' + prof.id + '", { enabled: false })');
  ev('AIRA.profiles.lock()');
  const okPw = await ev('AIRA.profiles.unlock(AIRA.profiles.activeProfile(), "pw123", "")');
  ok(okPw.ok === true, 'lock: with two-factor off, the password alone unlocks', JSON.stringify(okPw));

  // the session watcher extends on activity
  ok(ev('AIRA.profiles.sessionRemaining()') > 0, 'lock: an unlocked session has time left');
  ev('AIRA.profiles.touch()');
  ok(ev('AIRA.profiles.sessionRemaining()') > 0, 'lock: activity extends the session');

  /* ================= plugin split ================= */
  const appInfo = ev('AIRA.pluginInfo()');
  ok(appInfo.length >= 6 && appInfo.every(p => typeof p.enabled === 'boolean'), 'plugins: app plugins still listed', appInfo.length);
  ok(ev('AIRA.CATEGORIES.length') >= 8, 'marketplace: categories are declared even when empty', ev('AIRA.CATEGORIES.length'));
  ok(ev('AIRA.CATALOG.length') >= 5, 'marketplace: the catalog has entries', ev('AIRA.CATALOG.length'));
  ok(ev('AIRA.CATEGORIES.some(c => c.id === "docs")'), 'marketplace: a Documents category exists (populated later)');
  ok(ev('AIRA.CATALOG.every(e => e.provides.length && e.provides.every(f => !!f.tool))'), 'marketplace: every entry declares its functions');

  // every catalog function maps to a real registry tool
  const allTools = await call('tools.list', { pageSize: 200 });
  const toolNames = allTools.result.items.map(t => t.name);
  const declared = ev('AIRA.CATALOG.filter(e => !e.placeholder).flatMap(e => e.provides.map(f => f.tool))');
  const missing = declared.filter(n => !toolNames.includes(n));
  ok(missing.length === 0, 'marketplace: every installable function exists in the tool registry', missing.join(','));
  ok(ev('AIRA.CATALOG.filter(e => e.placeholder).length') === 0, 'marketplace: docs/media entries are skipped for now (no placeholder clutter)');
  ok(ev('AIRA.CATEGORIES.some(c => c.id === "docs") && AIRA.CATEGORIES.some(c => c.id === "media")'), 'marketplace: the Documents and Media categories still exist, empty');

  // install / uninstall changes availability
  ok(ev('AIRA.toolPlugins.isInstalled("web-knowledge")') === true, 'marketplace: default plugins start installed');
  ok(ev('AIRA.toolPlugins.isInstalled("web-facts")') === false, 'marketplace: non-default plugins start uninstalled');
  ev('AIRA.toolPlugins.uninstall("web-knowledge")');
  ok(ev('AIRA.toolPlugins.isFunctionAllowed("lookup_encyclopedia")') === false, 'marketplace: uninstalling revokes its functions');
  ev('AIRA.toolPlugins.install("web-knowledge")');
  ok(ev('AIRA.toolPlugins.isFunctionAllowed("lookup_encyclopedia")') === true, 'marketplace: reinstalling restores them');

  // per-function deny is independent of install
  ev('AIRA.toolPlugins.setFunction("lookup_encyclopedia", false)');
  ok(ev('AIRA.toolPlugins.isInstalled("web-knowledge")') === true && ev('AIRA.toolPlugins.isFunctionAllowed("lookup_encyclopedia")') === false,
    'marketplace: a single function can be denied while the plugin stays installed');
  const denied = await call('tools.call', { name: 'lookup_encyclopedia', args: { query: 'x' } });
  ok(denied.ok === false && denied.error.code === 'unavailable', 'marketplace: a denied tool is refused at call time', JSON.stringify(denied).slice(0, 120));
  const listAfter = await call('tools.list', { pageSize: 200 });
  const enc = listAfter.result.items.find(t => t.name === 'lookup_encyclopedia');
  ok(enc.available === false && enc.missing.includes('permission'), 'marketplace: the tool list marks it unavailable for permission', JSON.stringify(enc.missing));
  ev('AIRA.toolPlugins.setFunction("lookup_encyclopedia", true)');
  ok(ev('AIRA.toolPlugins.isFunctionAllowed("lookup_encyclopedia")') === true, 'marketplace: re-allowing works');

  // core tools have no owner and are always allowed
  ok(ev('AIRA.toolPlugins.ownerOfTool("math")') === null, 'marketplace: a core tool has no owning plugin');
  ok(ev('AIRA.toolPlugins.isFunctionAllowed("math")') === true, 'marketplace: core tools are always allowed');

  /* ================= net layer ================= */
  ev('AIRA.net.setConsent(false)');
  const noConsent = await ev('AIRA.net.netGet("https://en.wikipedia.org/w/api.php?x=1", { provider: "wikipedia" })');
  ok(noConsent.ok === false && noConsent.meta.code === 'no-consent', 'net: refuses to fetch without consent', JSON.stringify(noConsent.meta));
  const offList = await call('tools.list', { pageSize: 200 });
  const encOff = offList.result.items.find(t => t.name === 'lookup_encyclopedia');
  /* Phase F: the reason is PLAIN TEXT, not a raw capability name — 'web-off' when web
     access is switched off, 'offline' when the device is. */
  ok(encOff.available === false && encOff.missing.includes('web-off'),
    'net: a web tool reports a plain reason (web access is off), not a capability name', JSON.stringify(encOff.missing));
  ok(!encOff.missing.includes('net.web'), 'net: and no raw capability name leaks into the reason');

  ev('AIRA.net.setConsent(true)');
  let calls = [];
  w.fetch = async (url, opts) => {
    calls.push(String(url));
    return { ok: true, status: 200, json: async () => ({ hello: 'world', n: calls.length }) };
  };
  const r1 = await ev('AIRA.net.netGet("https://example.test/a", { provider: "wikipedia", ttlMs: 60000 })');
  ok(r1.ok && r1.data.hello === 'world' && r1.meta.cached === false, 'net: a successful fetch returns data + meta', JSON.stringify(r1.meta));
  const r2 = await ev('AIRA.net.netGet("https://example.test/a", { provider: "wikipedia", ttlMs: 60000 })');
  ok(r2.ok && r2.meta.cached === true && calls.length === 1, 'net: the second call is served from cache', calls.length + ' fetch(es)');

  w.fetch = async () => ({ ok: false, status: 429, json: async () => ({}) });
  const limited = await ev('AIRA.net.netGet("https://example.test/b", { provider: "wikipedia" })');
  ok(limited.ok === false && limited.meta.code === 'rate-limited' && limited.meta.retryInMs > 0, 'net: a 429 is reported with a retry window', JSON.stringify(limited.meta));
  const cooling = ev('AIRA.ratelimit.canCall("wikipedia")');
  ok(cooling.ok === false && cooling.reason === 'cooldown', 'net: a 429 puts the provider in cooldown', JSON.stringify(cooling));

  ev('AIRA.ratelimit.resetLimits()');
  w.fetch = (url, opts) => new Promise((res, rej) => {
    const t = setTimeout(() => res({ ok: true, status: 200, json: async () => ({}) }), 5000);
    if (opts && opts.signal) opts.signal.addEventListener('abort', () => { clearTimeout(t); const e = new Error('aborted'); e.name = 'AbortError'; rej(e); });
  });
  const to = await ev('AIRA.net.netGet("https://example.test/slow", { provider: "pypi", timeoutMs: 60 })');
  ok(to.ok === false && to.meta.code === 'timeout', 'net: a slow request is aborted at the timeout', JSON.stringify(to.meta));

  ev('AIRA.ratelimit.resetLimits()');
  w.fetch = async () => { throw new Error('down'); };
  const down = await ev('AIRA.net.netGet("https://example.test/c", { provider: "openlibrary" })');
  ok(down.ok === false && down.meta.code === 'network', 'net: a network error is reported, not thrown', JSON.stringify(down.meta));

  // no credentials, no referrer
  ev('AIRA.ratelimit.resetLimits()');
  let lastOpts = null;
  w.fetch = async (url, opts) => { lastOpts = opts; return { ok: true, status: 200, json: async () => ({}) }; };
  await ev('AIRA.net.netGet("https://example.test/d", { provider: "openalex" })');
  ok(lastOpts && lastOpts.credentials === 'omit' && lastOpts.referrerPolicy === 'no-referrer', 'net: requests carry no credentials and no referrer', JSON.stringify(lastOpts && { c: lastOpts.credentials, r: lastOpts.referrerPolicy }));

  /* ================= retrieval contract ================= */
  ev('AIRA.ratelimit.resetLimits()');
  ev('AIRA.toolPlugins.install("text-diff")');
  const longText = Array.from({ length: 40 }, (_, i) => 'Paragraph ' + i + ': the quick brown fox jumps over the lazy dog, mentioning graphene on line ' + i + '.').join('\n\n');
  w.fetch = async () => ({ ok: true, status: 200, json: async () => ({ query: { search: [{ title: 'Graphene' }] }, query2: 1 }) });
  // stub the encyclopedia path directly through the tool impl
  const snip = await ev('AIRA.api("tools.call", { name: "text_diff", args: { originalText: "a\\nb\\nc", modifiedText: "a\\nX\\nc" }, retrieval: { mode: "snippet", topK: 2 } })');
  ok(snip.ok && Array.isArray(snip.result.result.passages) && snip.result.result.raw === null, 'retrieval: snippet mode returns passages and NO raw', JSON.stringify({ p: snip.result.result.passages.length, raw: snip.result.result.raw }));
  const full = await ev('AIRA.api("tools.call", { name: "text_diff", args: { originalText: "a\\nb\\nc", modifiedText: "a\\nX\\nc" }, retrieval: { mode: "full", maxChars: 12 } })');
  ok(full.ok && typeof full.result.result.raw === 'string' && full.result.result.raw.length <= 12, 'retrieval: full mode returns the bounded raw payload', JSON.stringify(full.result.result.raw));
  ok(full.result.result.retrieval.truncated === true, 'retrieval: truncation is reported');
  const nosynth = await ev('AIRA.api("tools.call", { name: "text_diff", args: { originalText: "a\\nb", modifiedText: "a\\nc" }, retrieval: { synthesize: false } })');
  ok(nosynth.ok && nosynth.result.result.retrieval.synthesize === false, 'retrieval: synthesize can be switched off for a future model');

  /* ================= rag primitives ================= */
  const chunks = ev('AIRA.chunkText("alpha beta\\n\\n" + "gamma delta\\n\\n" + "epsilon zeta", "plain")');
  ok(Array.isArray(chunks) && chunks.length === 3, 'rag: plain text chunks on blank lines', chunks.length);
  const ranked = ev('AIRA.rank("gamma", AIRA.chunkText("alpha beta\\n\\ngamma delta\\n\\nepsilon zeta", "plain"), 1)');
  ok(ranked.length === 1 && /gamma/.test(ranked[0].text), 'rag: BM25 ranks the relevant chunk first', JSON.stringify(ranked[0] && ranked[0].text));
  const mdChunks = ev('AIRA.chunkText("# One\\nbody one\\n\\n## Two\\nbody two", "markdown")');
  ok(mdChunks.length >= 2 && mdChunks.some(c => c.heading === 'Two'), 'rag: markdown chunks on headings', JSON.stringify(mdChunks.map(c => c.heading)));

  /* ================= own-implementation tools ================= */
  const d = ev('AIRA.textDiff({ originalText: "a\\nb\\nc", modifiedText: "a\\nX\\nc" })');
  ok(/1 line\(s\) added, 1 removed/.test(d.output), 'tools: text_diff counts insertions and deletions', d.output.slice(0, 60));
  const pt = ev('AIRA.textPatch({ text: "a b a b", find: "a", replace: "x" })');
  ok(/2/.test(pt.output) && pt.raw === 'x b x b', 'tools: text_patch replaces all occurrences', pt.raw);

  /* ================= the /web command exists ================= */
  const cmds = ev('AIRA.COMMANDS.map(c => c.cmd)');
  ok(cmds.includes('/web'), 'command: /web is offered in the composer popup', cmds.join(','));
  ok(ev('AIRA.consentGiven()') === true, 'consent: reported once given');
  ev('AIRA.net.setConsent(false)');
  ok(ev('AIRA.consentGiven()') === false, 'consent: can be revoked');
    assertClean('test15');
  });
});
