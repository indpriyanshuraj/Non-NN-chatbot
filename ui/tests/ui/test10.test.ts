// aira · tests/ui/test10.test.ts
// Converted from test10.cjs. The assertions are unchanged; only the scaffolding moved to
// tests/helpers (see ok.ts for why failures are collected rather than thrown).

import { describe, it } from 'vitest';
import { JSDOM } from 'jsdom';
import fs from 'node:fs';
import { ROOT, webcryptoRef, ok, sleep, assertClean } from '../helpers/ui.js';

describe('test10 (v8): Phase 0 + Phase 1 UX batch', () => {
  it('test10', async () => {
// ---- test10 (v8): Phase 0 + Phase 1 UX batch ----







  const dom = new JSDOM(fs.readFileSync(ROOT + '/dist/aira-standalone.html', 'utf8'), {
    runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://localhost/',
    beforeParse(w) {
      w.matchMedia = w.matchMedia || (() => ({ matches: false, addListener() { }, removeListener() { } }));
      w.scrollTo = () => { }; w.HTMLElement.prototype.scrollTo = () => { };
      w.fetch = () => Promise.reject(new Error('no network in test'));
    },
  });
  const w = dom.window;
  await sleep(700);
  // first run shows the setup wizard — dismiss it before asserting on the app
  w.document.querySelectorAll('.modal-back').forEach(m => m.remove());
  const $ = s => w.document.querySelector(s);
  const chatOf = () => w.eval('AIRA.state.chats.find(c => c.id === AIRA.state.activeChatId)');
  async function typeAndSend(text) {
    $('#input').value = text;
    await w.eval('AIRA.send()');
    for (let i = 0; i < 60; i++) { await sleep(100); if (!w.eval('AIRA.generating')) break; }
    await sleep(50);
  }

  // ---- Phase 0: no welcome wall, nothing auto-saved on boot ----
  ok(w.eval('AIRA.state.chats.length') === 1, 'boot: exactly one chat', w.eval('AIRA.state.chats.length'));
  ok(chatOf().messages.length === 0, 'boot: no welcome message', chatOf().messages.length);
  const kv = w.eval('AIRA.Store.mem.kv || {}');
  ok(!kv || !kv.state, 'boot: nothing written to storage until the user acts');

  // ---- Phase 1b: Details button works ----
  $('#btnDetails').click();
  await sleep(30);
  let modal = $('.modal-back');
  ok(!!modal && /Chat details/i.test(modal.textContent), 'details: header button opens the modal');
  if (modal) modal.remove();

  // ---- Phase 0c: Help panel replaces the welcome wall ----
  $('#btnOthers').click();
  await sleep(30);
  modal = $('.modal-back');
  // The sidebar button is now "More" — one window holding Help, FAQ, the tour,
  // About and Privacy. Help is an entry in it, not the button's direct action.
  ok(!!modal && !!modal.querySelector('.others-list'), 'others: the sidebar button opens the More window');
  ok(!!modal && /Help/i.test(modal.textContent) && /FAQ/i.test(modal.textContent) && /Privacy/i.test(modal.textContent),
     'others: it offers help, FAQ and privacy', modal ? modal.textContent.replace(/\s+/g, ' ').slice(0, 90) : '');
  ok(!!modal && /Show me around/i.test(modal.textContent), 'others: the tour is offered from the same window');
  // and Help still opens the help panel itself
  if (modal) {
    const helpBtn = [...modal.querySelectorAll('[data-go]')].find(b => b.dataset.go === 'help');
    ok(!!helpBtn, 'others: Help is reachable from the window');
    if (helpBtn) { helpBtn.click(); await sleep(40); ok(!!$('.modal-back .help-body'), 'others: Help opens the help panel'); }
  }
  w.document.querySelectorAll('.modal-back').forEach(m => m.remove());

  // ---- Phase 1a: clicking the composer chrome lands the caret in the message field ----
  $('#input').blur();
  $('.hint').click();
  await sleep(20);
  ok(w.document.activeElement === $('#input'), 'composer: clicking the hint row focuses the textarea');
  ok(w.document.activeElement.selectionStart === $('#input').value.length, 'composer: caret goes to the end');

  // ---- Phase 1e/f: '/' command popup ----
  $('#input').value = '/';
  await w.eval('AIRA.atInputCheck()');
  await sleep(30);
  ok(!!$('#atPop'), 'slash: popup opens when / is typed');
  const cmds = [...w.document.querySelectorAll('#atPop .at-item')].map(x => x.querySelector('.at-name').textContent);
  ok(cmds.includes('/help') && cmds.includes('/math'), 'slash: lists local commands', cmds.join(','));
  $('#input').value = '/ma';
  await w.eval('AIRA.atInputCheck()');
  await sleep(20);
  const cmds2 = [...w.document.querySelectorAll('#atPop .at-item')].map(x => x.querySelector('.at-name').textContent);
  ok(cmds2.length === 1 && cmds2[0] === '/math', 'slash: filters as you type', cmds2.join(','));
  w.eval('AIRA.insertCmd("/math")');
  ok($('#input').value === '/math ', 'slash: selection inserts the command', JSON.stringify($('#input').value));
  ok(!$('#atPop'), 'slash: popup closes after insert');

  // ---- Phase 1f: popup does NOT reopen when the caret sits in an existing token ----
  w.eval('AIRA.state.knowledge.push({ id: "k1", name: "metals.txt", type: "text", text: "Gold.", size: 5, addedAt: Date.now() }); AIRA.save();');
  $('#input').value = 'hi @';
  await w.eval('AIRA.atInputCheck()');
  await sleep(20);
  ok(!!$('#atPop'), 'at: popup opens on a freshly typed @');
  $('#input').dispatchEvent(new w.KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
  await sleep(20);
  ok(!$('#atPop'), 'at: Escape closes the popup');
  $('#input').value = 'hi @';                       // same token, caret back in the line
  await w.eval('AIRA.atInputCheck()');
  await sleep(20);
  ok(!$('#atPop'), 'at: popup does NOT reopen when the caret returns to the line');
  $('#input').value = 'hi @met';
  await w.eval('AIRA.atInputCheck()');
  await sleep(20);
  ok(!$('#atPop'), 'at: still closed while editing the old token');
  $('#input').value = 'hi @m';
  w.eval('AIRA.atInputCheck()');                 // needs a NEW @ to open
  $('#input').value = 'hi @m@';
  await w.eval('AIRA.atInputCheck()');
  await sleep(20);
  ok(!!$('#atPop'), 'at: a new @ reopens the popup');
  w.eval('AIRA.insertAtFile("metals.txt")');
  ok($('#input').value === 'hi @m@metals.txt ', 'at: insert replaces the token', JSON.stringify($('#input').value));
  ok(!$('#atPop'), 'at: closed after insert');
  $('#input').value = 'hi @m@metals.txt ';          // simulate clicking back into the completed token
  await w.eval('AIRA.atInputCheck()');
  await sleep(20);
  ok(!$('#atPop'), 'at: completed token does not reopen on caret move');
  $('#input').value = '';

  // ---- Phase 1c: message menu dismisses when its message scrolls out of view ----
  await typeAndSend('hello there');
  const acts = $('.msg .m-actions');
  ok(!!acts, 'menu: message action button exists');
  acts.click();
  await sleep(20);
  ok($('#menu').style.display === 'block', 'menu: opens on ⋮');
  const msgs = $('#messages');
  msgs.dispatchEvent(new w.Event('scroll'));
  await sleep(20);
  ok($('#menu').style.display === 'none', 'menu: closes when its message scrolls out of view');

  // ---- Phase 1d: jump button appears after ~2s of scrolling, lingers ~3s ----
  Object.defineProperty(msgs, 'scrollHeight', { value: 2000, configurable: true });
  Object.defineProperty(msgs, 'clientHeight', { value: 400, configurable: true });
  msgs.scrollTop = 0;                                // dist = 1600 > 350
  msgs.dispatchEvent(new w.Event('scroll'));
  await sleep(300);
  ok(!$('#jumpBtn').classList.contains('show'), 'jump: hidden immediately after scrolling starts');
  await sleep(1900);
  ok($('#jumpBtn').classList.contains('show'), 'jump: appears after ~2s of scrolling');
  await sleep(3300);
  ok(!$('#jumpBtn').classList.contains('show'), 'jump: fades ~3s after scrolling stops');
  msgs.scrollTop = 1600;                             // back at the bottom
  msgs.dispatchEvent(new w.Event('scroll'));
  await sleep(2300);
  ok(!$('#jumpBtn').classList.contains('show'), 'jump: never shows when already at the bottom');

  // ---- Phase 1/2: per-chat drafts survive (sessionStorage) ----
  const cid = w.eval('AIRA.state.activeChatId');
  $('#input').value = 'a half-written thought';
  $('#input').dispatchEvent(new w.Event('input', { bubbles: true }));
  await sleep(400);
  ok(w.sessionStorage.getItem('aira:draft:' + cid) === 'a half-written thought', 'draft: written to sessionStorage', w.sessionStorage.getItem('aira:draft:' + cid));
  w.eval('AIRA.newChat(true)');
  ok($('#input').value === '', 'draft: new chat starts empty');
  w.eval('AIRA.openChat("' + cid + '")');
  await sleep(20);
  ok($('#input').value === 'a half-written thought', 'draft: restored when returning to the chat', JSON.stringify($('#input').value));

  // ---- Phase 0: reset is a true wipe ----
  await w.eval('AIRA.resetAll()');
  await sleep(30);
  const kv2 = w.eval('AIRA.Store.mem.kv || {}');
  ok(!kv2 || !kv2.state, 'reset: nothing left in storage');
  ok(w.eval('AIRA.state.chats.length') === 1 && chatOf().messages.length === 0, 'reset: back to one empty chat');
  ok(!/Welcome/i.test(chatOf().title), 'reset: no welcome chat is re-created', chatOf().title);
  ok($('#input').value === '', 'reset: composer cleared');
    assertClean('test10');
  });
});
