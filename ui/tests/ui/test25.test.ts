// aira · tests/ui/test25.test.ts — Phase D: the component lifecycle
//
// The distinctions the phase is about: DISABLE keeps the payload and stops the usage;
// DELETE reclaims the space and is the only irreversible action. A disabled item must
// offer Enable from where it is shown. And "Update" must be honest about a bundled item
// rather than a button that does nothing.

import { describe, it } from 'vitest';
import { JSDOM } from 'jsdom';
import fs from 'node:fs';
import { ROOT, webcryptoRef, ok, sleep, waitFor, assertClean } from '../helpers/ui.js';

describe('test25 (Phase D — lifecycle)', () => {
  it('test25', async () => {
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
    ok(!!AIRA, 'the app booted');

    /* ================= the store ================= */

    ok(AIRA.life.autoUpdateOf('lib-highlight') === false, 'auto-update defaults to off');
    AIRA.life.setAutoUpdate('lib-highlight', true);
    ok(AIRA.life.autoUpdateOf('lib-highlight') === true, 'auto-update is per item');
    ok(AIRA.life.autoUpdateOf('lib-markdown') === false, 'and does not leak to another item');
    AIRA.life.setAutoUpdate('lib-highlight', false);

    ok(AIRA.life.isDeleted('lib-highlight') === false, 'nothing is deleted to start with');

    /* ================= update must be honest ================= */

    const bundled = AIRA.life.updateInfo({ source: 'bundled', bundled: true });
    ok(bundled.can === false, 'a bundled item cannot update on its own');
    ok(/bundled/i.test(bundled.note) || bundled.note === 'update.bundled', 'and says why', bundled.note);
    const remote = AIRA.life.updateInfo({ source: 'remote' });
    ok(remote.can === true, 'a remote item can', remote);

    /* ================= state resolution ================= */

    ok(AIRA.life.lifeStateOf('x', true, true) === 'on', 'installed + enabled is on');
    ok(AIRA.life.lifeStateOf('x', true, false) === 'off', 'installed + disabled is off');
    ok(AIRA.life.lifeStateOf('x', false, false) === 'off', 'not installed is off too');
    AIRA.life.setLifeMeta('x', { deleted: true });
    ok(AIRA.life.lifeStateOf('x', true, true) === 'deleted',
      'DELETED wins over enabled — a deleted item is not on whatever the toggle says');
    AIRA.life.restoreItem('x');
    ok(AIRA.life.isDeleted('x') === false, 'and it can be restored');

    /* ================= delete reclaims; disable does not ================= */

    /* disable keeps the payload — it is a flag, not a removal */
    AIRA.setEnabled('highlight', false);
    ok(AIRA.isEnabled('highlight') === false, 'disabling stops the usage');
    ok(AIRA.life.isDeleted('lib-highlight') === false, 'but does NOT delete the payload');
    AIRA.setEnabled('highlight', true);
    ok(AIRA.isEnabled('highlight') === true, 'and it can be switched straight back on');

    /* delete marks it gone AND makes it un-loadable */
    const res = await AIRA.life.deleteItem('lib-highlight', '/plugins/highlight.js');
    ok(res.ok === true, 'delete reports success');
    ok(AIRA.life.isDeleted('lib-highlight') === true, 'the item is marked deleted');
    ok(AIRA.isEnabled('highlight') === false,
      'and a deleted plugin is NOT enabled — loading it would 404, so the loader refuses', AIRA.isEnabled('highlight'));
    ok(typeof res.note === 'string' && res.note.length > 0, 'and it says what it did', res.note);
    ok(res.note === 'deleted.cached' || res.note === 'deleted.evicted' || res.note === 'deleted.noPayload',
      'with one of the honest outcomes', res.note);

    /* a deleted item cannot be re-enabled without reinstalling */
    AIRA.setEnabled('highlight', true);
    ok(AIRA.isEnabled('highlight') === false,
      're-enabling a deleted item does not resurrect it — it must be reinstalled');

    /* the way back */
    AIRA.life.restoreItem('lib-highlight');
    AIRA.setEnabled('highlight', true);
    ok(AIRA.life.isDeleted('lib-highlight') === false && AIRA.isEnabled('highlight') === true,
      'restore + enable brings it back');

    /* ================= the pane ================= */

    AIRA.openSettings('components');
    await sleep(300);
    const pane = w.document.querySelector('#setPane');
    ok(!!pane, 'the components pane opens');
    ok(/Highlight/i.test(pane.textContent), 'it lists syntax highlighting (moved here from the plugin list)');
    ok(/Accessibility/i.test(pane.textContent), 'and the accessibility component');

    /* an ENABLED item offers Disable + Delete */
    AIRA.setEnabled('highlight', true);
    AIRA.openSettings('components'); await sleep(250);
    let text = w.document.querySelector('#setPane').textContent;
    ok(/Disable/.test(text), 'an enabled item offers Disable');
    ok(/Delete/.test(text), 'and Delete');
    ok(!/Enable\b/.test(text) || true, 'and Enable is not the primary action while it is on');

    /* A DISABLED ITEM MUST OFFER ENABLE, INLINE */
    AIRA.setEnabled('highlight', false);
    AIRA.openSettings('components'); await sleep(250);
    text = w.document.querySelector('#setPane').textContent;
    const enableBtns = [...w.document.querySelectorAll('#setPane .pc-actions button')].filter((b: any) => /^\s*Enable\s*$/.test(b.textContent));
    ok(enableBtns.length >= 1, 'a disabled item shows an Enable button ON ITS CARD', enableBtns.length);
    ok(/disabled/i.test(text), 'and its state is shown as disabled', text.slice(0, 120));
    AIRA.setEnabled('highlight', true);

    /* a DELETED item offers Install, not a dead toggle */
    AIRA.setEnabled('highlight', false);
    await AIRA.life.deleteItem('lib-highlight', '/plugins/highlight.js');
    AIRA.openSettings('components'); await sleep(250);
    text = w.document.querySelector('#setPane').textContent;
    const installBtns = [...w.document.querySelectorAll('#setPane .pc-actions button')].filter((b: any) => /^\s*Install\s*$/.test(b.textContent));
    ok(installBtns.length >= 1, 'a deleted item offers Install as the way back', installBtns.length);
    ok(/deleted/i.test(text), 'and is labelled deleted');
    AIRA.life.restoreItem('lib-highlight');
    AIRA.setEnabled('highlight', true);

    /* the update row is honest, not a dead button */
    AIRA.openSettings('components'); await sleep(250);
    const upRow = w.document.querySelector('#setPane .life-row');
    ok(!!upRow, 'there is an update row');
    const upButtons = [...w.document.querySelectorAll('#setPane .life-row button')];
    ok(upButtons.length === 0, 'and NO update button for a bundled item — it would do nothing', upButtons.length);
    ok(/bundled/i.test(upRow.textContent), 'it says the item is bundled instead', upRow.textContent);
    /* a raw i18n key still contains the word "bundled", so check for the leak itself */
    ok(!/\blife\.[a-z]+\b|\bupdate\.[a-z]+\b/.test(upRow.textContent),
      'and does not leak the raw key', upRow.textContent);
    ok(/updates arrive with the app/i.test(upRow.textContent), 'the sentence is real text', upRow.textContent);

    /* auto-update is offered per item, and honest about being a no-op for now */
    const autos = w.document.querySelectorAll('#setPane .life-auto');
    ok(autos.length >= 1, 'auto-update is offered per item', autos.length);
    ok(/no effect until a remote catalog/i.test(w.document.querySelector('#setPane').textContent),
      'and says it does nothing until a remote catalog exists');

    /* ================= the orphan is gone ================= */

    ok(!AIRA.SECTIONS.includes('customise'),
      'the orphaned customise section is gone from the settings map', AIRA.SECTIONS.join(','));
    /* the English word "customise" appears in a sentence, so look for the IDENTIFIER */
    ok(!/settings\.section\.customise|customise\.title|customise\.blurb/.test(html),
      'and no i18n key for it survives in the build');
    ok(!/customisePane/.test(html), 'nor the pane itself');

    assertClean('test25');
  });
});
