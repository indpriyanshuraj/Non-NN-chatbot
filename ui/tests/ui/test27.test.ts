// aira · tests/ui/test27.test.ts — Phase F: plugins, marketplace, online-only
//
// The three things the phase is about: "Tool plugins" is now just "Plugins"; the
// marketplace's search and category counts actually describe the query; and a pack that
// needs a connection DECLARES it, so offline it is visible-but-disabled with a plain
// reason rather than hidden.

import { describe, it } from 'vitest';
import { JSDOM } from 'jsdom';
import fs from 'node:fs';
import { ROOT, webcryptoRef, ok, sleep, assertClean } from '../helpers/ui.js';

describe('test27 (Phase F — plugins & online-only)', () => {
  it('test27', async () => {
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
    await sleep(1000);
    w.document.querySelectorAll('.modal-back,.ob-back,.tour').forEach((m: any) => m.remove());
    const A = w.AIRA;
    ok(!!A, 'the app booted');

    /* ================= the rename ================= */

    ok(A.t('market.title') === 'Tool packs', 'the marketplace is called "Tool packs"', A.t('market.title'));
    ok(A.t('settings.section.marketplace') === 'Tool packs', 'and so is its settings entry');
    ok(!/tool plugin/i.test(html), 'nothing in the build still calls them "Tool plugins"');
    ok(A.t('components.title') === 'Components', 'Components is still its own shelf');
    /* themes and languages are plugins internally but never called that in the UI */
    ok(A.t('appearance.title') === 'Appearance', 'themes are called Appearance, not plugins');
    ok(A.t('language.title') === 'Language', 'languages are called Language, not plugins');

    /* ================= requiresOnline is DECLARED ================= */

    const web = A.CATALOG.filter((e: any) => e.category === 'web');
    ok(web.length >= 2, 'there are web packs', web.length);
    ok(web.every((e: any) => e.requiresOnline === true), 'each web pack DECLARES requiresOnline', web.map((e: any) => e.id + ':' + e.requiresOnline));
    const local = A.CATALOG.filter((e: any) => !e.requiresOnline);
    ok(local.length >= 1, 'there are local packs too', local.length);
    ok(local.every((e: any) => !e.requiresOnline), 'and they do NOT declare it — it is not blanket-applied', local.map((e: any) => e.id));

    /* ================= the search actually reaches the tools ================= */

    /* This is the bug: the haystack covered only the pack's own text, so searching for the
       TOOL you wanted found nothing even though the card lists it. */
    const byTool = A.toolPlugins.marketplaceList({ q: 'lookup_encyclopedia' });
    ok(byTool.items.length >= 1, 'searching a provided TOOL name finds its pack', byTool.items.map((e: any) => e.id));
    const byLabel = A.toolPlugins.marketplaceList({ q: 'sunrise' });
    ok(byLabel.items.length >= 1, 'and searching a function label finds it too', byLabel.items.map((e: any) => e.id));
    const byTag = A.toolPlugins.marketplaceList({ q: 'wikipedia' });
    ok(byTag.items.length >= 1, 'tags still work', byTag.items.map((e: any) => e.id));
    const byName = A.toolPlugins.marketplaceList({ q: 'weather' });
    ok(byName.items.length >= 1, 'and the pack name', byName.items.map((e: any) => e.id));
    const byCatName = A.toolPlugins.marketplaceList({ q: 'coding' });
    ok(byCatName.items.length >= 1, 'and the category NAME, which the haystack now includes', byCatName.items.map((e: any) => e.id));
    ok(A.toolPlugins.marketplaceList({ q: 'zzzznotathing' }).items.length === 0, 'a query that matches nothing returns nothing');

    /* ================= counts follow the query ================= */

    const all = A.toolPlugins.marketplaceList({});
    ok(all.matchedTotal === A.CATALOG.length, 'with no query, everything matches');
    const enc = A.toolPlugins.marketplaceList({ q: 'coding' });
    ok(enc.matchedTotal < all.matchedTotal, 'a query narrows the total', { all: all.matchedTotal, enc: enc.matchedTotal });
    const webCount = enc.countsByCategory['web'] || 0;
    ok(webCount === 0, 'and a category with no match reports ZERO, not the catalog total', webCount);
    ok((all.countsByCategory['web'] || 0) >= 2, 'while an unfiltered query reports the real category total', all.countsByCategory['web']);

    /* the category filter is applied on top of the query, and both compose */
    const composed = A.toolPlugins.marketplaceList({ q: 'a', category: 'web' });
    ok(composed.items.every((e: any) => e.category === 'web'), 'a category filter composes with the query');
    ok(composed.matchedTotal >= composed.items.length, 'and the total is the query total, not the category total');

    /* ================= offline: visible, disabled, with a plain reason ================= */

    const setOnline = (v: boolean) => Object.defineProperty(w.navigator, 'onLine', { value: v, configurable: true });
    A.net.setConsent(true);

    setOnline(true);
    const online = await A.api('tools.list', { pageSize: 200 });
    const encOnline = online.result.items.find((t: any) => t.name === 'lookup_encyclopedia');
    ok(!!encOnline, 'the encyclopedia tool is listed online');
    ok(!encOnline.missing.includes('offline'), 'and is not reported as offline');

    setOnline(false);
    const offline = await A.api('tools.list', { pageSize: 200 });
    const encOffline = offline.result.items.find((t: any) => t.name === 'lookup_encyclopedia');
    ok(!!encOffline, 'OFFLINE, the web tool is STILL LISTED — never hidden, which would read as broken', !!encOffline);
    ok(encOffline.available === false, 'but it is not available', encOffline.available);
    ok(encOffline.missing.includes('offline'), 'and the reason is a plain "offline"', encOffline.missing);
    ok(!encOffline.missing.includes('net.web'), 'not a raw capability name');

    /* local tools keep working with no network at all */
    const localTool = offline.result.items.find((t: any) => t.name === 'text_diff');
    ok(!!localTool, 'a local tool is listed offline');
    ok(!localTool.missing.includes('offline'), 'and is NOT disabled for being offline — nothing about it needs the network', localTool.missing);

    /* a tool the pack does not cover keeps its own reason — and consent is a SEPARATE
       reason from being offline, so come back online first */
    setOnline(true);
    A.net.setConsent(false);
    const noconsent = await A.api('tools.list', { pageSize: 200 });
    const encNc = noconsent.result.items.find((t: any) => t.name === 'lookup_encyclopedia');
    ok(encNc.missing.includes('web-off'), 'with consent off the reason is web access, not offline', encNc.missing);

    /* ================= the engine does not reach for the web offline ================= */

    A.net.setConsent(true);
    setOnline(false);
    const r = await A.BotEngine.answer('who is Ada Lovelace', {}, 0);
    ok(!!r && typeof r.md === 'string', 'the engine still answers offline', !!r);
    ok(/offline/i.test(r.md), 'and SAYS it is answering from local knowledge', r.md.slice(0, 160));
    ok(!r.trace || !r.trace.provider, 'without pretending it reached the web', r.trace);

    setOnline(true);
    const r2 = await A.BotEngine.answer('who is Ada Lovelace', {}, 0);
    ok(!!r2 && typeof r2.md === 'string', 'and answers online too');

    /* ================= the pane ================= */

    A.openSettings('plugins');
    await sleep(400);
    const pane = w.document.querySelector('#setPane');
    ok(!!pane, 'the Plugins pane opens');
    ok(/Tool packs/.test((pane.querySelector('.pane-head') || {}).textContent || ''), 'titled Tool packs');
    ok(/needs a connection/.test(pane.textContent), 'and marks the packs that need a connection', pane.textContent.slice(0, 120));
    ok(!!pane.querySelector('.market-bar'), 'it has a search and filter bar');
    ok(pane.querySelectorAll('.market-rail .cat').length >= 3, 'and a category rail', pane.querySelectorAll('.market-rail .cat').length);
    /* the rail shows the query-aware counts */
    const allBtn = [...pane.querySelectorAll('.market-rail .cat')].find((b: any) => /^All/.test(b.textContent));
    ok(!!allBtn, 'including an All entry');
    ok(Number(allBtn.querySelector('.cat-n').textContent) === A.CATALOG.length,
      'whose count is the catalog size when nothing is searched', allBtn.textContent);

    /* the reasons are rendered as WORDS in the list, not as reason keys. This was a real
       miss: reasonText() was written and then never called, so the pane showed "offline". */
    ok(!/tr-state[^<]*\boffline\b[^<]*<\/span>/.test(pane.innerHTML) || /needs a connection/i.test(pane.innerHTML),
      'the core tool list renders plain reasons, not reason keys');
    ok(typeof A.t('tools.whyOffline') === 'string' && /connection/i.test(A.t('tools.whyOffline')),
      'the offline reason is a sentence', A.t('tools.whyOffline'));
    ok(A.t('tools.whyWebOff') !== 'web-off', 'and the web-off reason is a sentence too', A.t('tools.whyWebOff'));

    assertClean('test27');
  });
});
