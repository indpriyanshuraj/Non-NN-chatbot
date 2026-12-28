// aira · tests/ui/test23.test.ts — the audit fixes
//
// Every fix from the performance/bug/UI pass, checked against the built app:
// the search memoises instead of re-lowercasing every message on every keystroke,
// a double Enter cannot send twice, the icon buttons have accessible names, and
// keyboard focus is visible.

import { describe, it } from 'vitest';
import { JSDOM } from 'jsdom';
import fs from 'node:fs';
import { ROOT, webcryptoRef, ok, sleep, assertClean } from '../helpers/ui.js';

describe('test23 (audit — perf, bugs, ui)', () => {
  it('test23', async () => {
    const html = fs.readFileSync(ROOT + '/dist/aira-standalone.html', 'utf8');
    const dom = new JSDOM(html, {
      runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://localhost/',
      beforeParse(w) {
        try { Object.defineProperty(w, 'crypto', { value: webcryptoRef, configurable: true }); } catch (e) { }
        w.matchMedia = w.matchMedia || (() => ({ matches: false, addListener() { }, removeListener() { } }));
        w.scrollTo = () => { }; w.HTMLElement.prototype.scrollTo = () => { };
        w.fetch = () => Promise.reject(new Error('no network in test'));
      },
    });
    const w: any = dom.window;
    await sleep(1000);
    // clear the first-run overlays so the app is usable
    w.document.querySelectorAll('.modal-back,.ob-back,.tour').forEach(m => m.remove());
    const AIRA = w.AIRA;
    ok(!!AIRA, 'the app booted and exposes AIRA');

    /* ================= PERFORMANCE ================= */

    /* --- the search memoises its haystack --- */
    const st = AIRA.state;
    st.chats.length = 0;
    for (let i = 0; i < 8; i++) {
      const c = AIRA.newChat(true);
      c.title = 'Chat ' + i;
      c.messages.push({ id: 'm' + i, role: 'user', content: 'a fairly long body of text number ' + i, ts: Date.now() });
      c.messages.push({ id: 'b' + i, role: 'bot', content: 'and a reply, also with some words in it ' + i, ts: Date.now() });
      c.updatedAt = Date.now() + i;
    }
    /* with NO query nothing is lowercased at all — the cheapest possible case */
    AIRA.renderChatList();
    ok(AIRA.renderCacheInfo().haystackBuilds === 0, 'an empty search lowercases nothing',
      AIRA.renderCacheInfo().haystackBuilds);

    // typing is the hot path: the first keystroke builds the haystacks once…
    w.document.querySelector('#searchChats').value = 'a';
    AIRA.renderChatList();
    const base = AIRA.renderCacheInfo();
    ok(base.haystacks === 8, 'one haystack is built per chat', base.haystacks);
    ok(base.haystackBuilds === 8, 'and each is built exactly once', base.haystackBuilds);

    // …and every keystroke after that reuses them
    for (const q of ['an', 'and', 'and ', 'and r']) {
      w.document.querySelector('#searchChats').value = q;
      AIRA.renderChatList();
    }
    const after = AIRA.renderCacheInfo();
    ok(after.haystackBuilds === 8,
      'four more keystrokes rebuild NOTHING — that is the whole optimisation',
      { before: base.haystackBuilds, after: after.haystackBuilds });
    ok(after.haystacks === 8, 'and the cache stays the same size', after.haystacks);

    /* --- the search still WORKS (the optimisation must not break the feature) --- */
    w.document.querySelector('#searchChats').value = 'text number 3';
    AIRA.renderChatList();
    const hits = w.document.querySelectorAll('#chatList .chat-item').length;
    ok(hits === 1, 'a query matching message CONTENT still finds exactly one chat', hits);
    w.document.querySelector('#searchChats').value = 'Chat 5';
    AIRA.renderChatList();
    ok(w.document.querySelectorAll('#chatList .chat-item').length === 1, 'and a title query works too');
    w.document.querySelector('#searchChats').value = 'zzzznothing';
    AIRA.renderChatList();
    ok(w.document.querySelectorAll('#chatList .chat-item').length === 0, 'a query matching nothing finds nothing');
    ok(/No chats match/.test(w.document.querySelector('#chatList').textContent), 'and says so');
    w.document.querySelector('#searchChats').value = '';
    AIRA.renderChatList();

    /* --- the haystack is rebuilt when a chat actually changes ---
       (a query must be active, or nothing is looked up at all) */
    w.document.querySelector('#searchChats').value = 'the';
    AIRA.renderChatList();
    const beforeEdit = AIRA.renderCacheInfo().haystackBuilds;
    st.chats[0].messages.push({ id: 'x', role: 'user', content: 'a brand new message', ts: Date.now() });
    st.chats[0].updatedAt = Date.now() + 999;
    AIRA.renderChatList();
    ok(AIRA.renderCacheInfo().haystackBuilds === beforeEdit + 1,
      'changing a chat rebuilds exactly its own haystack', AIRA.renderCacheInfo().haystackBuilds - beforeEdit);
    w.document.querySelector('#searchChats').value = 'brand new message';
    AIRA.renderChatList();
    ok(w.document.querySelectorAll('#chatList .chat-item').length === 1, 'and the new content is searchable');
    w.document.querySelector('#searchChats').value = '';

    /* --- the haystack cache does not grow forever --- */
    const big = AIRA.renderCacheInfo().haystacks;
    st.chats.splice(1, 5);                       // delete five chats
    AIRA.renderChatList();
    ok(AIRA.renderCacheInfo().haystacks < big, 'deleting chats prunes their haystacks', { was: big, now: AIRA.renderCacheInfo().haystacks });

    /* ================= BUGS ================= */

    /* --- a double Enter cannot send twice --- */
    st.chats.length = 0;
    const chat = AIRA.newChat(true);
    AIRA.input().value = 'hello there';
    const users = () => AIRA.state.chats.reduce((n, c) => n + c.messages.filter(m => m.role === 'user').length, 0);
    const n0 = users();
    ok(AIRA.isSending() === false, 'not sending before we start');
    const p1 = AIRA.send();
    const p2 = AIRA.send();                       // the second Enter, before the first awaits
    await Promise.all([p1, p2]);
    await sleep(600);
    const n1 = users();
    ok(n1 - n0 === 1, 'two rapid sends produce ONE user message (a send also adds a bot reply)', { before: n0, after: n1 });
    ok(AIRA.isSending() === false, 'and the guard is released afterwards');

    /* --- import refuses a bad file WITHOUT clearing anything --- */
    ok(typeof AIRA.applyBackup === 'function', 'the import entry point is reachable');
    let threw = '';
    try { await AIRA.applyBackup({ app: 'something-else', state: {} }); } catch (e: any) { threw = String(e.message || e); }
    ok(/not an/i.test(threw), 'a foreign payload is refused', threw);
    threw = '';
    try {
      await AIRA.applyBackup({ app: 'aira-backup', state: { chats: [] }, files: { f1: { data: 'not-a-real-url' } } });
    } catch (e: any) { threw = String(e.message || e); }
    ok(/could not be decoded/i.test(threw), 'a payload with an undecodable file is refused', threw);
    ok(/nothing was changed/i.test(threw), 'and it says so — the data is untouched', threw);

    /* ================= UI ================= */

    /* --- icon-only buttons have accessible names --- */
    st.chats.length = 0;
    const c2 = AIRA.newChat(true);
    c2.messages.push({ id: 'u1', role: 'user', content: 'hi', ts: Date.now() });
    c2.messages.push({ id: 'b1', role: 'bot', content: 'hello', ts: Date.now(), conf: 0.9, intent: 'greet' });
    AIRA.renderMessages();
    await sleep(200);
    const quick = [...w.document.querySelectorAll('.bq-btn')];
    ok(quick.length >= 2, 'the quick-action buttons are rendered', quick.length);
    ok(quick.every(b => (b.getAttribute('aria-label') || '').trim().length > 0),
      'every quick-action button has an aria-label (title alone is not an accessible name)',
      quick.map(b => b.getAttribute('aria-label') || b.className));
    const branchBtns = [...w.document.querySelectorAll('.bn-btn')];
    ok(branchBtns.every(b => (b.getAttribute('aria-label') || '').trim().length > 0),
      'branch navigation buttons are labelled too');

    /* --- keyboard focus is visible --- */
    ok(/:focus-visible/.test(html), 'the stylesheet defines a :focus-visible indicator');
    ok(/outline:2px solid/.test(html), 'and it is a real outline, not a colour change');
    ok(/:where\([^)]*\bbutton\b[^)]*\):focus-visible/.test(html),
      'and it covers buttons and links, not only inputs');

    /* --- a disabled control looks disabled --- */
    ok(/:where\([^)]*\bbutton\b[^)]*\):disabled/.test(html), 'disabled controls are styled globally');
    ok(/\.btn:disabled/.test(html), 'including the button class');

    /* --- the reduced-motion behaviour is the app setting's, not a duplicate --- */
    ok((html.match(/@media \(prefers-reduced-motion/g) || []).length === 1,
      'exactly one reduced-motion block in the stylesheet',
      (html.match(/@media \(prefers-reduced-motion/g) || []).length);
    ok(!/animation:none!important;transition:none!important/.test(html),
      'and it is the scoped one, not the older blunt rule that ignored the app setting');

    assertClean('test23');
  });
});
