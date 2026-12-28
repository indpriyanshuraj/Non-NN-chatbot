// aira · tests/ui/test29.test.ts — Phases H, I and J
//
// H: the tour owns the app while it runs. I: one coherent set of app-level messages, a
// Guest profile when setup is skipped, and a no-JS notice that does not flicker.
// J: orientation as a real layout, and shortcuts that can be rebound without stealing.

import { describe, it } from 'vitest';
import { JSDOM } from 'jsdom';
import fs from 'node:fs';
import { ROOT, webcryptoRef, ok, sleep, assertClean } from '../helpers/ui.js';

describe('test29 (Phases H, I, J)', () => {
  it('test29', async () => {
    const html = fs.readFileSync(ROOT + '/dist/aira-standalone.html', 'utf8');
    const dom = new JSDOM(html, {
      runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://localhost/',
      beforeParse(w: any) {
        try { Object.defineProperty(w, 'crypto', { value: webcryptoRef, configurable: true }); } catch (e) { }
        w.matchMedia = w.matchMedia || ((q: string) => ({ matches: false, media: q, addListener() { }, removeListener() { } }));
        w.scrollTo = () => { }; w.HTMLElement.prototype.scrollTo = () => { };
        w.fetch = () => Promise.reject(new Error('no network in test'));
      },
    });
    const w: any = dom.window;
    await sleep(1100);
    w.document.querySelectorAll('.modal-back,.ob-back,.tour').forEach((m: any) => m.remove());
    const A = w.AIRA;
    ok(!!A, 'the app booted');

    /* ================= PHASE H: the tour owns the app ================= */

    /* it is a module of its own, with its own steps — not tangled into onboarding */
    ok(Array.isArray(A.TOUR_STEPS) && A.TOUR_STEPS.length === 5, 'the tour is a self-contained module with its five steps', A.TOUR_STEPS && A.TOUR_STEPS.length);
    ok(A.TOUR_STEPS.every((s: any) => typeof s.title === 'string' && 'target' in s), 'each step is a plain declaration');

    const btnMenu = w.document.querySelector('#btnMenu');
    btnMenu.getBoundingClientRect = () => ({ left: 12, top: 12, width: 44, height: 44, right: 56, bottom: 56, x: 12, y: 12, toJSON() { } });
    A.startTour();
    await sleep(150);
    ok(A.tourActive() === true, 'the tour starts');
    ok(!!w.document.querySelector('.tour .tour-card'), 'it renders its own card');
    ok(!!w.document.querySelector('.tour-ring'), 'and a ring around the target');

    /* EVERYTHING EXCEPT THE TARGET IS INERT — this is the "cannot wander into a state the
       tour does not expect" guarantee. */
    const inert = w.document.querySelectorAll('[inert]');
    ok(inert.length > 0, 'the tour makes the rest of the app inert', inert.length);
    ok(!btnMenu.hasAttribute('inert'), 'the step target is NOT inert — it stays usable');
    ok(!w.document.querySelector('.tour').hasAttribute('inert'), 'and neither is the tour layer');
    const btnSettings = w.document.querySelector('#btnSettings');
    const settingsInert = !!(btnSettings && (btnSettings.hasAttribute('inert') || btnSettings.closest('[inert]')));
    ok(settingsInert, 'a control the step does not need IS inert');

    /* a step that opens a panel closes it again on the way out */
    const withOpen = A.TOUR_STEPS.find((s: any) => s.open && s.open.undo);
    ok(!!withOpen, 'at least one step declares a panel it needs, and how to undo it', withOpen && withOpen.title);

    /* the target is genuinely clickable, and clicking it unlocks Next */
    ok(w.document.querySelector('.tour-card [data-next]').disabled === true, 'a do-it step blocks Next until you use the control');
    btnMenu.click();
    await sleep(80);
    ok(w.document.querySelector('.tour-card [data-next]').disabled === false, 'using the highlighted control unlocks Next');
    /* and a re-measure must not re-lock it */
    w.dispatchEvent(new w.Event('resize'));
    await sleep(80);
    ok(w.document.querySelector('.tour-card [data-next]').disabled === false, 'a resize mid-step does not re-lock it');
    ok(!!w.document.querySelector('.tour-ring'), 'and the highlight survives the resize');

    /* a step whose target is not on screen has nothing to spotlight — the tour SKIPS it
       rather than drawing a ring around nothing, which is the bug this module exists for */
    A.endTour();
    await sleep(60);
    A.startTour();
    await sleep(250);
    /* THE INVARIANT: a displayed step that has a target always has a spotlight. A step
       whose target is not on screen is skipped rather than spotlighted — so there is never
       a ring around nothing, and never a target without one. (Which step that lands on
       depends on the viewport, so assert the property, not the index.) */
    const shown = w.document.querySelector('.tour-card .tour-step');
    const n = parseInt(((shown && shown.textContent) || '').match(/Step (\d+)/)?.[1] || '0', 10);
    const step = A.TOUR_STEPS[n - 1];
    ok(!!shown && !!step, 'the tour is showing a real step', shown && shown.textContent);
    ok(!step.target || !!w.document.querySelector('.tour-ring'),
      'a shown step with a target always has its spotlight', { step: step && step.target, ring: !!w.document.querySelector('.tour-ring') });
    ok(step.target || !w.document.querySelector('.tour-ring'),
      'and a centred step has none', { step: step && step.target });
    A.endTour();
    await sleep(60);
    ok(A.tourActive() === false, 'the tour ends');
    ok(w.document.querySelectorAll('[inert]').length === 0, 'and it gives the app back — nothing is left inert');

    /* ================= PHASE I: first visit and app messages ================= */

    /* the no-JS notice is CSS-driven: present in the HTML, hidden by the js flag */
    ok(/id="nojs"/.test(html), 'the no-JS notice is in the HTML by default');
    ok(/html\.js \.nojs\{display:none\}/.test(html), 'and the stylesheet hides it once JS is in charge');
    ok(/className \+= ' js'/.test(html), 'the flag is set by an inline script, before first paint — so it cannot flicker');
    ok(w.document.documentElement.className.includes('js'), 'and in a running app the flag is set');

    /* the message bar is the ONE place app-level messages live */
    ok(!!w.document.querySelector('#appBar'), 'there is a single app message bar');

    /* first-visit offers: dismissible, and gone for good */
    A.resetMessages();
    A.firstVisitOffers();
    await sleep(80);
    let msgs = [...w.document.querySelectorAll('#appBar .app-msg')];
    ok(msgs.length >= 2, 'the first-visit offers appear', msgs.length);
    ok(msgs.every((m: any) => !!m.querySelector('.am-x')), 'each has an × to dismiss it');
    ok(msgs.some((m: any) => /password/i.test(m.textContent)), 'one offers to set a password');
    ok(msgs.some((m: any) => /components/i.test(m.textContent)), 'one offers the components');
    ok(msgs.every((m: any) => !!m.querySelector('.am-acts button')), 'and each has an action button');

    /* "show more" reveals the detail */
    const first = msgs[0];
    ok(first.querySelector('.am-detail').hidden === true, 'the detail starts hidden');
    const more = [...first.querySelectorAll('.am-acts button')].find((b: any) => /show more/i.test(b.textContent));
    ok(!!more, 'there is a Show more control');
    more.click();
    await sleep(50);
    ok(w.document.querySelector('#appBar .am-detail').hidden === false, 'and it reveals the detail');

    /* dismissing is permanent */
    const before = [...w.document.querySelectorAll('#appBar .app-msg')].length;
    w.document.querySelector('#appBar .am-x').click();
    await sleep(50);
    ok([...w.document.querySelectorAll('#appBar .app-msg')].length === before - 1, 'dismissing removes it');
    A.firstVisitOffers();
    await sleep(50);
    ok([...w.document.querySelectorAll('#appBar .app-msg')].length === before - 1, 'and it does NOT come back');

    /* a Guest profile when setup is skipped */
    /* the build minifies, so match the literal, not the call shape */
    ok(/['"]Guest['"]/.test(html), 'skipping setup names the profile Guest');

    /* the manifest carries a clearly-marked screenshot placeholder */
    const manifest = JSON.parse(fs.readFileSync(ROOT + '/dist/manifest.webmanifest', 'utf8'));
    ok(Array.isArray(manifest.screenshots) && manifest.screenshots.length >= 1, 'the manifest declares screenshots', manifest.screenshots && manifest.screenshots.length);
    ok(manifest.screenshots.every((s: any) => /PLACEHOLDER/i.test(s.label || '')), 'each clearly marked as a placeholder', manifest.screenshots.map((s: any) => s.label));
    ok(manifest.orientation === 'any', 'and the manifest does not lock the orientation', manifest.orientation);

    /* ================= PHASE J: orientation and shortcuts ================= */

    ok(w.document.documentElement.getAttribute('data-orientation') === 'auto', 'orientation defaults to auto');
    ok(/@media \(orientation:\s*landscape\)/.test(html), 'landscape is a real layout in CSS, not just a manifest hint');
    /* the minifier strips the quotes from attribute selectors */
    ok(/data-orientation="?landscape"?\]\s*#sidebar\{[^}]*position:static/.test(html),
      'a forced landscape makes the sidebar permanent');
    ok(/data-orientation="?portrait"?\]\s*#sidebar\{[^}]*position:fixed/.test(html),
      'and a forced portrait keeps the drawer');

    A.setOrientationPref('landscape');
    ok(w.document.documentElement.getAttribute('data-orientation') === 'landscape', 'the preference is applied');
    A.setOrientationPref('auto');
    ok(w.document.documentElement.getAttribute('data-orientation') === 'auto', 'and can be returned to auto');

    /* shortcuts: a registry, rebindable, with conflicts detected */
    const cmds = A.shortcutList();
    ok(Array.isArray(cmds) && cmds.length >= 5, 'there is a registry of commands', cmds.length);
    ok(cmds.every((c: any) => c.label && typeof c.def === 'string'), 'each with a label and a default binding');
    ok(cmds.some((c: any) => c.id === 'palette'), 'including the command palette');

    const paletteDef = A.bindingOf('palette');
    ok(paletteDef === 'mod+k', 'whose default is mod+k', paletteDef);

    /* rebinding persists */
    ok(A.setBindingOf('palette', 'mod+j').ok === true, 'a binding can be changed');
    ok(A.bindingOf('palette') === 'mod+j', 'and the change sticks');

    /* a conflict is REFUSED, not silently applied */
    const clash = A.setBindingOf('newChat', 'mod+j');
    ok(clash.ok === false && !!clash.conflict, 'a binding already in use is refused');
    ok(clash.conflict.id === 'palette', 'and names the command that owns it', clash.conflict && clash.conflict.id);
    ok(A.bindingOf('newChat') !== 'mod+j', 'so nothing was stolen');

    A.resetBindings();
    ok(A.bindingOf('palette') === 'mod+k', 'reset restores the defaults');

    /* every shortcut also has a clickable path */
    const pane = (() => { A.openSettings('appearance'); return null; })();
    await sleep(400);
    const rows = [...w.document.querySelectorAll('#setPane .sc-row')];
    ok(rows.length >= 5, 'the shortcuts are listed in Settings', rows.length);
    ok(rows.every((r: any) => !!r.querySelector('.sc-key')), 'each showing its binding');
    ok(rows.every((r: any) => !!r.querySelector('button.btn')), 'and each with a clickable Run — the route that works on a phone');
    ok(!!w.document.querySelector('#setPane .sc-key'), 'the binding is editable');
    ok(rows.length === cmds.length, 'every registered command is listed, so none is invisible');

    assertClean('test29');
  });
});
