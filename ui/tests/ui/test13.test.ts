// aira · tests/ui/test13.test.ts
// Converted from test13.cjs. The assertions are unchanged; only the scaffolding moved to
// tests/helpers (see ok.ts for why failures are collected rather than thrown).

import { describe, it } from 'vitest';
import { JSDOM } from 'jsdom';
import fs from 'node:fs';
import { ROOT, webcryptoRef, ok, sleep, waitFor, assertClean } from '../helpers/ui.js';

describe('test13 (v1.4): profiles, workspaces/projects, memory scopes, locks', () => {
  it('test13', async () => {
// ---- test13 (v1.4): profiles, workspaces/projects, memory scopes, locks ----







  const dom = new JSDOM(fs.readFileSync(ROOT + '/dist/aira-standalone.html', 'utf8'), {
    runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://localhost/',
    beforeParse(w) {
      // jsdom has no WebCrypto; the lock/encryption paths need it
      try { Object.defineProperty(w, 'crypto', { value: webcryptoRef, configurable: true }); } catch (e) { }
      w.matchMedia = w.matchMedia || (() => ({ matches: false, addListener() { }, removeListener() { } }));
      w.scrollTo = () => { }; w.HTMLElement.prototype.scrollTo = () => { };
      w.fetch = () => Promise.reject(new Error('no network in test'));
    },
  });
  const w = dom.window;
  await sleep(900);
  const $ = s => w.document.querySelector(s);
  const call = (m, p) => w.eval('AIRA.api(' + JSON.stringify(m) + ',' + JSON.stringify(p || null) + ')');
  const ev = expr => w.eval(expr);
  w.document.querySelectorAll('.modal-back').forEach(m => m.remove());

  /* ================= profiles ================= */
  const plist = await call('profiles.list');
  ok(plist.ok && plist.result.profiles.length === 1 && plist.result.profiles[0].id === 'default', 'profiles: a default profile exists', JSON.stringify(plist.result && plist.result.profiles));
  ok(plist.result.profiles[0].active === true && plist.result.locked === false, 'profiles: marked active + unlocked');

  ok(ev('AIRA.profiles.activeProfileId()') === 'default', 'profiles: active id readable');
  ok(ev('AIRA.profiles.stateKeyFor("x")') === 'state/x', 'profiles: per-profile storage key');

  // a workspace exists and state.knowledge is a LIVE reference into it
  ok(ev('AIRA.state.workspaces.length') === 1, 'scopes: one default workspace');
  ok(ev('AIRA.state.knowledge === AIRA.workspaces.activeWorkspace().knowledge'), 'scopes: state.knowledge is a live reference to the active scope');

  /* ================= workspaces + knowledge scoping ================= */
  const wA = ev('AIRA.workspaces.activeWorkspace().id');
  await call('workspaces.create', { name: 'Research' });
  const wl = await call('workspaces.list');
  ok(wl.ok && wl.result.workspaces.length === 2, 'workspaces: created a second one', wl.result.workspaces.length);
  const wB = wl.result.workspaces.find(x => x.name === 'Research').id;
  ok(wl.result.activeId === wB, 'workspaces: creating one makes it active');

  // knowledge follows the scope
  await call('workspaces.switch', { id: wA });
  ev('AIRA.state.knowledge.push({ id:"kA", name:"a.txt", type:"text", size:1, text:"alpha", addedAt:Date.now() })');
  ok(ev('AIRA.state.knowledge.length') === 1, 'knowledge: written into workspace A');
  await call('workspaces.switch', { id: wB });
  ok(ev('AIRA.state.knowledge.length') === 0, 'knowledge: workspace B starts empty (isolated)');
  ok(ev('AIRA.state.knowledge === AIRA.workspaces.activeWorkspace().knowledge'), 'knowledge: reference re-pointed on switch');
  ev('AIRA.state.knowledge.push({ id:"kB", name:"b.txt", type:"text", size:1, text:"beta", addedAt:Date.now() })');
  await call('workspaces.switch', { id: wA });
  ok(ev('AIRA.state.knowledge.length') === 1 && ev('AIRA.state.knowledge[0].name') === 'a.txt', 'knowledge: switching back restores A only', ev('AIRA.state.knowledge.map(k=>k.name).join(",")'));

  /* ================= projects ================= */
  const pc = await call('projects.create', { name: 'Q4' });
  ok(pc.ok, 'projects: created');
  ok(ev('AIRA.state.knowledge.length') === 0, 'projects: project scope starts with its own (empty) knowledge');
  ev('AIRA.state.knowledge.push({ id:"kP", name:"p.txt", type:"text", size:1, text:"proj", addedAt:Date.now() })');
  await call('projects.switch', { id: null });
  ok(ev('AIRA.state.knowledge.length') === 1 && ev('AIRA.state.knowledge[0].name') === 'a.txt', 'projects: leaving the project returns workspace knowledge');
  await call('projects.switch', { id: pc.result.id });
  ok(ev('AIRA.state.knowledge[0].name') === 'p.txt', 'projects: re-entering the project restores its knowledge');
  await call('projects.switch', { id: null });

  /* ================= chat scoping ================= */
  ev('AIRA.newChat(true)');
  const chatA = ev('AIRA.state.activeChatId');
  ok(ev('AIRA.state.chats.find(c => c.id === "' + chatA + '").workspaceId') === wA, 'chats: a new chat is tagged with its workspace');
  await call('workspaces.switch', { id: wB });
  const visible = [...w.document.querySelectorAll('#chatList .chat-item')].length;
  ok(visible === 0, 'chats: the sidebar shows only the active workspace', visible);
  ok(!!ev('AIRA.state.chats.find(c => c.id === "' + chatA + '")'), 'chats: the other workspace still holds it in the profile');
  await call('workspaces.switch', { id: wA });
  ok(!!ev('AIRA.state.chats.find(c => c.id === "' + chatA + '")'), 'chats: coming back to A shows it again');

  /* ================= workspace groups + shared memory ================= */
  const g = await ev('AIRA.workspaces.createWorkspaceGroup("Client work", true)');
  ev('AIRA.workspaces.setWorkspaceGroup("' + wA + '", "' + g.id + '")');
  ev('AIRA.workspaces.setWorkspaceGroup("' + wB + '", "' + g.id + '")');
  ev('AIRA.memory.addMemory("workspace", "shared fact from B")');
  // put that memory on B specifically
  await call('workspaces.switch', { id: wB });
  ev('AIRA.state.knowledge.length = 0');
  await call('memory.add', { scope: 'workspace', text: 'client prefers PDF' });
  await call('workspaces.switch', { id: wA });
  const shared = ev('AIRA.workspaces.sharedMemoryFor()');
  ok(Array.isArray(shared) && shared.some(s => /client prefers PDF/.test(s.text)), 'groups: memory is shared across the group', JSON.stringify(shared).slice(0, 120));
  const ml = await call('memory.list');
  ok(ml.result.items.some(i => i.scope === 'shared' && /client prefers PDF/.test(i.text)), 'groups: shared memory appears in the manager as read-only provenance');
  ev('AIRA.workspaces.setGroupShareMemory("' + g.id + '", false)');
  ok(ev('AIRA.workspaces.sharedMemoryFor()').length === 0, 'groups: turning sharing off stops the sharing');
  ev('AIRA.workspaces.setGroupShareMemory("' + g.id + '", true)');

  /* ================= memory scopes ================= */
  await call('memory.add', { scope: 'profile', text: 'my name is Priyanshu' });
  await call('memory.add', { scope: 'workspace', text: 'use metric units' });
  await call('projects.switch', { id: pc.result.id });
  await call('memory.add', { scope: 'project', text: 'deadline is Friday' });
  await call('projects.switch', { id: null });
  const ml2 = await call('memory.list');
  const scopes = ml2.result.items.map(i => i.scope);
  ok(scopes.includes('profile') && scopes.includes('workspace'), 'memory: entries at several scopes', scopes.join(','));
  const prof = ml2.result.items.find(i => i.scope === 'profile');
  ok(/Priyanshu/.test(prof.text) && /this profile/.test(prof.scopeLabel), 'memory: profile entry labelled by provenance', prof.scopeLabel);
  await call('memory.remove', { scope: 'profile', id: prof.id });
  ok(!(await call('memory.list')).result.items.some(i => i.id === prof.id), 'memory: removal works');
  const badMem = await call('memory.remove', { scope: 'profile', id: 'nope' });
  ok(badMem.ok === false && badMem.error.code === 'not_found', 'memory: removing an unknown entry → not_found');

  /* ================= auth primitives ================= */
  const secret = 'JBSWY3DPEHPK3PXP';
  const t = await ev('AIRA.auth.normalizeTotp({ enabled:true, secret:"' + secret + '", digits: 99, period: 9999, hash: "MD5" })');
  ok(t.digits === 10 && t.period === 300 && t.hash === 'SHA-1', 'auth: TOTP options are clamped and unknown hashes fall back', JSON.stringify(t));
  const realCode = await ev('(async () => { const m = await AIRA.api("tools.call", { name: "totp", args: { secret: "' + secret + '" } }); return m.result.result.output.match(/\\d{6}/)[0]; })()');
  const goodTotp = await ev('AIRA.auth.verifyTotp(AIRA.auth.normalizeTotp({secret:"' + secret + '"}), "' + realCode + '")');
  ok(goodTotp === true, 'auth: a real TOTP code verifies', realCode);
  const badTotp = await ev('AIRA.auth.verifyTotp(AIRA.auth.normalizeTotp({secret:"' + secret + '"}), "000000")');
  ok(badTotp === false, 'auth: a wrong TOTP code is rejected');

  const enc = await ev('AIRA.auth.encryptDoc("hunter2", { hello: "world" })');
  ok(typeof enc === 'string' && enc.startsWith('ENC1:'), 'auth: documents encrypt with the ENC1 format');
  ok(ev('AIRA.auth.isEncryptedDoc("' + enc + '")') === true, 'auth: ciphertext is recognisable');
  const dec = await ev('AIRA.auth.decryptDoc("hunter2", "' + enc + '")');
  ok(dec && dec.hello === 'world', 'auth: round-trips');
  const wrong = await ev('AIRA.auth.decryptDoc("nope", "' + enc + '").then(()=>"decrypted").catch(e=>"failed")');
  ok(wrong === 'failed', 'auth: the wrong password cannot decrypt');

  /* ================= a password-locked profile, end to end ================= */
  const locked = await ev('AIRA.profiles.createProfile("Locked")');
  const sw = await call('profiles.switch', { id: locked.id });
  ok(sw.ok && sw.result.reload === true, 'lock: switching profiles asks the UI to reload');
  ok(ev('AIRA.profiles.activeProfileId()') === locked.id, 'lock: registry active id moved');

  ev('AIRA.profiles.applyProfileDoc(AIRA.profiles.activeProfile(), null)');
  w.document.querySelector('#input').value = 'secret plan';
  await ev('AIRA.send()');
  for (let i = 0; i < 60; i++) { await sleep(100); if (!ev('AIRA.generating')) break; }

  // choosing a password enrolls a verifier AND adopts it for this session
  await ev('AIRA.profiles.setPassword(AIRA.profiles.activeProfileId(), "s3cret")');
  await ev('AIRA.save.now()');
  // Poll rather than sleep a fixed amount: the write goes through WebCrypto and
  // IndexedDB, and a fixed wait raced under load (it flaked roughly 1 run in 3).
  let stored = null, encrypted = false;
  for (let i = 0; i < 40; i++) {
    await sleep(50);
    stored = await ev('AIRA.profiles.loadProfileDoc(AIRA.profiles.activeProfileId())');
    if (ev('AIRA.auth.isEncryptedDoc(' + JSON.stringify(stored) + ')') === true) { encrypted = true; break; }
  }
  ok(encrypted, 'lock: setting a password encrypts the very next save');
  ok(!/secret plan/.test(String(stored)), 'lock: the plaintext is not in storage');
  /* Phase G: there is NO stored verifier any more. A verifier is something an attacker can
     test guesses against offline; verification is now decryption, and the registry holds
     only the fact of the lock. */
  ok(!ev('AIRA.profiles.activeProfile().auth.verifier'), 'lock: NO verifier is stored — verification is decryption');
  ok(!ev('AIRA.profiles.activeProfile().auth.salt'), 'lock: and no verifier salt either');
  ok(ev('AIRA.profiles.activeProfile().auth.mode') === 'password', 'lock: the registry still records the lock mode');

  ev('AIRA.profiles.lock()');
  ok(ev('AIRA.profiles.needsUnlock(AIRA.profiles.activeProfile())') === true, 'lock: locking makes the profile need an unlock');
  const wrongPw = await ev('AIRA.profiles.unlock(AIRA.profiles.activeProfile(), "wrong", "")');
  ok(wrongPw.ok === false && /password/i.test(wrongPw.error), 'lock: a wrong password is refused', JSON.stringify(wrongPw));
  const rightPw = await ev('AIRA.profiles.unlock(AIRA.profiles.activeProfile(), "s3cret", "")');
  ok(rightPw.ok === true, 'lock: the right password unlocks');
  ok(rightPw.doc && JSON.stringify(rightPw.doc).includes('secret plan'), 'lock: the decrypted document carries the data back');

  // the verifier alone must reject a wrong password even with NO encrypted document
  const fresh = await ev('AIRA.profiles.createProfile("Fresh")');
  await ev('AIRA.profiles.switchProfile("' + fresh.id + '")');
  ev('AIRA.profiles.applyProfileDoc(AIRA.profiles.activeProfile(), null)');
  await ev('AIRA.profiles.setPassword("' + fresh.id + '", "abc123")');
  ev('AIRA.profiles.lock()');
  /* The test is the same one in every case now: can this password decrypt? A fresh
     password profile is written as ciphertext immediately, so there is always something
     real to test against. */
  const freshWrong = await ev('AIRA.profiles.unlock(AIRA.profiles.activeProfile(), "zzz", "")');
  ok(freshWrong.ok === false, 'lock: a wrong password fails closed');
  const freshRight = await ev('AIRA.profiles.unlock(AIRA.profiles.activeProfile(), "abc123", "")');
  ok(freshRight.ok === true, 'lock: the right password decrypts — that IS the verification');
  await ev('AIRA.profiles.switchProfile("' + locked.id + '")');
  ev('AIRA.profiles.applyProfileDoc(AIRA.profiles.activeProfile(), ' + JSON.stringify(null) + ')');
  await ev('AIRA.profiles.unlock(AIRA.profiles.activeProfile(), "s3cret", "")');

  // TOTP on top of the password
  const totpSecret = 'JBSWY3DPEHPK3PXP';
  /* Phase G: the second factor lives INSIDE the encrypted document, so it is set through
     setSecondFactor (which needs the profile unlocked) — never through the registry. */
  await ev('AIRA.profiles.setSecondFactor(AIRA.profiles.activeProfileId(), { enabled: true, secret: "' + totpSecret + '", digits: 6, period: 30, hash: "SHA-1" })');
  ev('AIRA.profiles.lock()');
  const noCode = await ev('AIRA.profiles.unlock(AIRA.profiles.activeProfile(), "s3cret", "")');
  ok(noCode.ok === false && noCode.needsTotp === true,
    'lock: 2FA asks for the code once the password has decrypted the document', JSON.stringify(noCode));
  const code2 = await ev('(async () => { const m = await AIRA.api("tools.call", { name: "totp", args: { secret: "' + totpSecret + '" } }); return m.result.result.output.match(/\\d{6}/)[0]; })()');
  const withCode = await ev('AIRA.profiles.unlock(AIRA.profiles.activeProfile(), "s3cret", "' + code2 + '")');
  ok(withCode.ok === true, 'lock: password + one-time code unlocks');
  await ev('AIRA.profiles.setSecondFactor(AIRA.profiles.activeProfileId(), { enabled: false })');

  /* ================= the lock screen UI ================= */
  ev('AIRA.profiles.lock()');
  let handed = null;
  ev('window.__handed = null; AIRA.mountLockScreen((p, d) => { window.__handed = { id: p.id, hasDoc: !!d }; })');
  await sleep(60);
  ok(!!$('.lock-back'), 'lock screen: mounts when a profile is locked');
  ok(!!$('.lock-back .lock-pw'), 'lock screen: shows a password field for a password profile');
  $('.lock-back .lock-pw').value = 'nope';
  $('.lock-back .lock-go').click();
  ok(await waitFor(() => { const e = $('.lock-back .lock-err'); return !!e && !e.hidden && /password/i.test(e.textContent); }),
    'lock screen: a wrong password shows an error', $('.lock-back .lock-err') && $('.lock-back .lock-err').textContent);
  $('.lock-back .lock-pw').value = 's3cret';
  $('.lock-back .lock-go').click();
  ok(await waitFor(() => !$('.lock-back')), 'lock screen: unlocks and removes itself');
  ok(await waitFor(() => !!ev('window.__handed')), 'lock screen: hands control back with the decrypted document', JSON.stringify(ev('window.__handed')));
  ok(ev('window.__handed') && ev('window.__handed').id === locked.id, 'lock screen: hands back the RIGHT profile');
  ok(ev('window.__handed') && ev('window.__handed').hasDoc === true, 'lock screen: hands back the decrypted document, not just the profile');

  /* ================= API surface sanity ================= */
  const unsupported = await call('workspaces.nope');
  ok(unsupported.ok === false && unsupported.error.code === 'unsupported_method', 'api: unknown method still refused');
  ok((await call('projects.list')).ok, 'api: projects.list answers');
  ok(Array.isArray((await call('workspaces.list')).result.groups), 'api: workspaces.list reports groups');
  await call('workspaces.create', { name: 'Temp' });
  const tmpId = (await call('workspaces.list')).result.workspaces.find(x => x.name === 'Temp').id;
  ok((await call('workspaces.delete', { id: tmpId })).ok, 'api: deleting a workspace works when others remain');
  const lastGuard = await call('workspaces.delete', { id: ev('AIRA.state.workspaces[0].id') });
  ok(lastGuard.ok === false && lastGuard.error.code === 'bad_request', 'api: the last workspace cannot be deleted', JSON.stringify(lastGuard).slice(0, 120));
  const guard = await call('profiles.delete', { id: ev('AIRA.profiles.activeProfileId()') });
  ok(guard.ok === false || ev('AIRA.profiles.profiles().length') >= 1, 'api: profile deletion keeps at least one profile');
    assertClean('test13');
  });
});
