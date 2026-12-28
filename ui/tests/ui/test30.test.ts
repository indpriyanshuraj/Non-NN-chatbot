// aira · tests/ui/test30.test.ts — Phases K, L and M (the premium finish)
//
// K: setup is a quiet sheet, not a welcome show; the tour is five steps and is OFFERED by a
//    banner rather than auto-started.
// L: Settings on a phone is a LIST, then a pushed section, and Back returns to the list.
// M: the menu button says Help; the marketplace is Tool packs; Developer is hidden until App
//    status turns it on; Theme is a gallery, not a shop.

import { describe, it } from 'vitest';
import { JSDOM } from 'jsdom';
import fs from 'node:fs';
import { ROOT, webcryptoRef, ok, sleep, assertClean } from '../helpers/ui.js';

describe('test30 (Phases K, L, M — the premium finish)', () => {
  it('test30', async () => {
    const html = fs.readFileSync(ROOT + '/dist/aira-standalone.html', 'utf8');
    const dom = new JSDOM(html, {
      runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://localhost/',
      beforeParse(w: any) {
        try { Object.defineProperty(w, 'crypto', { value: webcryptoRef, configurable: true }); } catch (e) { }
        /* A narrow screen, so the phone rules (list → push) apply. Everything else is false. */
        w.matchMedia = (q: string) => ({ matches: /max-width:\s*820px/.test(q), media: q, addListener() { }, removeListener() { } });
        w.scrollTo = () => { }; w.HTMLElement.prototype.scrollTo = () => { };
        w.fetch = () => Promise.reject(new Error('no network in test'));
      },
    });
    const w: any = dom.window;
    await sleep(1100);
    w.document.querySelectorAll('.modal-back,.ob-back,.tour').forEach((m: any) => m.remove());
    const A = w.AIRA;
    const $ = (s: string) => w.document.querySelector(s);
    const $$ = (s: string) => [...w.document.querySelectorAll(s)];

    /* ================= PHASE K: setup replaces the welcome ================= */
    A.startWelcome();
    await sleep(90);
    ok(!!$('.ob-back.setup') && !!$('.setup-sheet'), 'setup: the sheet appears');
    ok(!$('.ob-orb') && !$('.ob-line'), 'setup: no orb and no typewriter — it is a quiet sheet');
    ok(!!$('.setup-input') && $$('.setup-preset').length >= 3, 'setup: a name field and a row of presets');
    ok($$('.setup-preset.on').length === 1 && /Balanced/i.test($('.setup-preset.on').textContent),
      'setup: Balanced is the one already selected');
    ok(!!$('.ob-skip'), 'setup: Skip is present');
    ok(/['"]Guest['"]/.test(html), 'setup: skipping names the profile Guest');
    /* a second sheet cannot stack on the first */
    A.startWelcome();
    await sleep(40);
    ok($$('.ob-back').length === 1, 'setup: a second sheet cannot open over the first');
    $('.ob-back').remove();

    /* ================= PHASE K: the tour is five steps, offered not imposed ================= */
    ok(Array.isArray(A.TOUR_STEPS) && A.TOUR_STEPS.length === 5, 'tour: five steps', A.TOUR_STEPS && A.TOUR_STEPS.length);
    ok(A.TOUR_STEPS.every((s: any) => typeof s.title === 'string' && 'target' in s), 'tour: each step is a plain declaration');
    ok(typeof A.TOUR_STEPS[0].skipIf === 'function', 'tour: the menu step declares itself skippable by layout');
    ok(typeof A.TOUR_STEPS[4].body === 'function', 'tour: the palette step resolves its body at draw time');
    ok(/Ctrl/.test(A.TOUR_STEPS[4].body()), 'tour: with a keyboard it names the shortcut');
    ok(!/Ctrl/.test(A.TOUR_STEPS[2].body as string), 'tour: the theme step does not mention a shortcut');

    A.resetMessages();
    A.firstVisitOffers();
    await sleep(80);
    const bar = $$('#appBar .app-msg');
    ok(bar.length >= 3, 'messages: the first-visit offers appear', bar.length);
    ok(bar.some((m: any) => /tour/i.test(m.textContent)), 'tour: it is OFFERED by a banner');
    ok(bar.every((m: any) => !!m.querySelector('.am-x')), 'messages: each banner is dismissible');

    /* ================= PHASE M: Help, Tool packs, the gallery, Developer ================= */
    ok($('#btnOthers').textContent.trim() === 'Help', 'menu: the sidebar button says Help, not More');
    ok(A.t('others.title') === 'Help', 'menu: the window is titled Help');
    ok(A.t('market.title') === 'Tool packs', 'tool packs: the marketplace is titled Tool packs');
    ok(A.t('settings.section.plugins') === 'Tool packs', 'tool packs: and so is its settings entry');

    A.openSettings('appearance');
    await sleep(120);
    ok($$('#setPane .theme-grid .theme-card').length === 3, 'gallery: three tall mode swatches');
    ok(!!$('#setPane .pal-grid'), 'gallery: the palette grid renders');
    ok(!$('#setPane .market-list'), 'gallery: there is no install list — a palette is not installed');
    ok(!!$('#setPane .gallery-actions'), 'gallery: Create and Import are text buttons under the gallery');
    ok($$('#setPane .theme-card.on').length === 1, 'gallery: exactly one mode is ringed');

    /* Developer is hidden until App status turns it on */
    ok(!$('#settingsPage .set-nav-item[data-section="developer"]'), 'developer: hidden by default');
    A.state.settings.developerEnabled = true;
    A.refreshSettingsNav();
    await sleep(60);
    ok(!!$('#settingsPage .set-nav-item[data-section="developer"]'), 'developer: appears once App status turns it on');
    A.state.settings.developerEnabled = false;
    A.refreshSettingsNav();
    await sleep(40);
    ok(!$('#settingsPage .set-nav-item[data-section="developer"]'), 'developer: and hides again when switched off');
    A.closeSettings();
    await sleep(40);

    /* ================= PHASE L: Settings is a LIST, then a pushed section ================= */
    A.openSettings();                 // no section → the list
    await sleep(90);
    ok(!!$('#settingsPage'), 'settings: opens');
    ok(!$('#settingsPage').classList.contains('set-pushed'), 'settings (narrow): opens on the LIST');
    $('#settingsPage .set-nav-item[data-section="appearance"]').click();
    await sleep(70);
    ok($('#settingsPage').classList.contains('set-pushed'), 'settings (narrow): choosing a section PUSHES it');
    ok($('#settingsPage').classList.contains('set-pushed') && !!$('#setPane .pal-grid'), 'settings (narrow): the pushed pane is the one that renders');
    A.settingsBack();
    await sleep(50);
    ok(!!$('#settingsPage') && !$('#settingsPage').classList.contains('set-pushed'),
      'settings (narrow): Back returns to the LIST, not the chat');
    A.settingsBack();
    await sleep(50);
    ok(!$('#settingsPage'), 'settings (narrow): Back from the list closes Settings');

    assertClean('test30');
  });
});
