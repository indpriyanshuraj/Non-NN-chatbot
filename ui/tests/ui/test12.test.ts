// aira · tests/ui/test12.test.ts
// Converted from test12.cjs. The assertions are unchanged; only the scaffolding moved to
// tests/helpers (see ok.ts for why failures are collected rather than thrown).

import { describe, it } from 'vitest';
import { JSDOM } from 'jsdom';
import fs from 'node:fs';
import { ROOT, webcryptoRef, ok, sleep, assertClean } from '../helpers/ui.js';

describe('test12 (v1.3): chat-through-the-API + plugin registry + presets + voice', () => {
  it('test12', async () => {
// ---- test12 (v1.3): chat-through-the-API + plugin registry + presets + voice ----







  const dom = new JSDOM(fs.readFileSync(ROOT + '/dist/aira-standalone.html', 'utf8'), {
    runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://localhost/',
    beforeParse(w) {
      w.matchMedia = w.matchMedia || (() => ({ matches: false, addListener() { }, removeListener() { } }));
      w.scrollTo = () => { }; w.HTMLElement.prototype.scrollTo = () => { };
      w.fetch = () => Promise.reject(new Error('no network in test'));
    },
  });
  const w = dom.window;
  await sleep(800);
  const $ = s => w.document.querySelector(s);
  const call = (m, p) => w.eval('AIRA.api(' + JSON.stringify(m) + ',' + JSON.stringify(p || null) + ')');
  const chat = () => w.eval('AIRA.state.chats.find(c => c.id === AIRA.state.activeChatId)');

  // dismiss the first-run wizard
  w.document.querySelectorAll('.modal-back').forEach(m => m.remove());

  /* ================= Phase 2b: chat mutations go through the API ================= */

  // spy on the backend so we can prove the UI actually routes through it
  w.eval('AIRA.__calls = []; const __orig = AIRA.LocalBackend.call; AIRA.LocalBackend.call = function (m, p) { AIRA.__calls.push(m); return __orig.call(AIRA.LocalBackend, m, p); };');

  const cid = w.eval('AIRA.state.activeChatId');
  const s1 = await call('chat.send', { chatId: cid, text: 'what is 6 times 7?' });
  ok(s1.ok && s1.result.messageId, 'chat.send: returns the new message id');
  for (let i = 0; i < 60; i++) { await sleep(100); if (!w.eval('AIRA.generating')) break; }
  const c1 = chat();
  ok(c1.messages.length === 2 && /42/.test(c1.messages[1].content), 'chat.send: user + bot answer', c1.messages.length);
  ok(c1.title !== 'New chat', 'chat.send: titles the chat from the first prompt', c1.title);

  const bad = await call('chat.send', { chatId: 'nope', text: 'hi' });
  ok(bad.ok === false && bad.error.code === 'not_found', 'chat.send: unknown chat → not_found');

  // UI send path uses the API
  w.eval('AIRA.__calls.length = 0');
  $('#input').value = 'what is 9 times 9?';
  await w.eval('AIRA.send()');
  for (let i = 0; i < 60; i++) { await sleep(100); if (!w.eval('AIRA.generating')) break; }
  ok(w.eval('AIRA.__calls').includes('chat.send'), 'UI: the composer sends through chat.send', w.eval('AIRA.__calls').join(','));

  // edit → sibling branch, original preserved
  const c2 = chat();
  const firstUser = c2.messages.find(m => m.role === 'user');
  const e1 = await call('chat.edit', { chatId: c2.id, messageId: firstUser.id, text: 'what is 6 times 8?' });
  ok(e1.ok, 'chat.edit: ok');
  for (let i = 0; i < 60; i++) { await sleep(100); if (!w.eval('AIRA.generating')) break; }
  const c3 = chat();
  const edited = c3.messages.find(m => m.id === e1.result.messageId);
  ok(edited && edited.parentId === firstUser.parentId, 'chat.edit: edited message is a SIBLING of the original');
  ok(c3.messages.some(m => m.id === firstUser.id), 'chat.edit: the original message is preserved');
  ok(c3.messages.some(m => m.edited), 'chat.edit: marks the message as edited');

  // regenerate → sibling bot answer
  const botMsg = c3.messages.filter(m => m.role === 'bot').pop();
  const before = c3.messages.length;
  const r1 = await call('chat.regenerate', { chatId: c3.id, messageId: botMsg.id });
  ok(r1.ok, 'chat.regenerate: ok');
  for (let i = 0; i < 60; i++) { await sleep(100); if (!w.eval('AIRA.generating')) break; }
  const c4 = chat();
  ok(c4.messages.length > before, 'chat.regenerate: adds a sibling answer', c4.messages.length + ' > ' + before);
  ok(c4.messages.find(m => m.id === botMsg.id).content === botMsg.content, 'chat.regenerate: original answer unchanged');

  // branch from a message
  const b1 = await call('chat.branch', { chatId: c4.id, messageId: firstUser.id });
  ok(b1.ok && b1.result.role === 'user', 'chat.branch: ok');

  // branch a whole chat
  const nChats = w.eval('AIRA.state.chats.length');
  const bc = await call('chat.branchChat', { chatId: c4.id, messageId: c4.messages[0].id });
  ok(bc.ok && w.eval('AIRA.state.chats.length') === nChats + 1, 'chat.branchChat: creates a new sidebar chat');
  ok(!!w.eval('AIRA.state.chats.find(c => c.id === "' + bc.result.chatId + '").parentId'), 'chat.branchChat: new chat records its parent');

  // delete: the message-menu action must route through the API
  w.eval('AIRA.newChat(true)');
  $('#input').value = 'delete me please';
  await w.eval('AIRA.send()');
  for (let i = 0; i < 60; i++) { await sleep(100); if (!w.eval('AIRA.generating')) break; }
  w.eval('AIRA.__calls.length = 0');
  w.eval('window.__acts = AIRA.getMessageActions(AIRA.state.chats.find(c=>c.id===AIRA.state.activeChatId), AIRA.state.chats.find(c=>c.id===AIRA.state.activeChatId).messages.find(m=>m.role==="user"))');
  const hasDel = w.eval('window.__acts.some(a => /Delete/.test(a.label))');
  ok(hasDel, 'menu: user message offers Delete');
  w.eval('window.__acts.find(a => /Delete/.test(a.label)).fn()');
  await sleep(60);
  const okBtn = w.document.querySelector('.modal-back .btn.danger');   // graph.ts builds its own confirm buttons
  if (okBtn) { okBtn.click(); await sleep(80); }
  ok(w.eval('AIRA.__calls').includes('chat.delete'), 'UI: the delete action routes through chat.delete', w.eval('AIRA.__calls').join(','));

  // every chat.* method the UI can trigger is in the contract
  const info = await call('app.info');
  ok(info.ok, 'app.info still healthy after all mutations');

  /* ================= Phase 3a: plugin registry ================= */
  const pinfo = w.eval('AIRA.pluginInfo()');
  ok(Array.isArray(pinfo) && pinfo.length >= 6, 'plugins: registry lists the optional libraries', pinfo.length);
  ok(pinfo.some(p => p.name === 'markdown') && pinfo.some(p => p.name === 'speech'), 'plugins: markdown + speech declared');
  ok(pinfo.every(p => typeof p.enabled === 'boolean' && typeof p.fallback === 'string'), 'plugins: each declares enabled + fallback');
  ok(pinfo.some(p => p.name === 'markdown' && p.enabled === true), 'plugins: defaults are on');

  // no CDN <script> tags left in the shell — the registry loads them
  const cdn = [...w.document.querySelectorAll('script[src*="jsdelivr"]')];
  ok(cdn.every(s => s.dataset.talvaarPlugin === '1'), 'plugins: any CDN script is registry-injected, never hard-coded in the shell', cdn.length);

  // loader moves through states (jsdom cannot fetch, so it will not reach ready)
  w.eval('AIRA.ensurePlugin("markdown")');
  await sleep(30);
  ok(['loading', 'failed'].includes(w.eval('AIRA.pluginState("markdown")')), 'plugins: loader reports a real state', w.eval('AIRA.pluginState("markdown")'));

  // disable → capability disappears → dependant tool goes unavailable
  w.eval('AIRA.setEnabled("markdown", false)');
  ok(w.eval('AIRA.isEnabled("markdown")') === false && w.eval('AIRA.pluginReady("markdown")') === false, 'plugins: disabling takes effect immediately');
  w.eval('AIRA.setEnabled("markdown", true)');

  const caps = await call('app.capabilities');
  ok(typeof caps.result['md.marked'] === 'boolean' && typeof caps.result['speech.stt'] === 'boolean', 'plugins: capabilities surface through app.capabilities');

  // speech is unavailable in jsdom → voice tools marked unavailable, mic hidden
  ok(w.eval('AIRA.sttAvailable()') === false, 'voice: STT correctly reported unavailable');
  ok($('#btnMic') && $('#btnMic').hidden === true, 'voice: mic button hidden when unsupported');
  ok(w.eval('AIRA.ttsAvailable()') === false, 'voice: TTS correctly reported unavailable');
  const tlist = await call('tools.list', { pageSize: 100 });
  const sttTool = tlist.result.items.find(t => t.name === 'speech-to-text');
  ok(sttTool && sttTool.available === false && sttTool.missing.includes('speech.stt'), 'plugins→tools: speech tool marked unavailable with the missing capability', JSON.stringify(sttTool && sttTool.missing));
  ok(w.eval('AIRA.stripForSpeech("**hi** `x` [a](http://b)")').includes('hi'), 'voice: markdown stripped before speaking', w.eval('AIRA.stripForSpeech("**hi** `x` [a](http://b)")'));

  /* ================= Phase 3b: presets ================= */
  w.eval('AIRA.applyPreset("minimal")');
  ok(w.eval('AIRA.isEnabled("highlight")') === false && w.eval('AIRA.isEnabled("markdown")') === true, 'preset minimal: markdown on, extras off');
  ok(w.eval('AIRA.state.settings.toolsUnlockLevel') === 0, 'preset minimal: unlock level 0');
  const minList = await call('tools.list', { pageSize: 100 });
  ok(minList.result.items.every(t => t.unlockLevel === 0), 'preset minimal: advanced tools hidden', minList.result.items.map(t => t.unlockLevel).join(','));
  ok(!minList.result.items.some(t => t.name === 'aes'), 'preset minimal: AES (level 2) not listed');

  w.eval('AIRA.applyPreset("power")');
  ok(w.eval('AIRA.isEnabled("highlight")') === true && w.eval('AIRA.isEnabled("pos")') === true, 'preset power: all libraries on');
  ok(w.eval('AIRA.state.settings.toolsUnlockLevel') === 2, 'preset power: unlock level 2');
  const powList = await call('tools.list', { pageSize: 100 });
  ok(powList.result.items.some(t => t.name === 'aes'), 'preset power: advanced tools visible');
  ok(w.eval('AIRA.state.settings.maxFileMB') === 50 && w.eval('AIRA.state.settings.keepDrafts') === true, 'preset power: uploads + drafts');

  w.eval('AIRA.applyPreset("research")');
  ok(w.eval('AIRA.state.settings.preset') === 'research', 'preset: records which preset was applied');

  // wizard
  w.eval('AIRA.openSetupWizard(false)');
  await sleep(60);
  const wiz = w.document.querySelector('.modal-back');
  ok(!!wiz && wiz.querySelectorAll('[data-preset]').length === 4, 'wizard: offers four setups', wiz ? wiz.querySelectorAll('[data-preset]').length : 'none');
  wiz.querySelector('[data-preset="balanced"]').click();
  await sleep(60);
  ok(w.eval('AIRA.state.settings.preset') === 'balanced', 'wizard: clicking a card applies it');
  ok(!w.document.querySelector('.modal-back'), 'wizard: closes after choosing');

  // settings panel exposes presets + library toggles
  w.eval('AIRA.api("settings.set", { patch: { toolsUnlockLevel: 2 } })');
  await sleep(20);
  ok((await call('settings.get')).result.plugins !== undefined, 'settings.get: reports plugin map');
    assertClean('test12');
  });
});
