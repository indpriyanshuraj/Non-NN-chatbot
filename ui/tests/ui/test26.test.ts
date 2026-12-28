// aira · tests/ui/test26.test.ts — Phase E: language packs
//
// The three things the phase is about: the table swaps WHOLESALE, a missing string falls
// back to English AND is reported rather than silently showing a raw key, and a pack that
// is not here yet asks to be downloaded instead of pretending the choice took.

import { describe, it } from 'vitest';
import { JSDOM } from 'jsdom';
import fs from 'node:fs';
import { ROOT, webcryptoRef, ok, sleep, assertClean } from '../helpers/ui.js';

const PACK = JSON.stringify({
  code: 'hi-IN', name: 'हिन्दी', dir: 'ltr',
  strings: { 'settings.title': 'सेटिंग्स', 'nav.help': 'सहायता', 'common.save': 'सहेजें', 'nav.newChat': 'नई चैट' },
});

describe('test26 (Phase E — language packs)', () => {
  it('test26', async () => {
    const html = fs.readFileSync(ROOT + '/dist/aira-standalone.html', 'utf8');
    const dom = new JSDOM(html, {
      runScripts: 'dangerously', pretendToBeVisual: true, url: 'http://localhost/',
      beforeParse(w: any) {
        try { Object.defineProperty(w, 'crypto', { value: webcryptoRef, configurable: true }); } catch (e) { }
        w.matchMedia = w.matchMedia || ((q: string) => ({ matches: false, media: q, addListener() { }, removeListener() { } }));
        w.scrollTo = () => { }; w.HTMLElement.prototype.scrollTo = () => { };
        // the pack is served by this stub, so the download path is exercised for real
        w.__packs = {};
        w.fetch = (url: string) => {
          const code = String(url).split('/').pop()!.split('?')[0].replace('.json', '');
          const body = w.__packs[code];
          if (!body) return Promise.resolve({ ok: false, status: 404, json: () => Promise.reject(new Error('nf')) });
          return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(JSON.parse(body)) });
        };
      },
    });
    const w: any = dom.window;
    await sleep(1000);
    w.document.querySelectorAll('.modal-back,.ob-back,.tour').forEach((m: any) => m.remove());
    const A = w.AIRA;
    ok(!!A, 'the app booted');

    /* ================= English is built in ================= */

    const locs = A.localeList();
    ok(locs.some((l: any) => l.code === 'en-IN' && l.builtin), 'English is registered and built in');
    ok(locs.some((l: any) => l.code === 'en-IN' && l.installed), 'and is preinstalled');
    ok(A.currentLocale() === 'en-IN', 'and is active by default');
    ok(A.t('settings.title') === 'Settings', 't() resolves from the built-in table');
    ok(A.missCount() === 0, 'with nothing reported missing');

    /* ================= the URL carries the app version ================= */

    const url = A.packUrl('hi-IN');
    ok(/\/locales\/hi-IN\.json\?v=/.test(url), 'the pack URL names the locale and carries a version', url);
    const ver = html.match(/APP_VERSION\s*=\s*["']([^"']+)/);
    ok(/v=\d+\.\d+\.\d+/.test(url), 'and the version is a real app version', url);
    ok(!/manifest/.test(url), 'there is no separate pack manifest — the app version IS the pack version');

    /* ================= a pack that is not here asks to be downloaded ================= */

    const before = await A.setLocale('hi-IN');
    ok(before.ok === false, 'selecting a pack that is not downloaded does not silently succeed');
    ok(before.needsDownload === true, 'it asks to be downloaded instead', before);
    ok(A.currentLocale() === 'en-IN', 'and the language did NOT change — no half-applied choice');

    /* ================= download ================= */

    w.__packs['hi-IN'] = PACK;
    const dl = await A.downloadPack('locale-hi');
    ok(dl.ok === true, 'the pack downloads', dl);
    ok(dl.strings === 4, 'and reports how many strings arrived', dl.strings);
    ok(A.packInstalled('locale-hi') === true, 'and it is now installed');

    /* a pack that is not published is refused, honestly */
    const missing = await A.downloadPack('locale-ta');
    ok(missing.ok === false, 'an unpublished pack fails');
    ok(missing.error === 'not-published', 'and says exactly why', missing.error);

    /* ================= the swap is wholesale ================= */

    const set = await A.setLocale('hi-IN');
    ok(set.ok === true, 'now the language can be chosen', set);
    ok(A.currentLocale() === 'hi-IN', 'and it is active');
    ok(A.t('settings.title') === 'सेटिंग्स', 't() now resolves from the PACK', A.t('settings.title'));
    ok(A.t('nav.help') === 'सहायता', 'for every key the pack carries');
    ok(w.document.documentElement.getAttribute('lang') === 'hi-IN', 'and the document says so');

    /* ================= static HTML is translated too =================
       The partials carry their own English text, which never passes through t(). Without
       a pass over the marked elements, a pack would only half-apply. */
    ok(/data-i18n="nav.newChat"/.test(html), 'the sidebar new-chat button is marked for translation');
    ok(/data-i18n-attr="placeholder:nav.searchChats/.test(html), 'and the search placeholder, which is an attribute');
    const staticBtn = w.document.querySelector('#btnNewChat [data-i18n]');
    ok(!!staticBtn, 'the marked element exists in the built document');
    ok(staticBtn.textContent === 'नई चैट', 'and the pack translated it', staticBtn.textContent);
    const search = w.document.querySelector('#searchChats');
    ok(!!search, 'the search input exists');

    /* ================= a miss falls back AND is reported ================= */

    ok(A.t('common.save') === 'सहेजें', 'a covered key resolves from the pack');
    ok(A.t('common.delete') === 'Delete', 'a key the pack does NOT carry falls back to English', A.t('common.delete'));
    ok(A.missCount() >= 1, 'and the miss is recorded, not silent', A.missCount());
    const miss = A.missList().find((m: any) => m.key === 'common.delete');
    ok(!!miss, 'the missing key is named in the report', A.missList());
    ok(miss.count >= 1, 'with a count', miss);
    ok(!A.missList().some((m: any) => m.key === 'common.save'), 'and covered keys are not reported as missing');

    /* repeated lookups count, they do not flood */
    A.t('common.delete'); A.t('common.delete');
    ok(A.missList().find((m: any) => m.key === 'common.delete').count >= 3, 'a repeated miss is counted');

    /* a truly unknown key still shows the key itself, and is reported */
    ok(A.t('no.such.key.at.all') === 'no.such.key.at.all', 'an unknown key shows itself');
    ok(A.missList().some((m: any) => m.key === 'no.such.key.at.all'), 'and is reported too');

    ok(A.clearMisses() === undefined, 'the report can be cleared');
    ok(A.missCount() === 0, 'and it empties');

    /* ================= coverage is honest ================= */

    const cov = A.packCoverage('locale-hi');
    ok(typeof cov === 'number' && cov > 0 && cov < 100, 'a partial pack reports partial coverage', cov);
    ok(A.packCoverage('locale-en') === 100, 'English is 100% by definition');

    /* ================= untrusted input is filtered ================= */

    w.__packs['hi-IN'] = JSON.stringify({ code: 'hi-IN', strings: { 'a.ok': 'fine', 'b.bad': 42, 'c.big': 'x'.repeat(5000), 'd.arr': ['no'] } });
    await A.removePack('locale-hi');
    const dl2 = await A.downloadPack('locale-hi');
    ok(dl2.ok === true && dl2.strings === 1, 'only real strings survive sanitising', dl2);
    /* removing the pack reverted the table to English, so re-select to swap the new one in */
    ok(A.t('a.ok') === 'a.ok', 'with the pack removed, lookups are back on English');
    await A.setLocale('hi-IN');
    ok(A.t('a.ok') === 'fine', 'a valid string is kept');

    /* ================= removing forgets the data, keeps nothing stale ================= */

    await A.removePack('locale-hi');
    ok(A.packInstalled('locale-hi') === false, 'removing forgets the pack');
    const after = await A.setLocale('hi-IN');
    ok(after.needsDownload === true, 'and choosing it again asks to download again', after);

    /* ================= the pane ================= */

    await A.setLocale('en-IN');
    A.openSettings('language');
    await sleep(300);
    const pane = w.document.querySelector('#setPane');
    ok(!!pane, 'the language pane opens');
    ok(/Language/.test(pane.textContent), 'and is titled');
    ok(/हिन्दी/.test(pane.textContent), 'it lists the Hindi pack');
    ok(/Add/.test(pane.textContent) || /Use/.test(pane.textContent), 'offering an add or a use action');
    ok(/built in/.test(pane.textContent), 'and marks English as built in');
    ok(/not published/i.test(pane.textContent), 'and marks the unpublished one as such');

    assertClean('test26');
  });
});
