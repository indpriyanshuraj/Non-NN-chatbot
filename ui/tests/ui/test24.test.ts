// aira · tests/ui/test24.test.ts — Phase C: accessibility
//
// The split the phase is about: the CORE preferences are plain CSS and attributes and
// work with nothing installed; the COMPONENT adds the screen-reader layer. And the one
// thing that would be easy to get wrong — a live region on a list that is rebuilt on
// every render — is checked directly.

import { describe, it } from 'vitest';
import { JSDOM } from 'jsdom';
import fs from 'node:fs';
import { ROOT, webcryptoRef, ok, sleep, waitFor, assertClean } from '../helpers/ui.js';

describe('test24 (Phase C — accessibility)', () => {
  it('test24', async () => {
    const html = fs.readFileSync(ROOT + '/dist/aira-standalone.html', 'utf8');
    const dom = new JSDOM(html, {
      runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://localhost/',
      beforeParse(w) {
        try { Object.defineProperty(w, 'crypto', { value: webcryptoRef, configurable: true }); } catch (e) { }
        w.matchMedia = w.matchMedia || ((q: string) => ({ matches: false, media: q, addListener() { }, removeListener() { } }));
        w.scrollTo = () => { }; w.HTMLElement.prototype.scrollTo = () => { };
        w.fetch = () => Promise.reject(new Error('no network in test'));
      },
    });
    const w: any = dom.window;
    await sleep(1000);
    w.document.querySelectorAll('.modal-back,.ob-back,.tour').forEach((m: any) => m.remove());
    const AIRA = w.AIRA;
    const root = w.document.documentElement;
    ok(!!AIRA, 'the app booted');

    /* ================= CORE ================= */

    ok(root.getAttribute('data-motion') === 'auto', 'motion defaults to auto', root.getAttribute('data-motion'));
    ok(root.getAttribute('data-contrast') === 'auto', 'contrast defaults to auto');
    ok(root.getAttribute('data-links') === 'accent', 'link treatment defaults to accent');
    ok(root.getAttribute('data-vision') === 'none', 'colour vision defaults to none');
    ok(root.getAttribute('data-emphasis') === 'none', 'emphasis defaults to none');

    /* ---- colour vision remaps the colours that carry MEANING ---- */
    const before = {
      green: w.getComputedStyle(root).getPropertyValue('--green').trim(),
      red: w.getComputedStyle(root).getPropertyValue('--red').trim(),
      bg: w.getComputedStyle(root).getPropertyValue('--bg').trim(),
    };
    AIRA.a11y.setA11yPrefs({ vision: 'deuteranopia' });
    ok(root.getAttribute('data-vision') === 'deuteranopia', 'the vision preference is applied to <html>');
    const after = {
      green: w.getComputedStyle(root).getPropertyValue('--green').trim(),
      red: w.getComputedStyle(root).getPropertyValue('--red').trim(),
      bg: w.getComputedStyle(root).getPropertyValue('--bg').trim(),
    };
    ok(after.green !== before.green && after.red !== before.red,
      'the semantic colours are remapped, not left alone', { before, after });
    ok(after.green.toLowerCase() === '#0072b2' && after.red.toLowerCase() === '#d55e00',
      'to the Okabe-Ito hues that stay distinguishable', after);
    ok(after.bg === before.bg,
      'and the SURFACES are untouched — it is a remap, not a whole-document filter', { was: before.bg, now: after.bg });

    AIRA.a11y.setA11yPrefs({ vision: 'achromatopsia' });
    const grey = w.getComputedStyle(root).getPropertyValue('--red').trim();
    ok(grey !== after.red, 'achromatopsia gives a different set again', grey);
    AIRA.a11y.setA11yPrefs({ vision: 'none' });
    ok(w.getComputedStyle(root).getPropertyValue('--green').trim() === before.green,
      'and returning to none restores the palette exactly');

    /* ---- emphasis: a cue that is not colour ---- */
    AIRA.a11y.setA11yPrefs({ emphasis: 'bold' });
    ok(root.getAttribute('data-emphasis') === 'bold', 'emphasis is applied');
    AIRA.a11y.setA11yPrefs({ emphasis: 'none' });

    /* ---- the report says WHAT and WHERE FROM ---- */
    const rep = AIRA.a11y.a11yReport();
    ok(Array.isArray(rep) && rep.length >= 4, 'there is a report of what is applied', rep.length);
    ok(rep.every((r: any) => typeof r.setting === 'string' && typeof r.value === 'string'), 'every line has a setting and a value');
    ok(rep.every((r: any) => ['os', 'you', 'off'].includes(r.source)), 'and names where each setting came from', rep.map((r: any) => r.source));
    const motionLine = rep.find((r: any) => /motion/i.test(r.setting));
    ok(motionLine && motionLine.source === 'os', 'an untouched setting is attributed to the system', motionLine);
    AIRA.a11y.setA11yPrefs({ motion: 'off' });
    const motion2 = AIRA.a11y.a11yReport().find((r: any) => /motion/i.test(r.setting));
    ok(motion2 && motion2.source === 'you', 'a chosen setting is attributed to you', motion2);
    ok(motion2.value === 'off', 'and reports the value actually in force', motion2);
    AIRA.a11y.setA11yPrefs({ motion: 'auto' });

    /* ---- motion is actually honoured ---- */
    AIRA.a11y.setA11yPrefs({ motion: 'off' });
    ok(AIRA.a11y.motionAllowed() === false, 'motion off stops animation');
    AIRA.a11y.setA11yPrefs({ motion: 'more' });
    ok(AIRA.a11y.motionAllowed() === true, 'more animated allows it');
    AIRA.a11y.setA11yPrefs({ motion: 'auto' });

    /* ---- the OS preferences are honoured by the stylesheet itself ----
       The build minifies: quotes come off attribute selectors and the space after a
       media-feature colon goes away, so match loosely on purpose. */
    ok(/@media \(prefers-reduced-motion/.test(html), 'reduced motion is honoured in CSS (so it applies before any script runs)');
    ok(/@media \(prefers-contrast:\s*more\)/.test(html), 'stronger contrast is honoured in CSS too');
    ok(/\[data-contrast="?auto"?\]/.test(html), 'and the OS preference only applies while you have not chosen for yourself');

    /* ---- forced colours yields deliberately ---- */
    ok(/@media \(forced-colors:\s*active\)/.test(html), 'forced colours are handled deliberately');
    ok(/--bg:Canvas/.test(html) && /--text:CanvasText/.test(html),
      'the palette yields to the SYSTEM colours rather than fighting them');
    ok(/forced-color-adjust:none/.test(html), 'and media opts out, so photos are not flattened to two tones');

    /* ================= THE COMPONENT ================= */

    ok(AIRA.a11yComp.a11yComponentActive() === false, 'the component starts off');
    const list = w.document.getElementById('msgList');
    ok(!list.getAttribute('role'), 'and does not touch the message list while off');

    AIRA.appPlugins.setAppInstalled('a11y-pack', true);
    AIRA.a11yComp.applyA11yComponent();
    ok(AIRA.a11yComp.a11yComponentActive() === true, 'it can be installed');
    ok(list.getAttribute('role') === 'log', 'the conversation becomes a log');
    ok(list.getAttribute('aria-label'), 'and is labelled');
    ok(list.getAttribute('aria-live') === 'off',
      'but the list is explicitly NOT a live region — it is rebuilt every render, so a live region here would re-read the whole conversation',
      list.getAttribute('aria-live'));
    ok(w.document.getElementById('chatList').getAttribute('role') === 'list', 'the chat list is labelled as a list too');

    AIRA.state.chats.length = 0;
    const c = AIRA.newChat(true);
    c.messages.push({ id: 'u1', role: 'user', content: 'hello', ts: Date.now() });
    c.messages.push({ id: 'b1', role: 'bot', content: 'hi there', ts: Date.now(), conf: 0.9, intent: 'greet' });
    AIRA.renderMessages();
    await sleep(200);
    const msgs = [...w.document.querySelectorAll('#msgList .msg')];
    ok(msgs.length >= 2, 'messages render', msgs.length);
    ok(msgs.every((m: any) => m.getAttribute('role') === 'article'), 'each message is an article');
    ok(msgs.every((m: any) => (m.getAttribute('aria-label') || '').length > 0), 'and each is named by its author',
      msgs.map((m: any) => m.getAttribute('aria-label')));

    /* the dedicated live region */
    const live = w.document.getElementById('a11yLive');
    ok(!!live, 'a dedicated live region exists');
    ok(live.getAttribute('aria-live') === 'polite', 'it is polite by default');
    ok(/sr-only/.test(live.className), 'and is visually hidden');
    ok(live.parentElement === w.document.body, 'and lives outside the rebuilt list — which is the whole point');

    AIRA.a11yComp.announce('Aira replied: hello there');
    ok(await waitFor(() => (w.document.getElementById('a11yLive').textContent || '').includes('hello there')),
      'an announcement reaches it', w.document.getElementById('a11yLive').textContent);
    AIRA.a11yComp.announce('Something failed', true);
    ok(w.document.getElementById('a11yLive').getAttribute('aria-live') === 'assertive', 'an urgent message switches to assertive');

    /* markdown is not read aloud as punctuation */
    const plain = AIRA.a11yComp.plainForAnnounce('## Title\n\n**bold** and `code` and [a link](http://x)\n\n```js\nlet a=1\n```');
    ok(!/[#*`\[\]]/.test(plain), 'markdown is stripped before announcing', plain);
    ok(/Title/.test(plain) && /bold/.test(plain) && /a link/.test(plain), 'but the words survive', plain);
    ok(/code block/.test(plain), 'and a fenced block becomes words, not silence', plain);

    const crep = AIRA.a11yComp.a11yComponentReport();
    ok(Array.isArray(crep) && crep.length >= 3, 'the component reports what it applies', crep.length);
    ok(crep.every((r: any) => r.what && r.detail), 'with a description for each');
    ok(crep.some((r: any) => /live region|announce/i.test(r.what + r.detail)), 'including the live-region decision');

    /* uninstall removes every trace */
    AIRA.appPlugins.setAppInstalled('a11y-pack', false);
    AIRA.a11yComp.applyA11yComponent();
    ok(!list.getAttribute('role'), 'uninstalling removes the log role');
    ok(!list.getAttribute('aria-live'), 'and the aria-live');
    ok(!w.document.getElementById('a11yLive'), 'and the live region itself');
    ok([...w.document.querySelectorAll('#msgList .msg')].every((m: any) => !m.getAttribute('role')),
      'and the per-message roles');

    /* the catalog entry is real now, not a placeholder */
    const entry = AIRA.appCatalogEntry('a11y-pack');
    ok(entry && entry.placeholder !== true, 'the accessibility component is a real entry');
    ok(entry.version !== '0.1.0', 'with a real version', entry.version);
    ok(/screen-reader/i.test(entry.description), 'and a description of what it does');

    /* the panes render the report as structured rows, not run-on text */
    AIRA.openSettings('accessibility');
    await sleep(300);
    ok(!!w.document.querySelector('#setPane .a11y-report .ar-row'), 'the accessibility pane shows the report as rows');
    ok(w.document.querySelectorAll('#setPane .a11y-report .ar-row').length >= 4, 'with a row per setting');
    ok(!!w.document.querySelector('#setPane .a11y-report .ar-src'), 'and a source column');
    ok(/Accessibility/.test((w.document.querySelector('#setPane .pane-head') || {}).textContent || ''),
      'and the pane heading is real text, not a raw i18n key',
      (w.document.querySelector('#setPane .pane-head') || {}).textContent);

    assertClean('test24');
  });
});
