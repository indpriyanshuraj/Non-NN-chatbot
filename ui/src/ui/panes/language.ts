// aira · src/ui/panes/language.ts
// General → Language. English is built in; anything else is a pack you download.
//
// The pack REPLACES the string table wholesale, so switching is one swap rather than a
// per-key fallback walk. What a pack does NOT cover falls back to English — and is
// REPORTED below, because a half-translated pack otherwise shows English in places
// nobody looks and reads as "done".

import { el, esc } from '../../lib/utils.js';
import { t, localeList, setLocale, downloadPack, removePack, missList, missCount, clearMisses, currentLocale, packUrl } from '../../app/i18n.js';
import { activeLocaleId } from '../../plugins/manager.js';
import { APP_VERSION } from '../../config.js';
import { openModal, toast } from '../overlays.js';
import { head, note, field, btn } from './common.js';

/** Ask before downloading. A pack is a real fetch, so it is not silent. */
function askDownload(name: string, code: string): Promise<boolean> {
  return new Promise(resolve => {
    const m = openModal(
      '<h3>' + esc(t('language.downloadTitle')) + '</h3>' +
      '<p class="dim">' + esc(t('language.downloadBody', { name })) + '</p>' +
      '<div class="lang-meta"><code>' + esc(packUrl(code)) + '</code></div>' +
      '<div class="mrow" style="margin-top:10px">' +
      '<button type="button" class="btn primary" id="dlOk">' + esc(t('language.download')) + '</button>' +
      '<button type="button" class="btn ghost" id="dlNo">' + esc(t('common.cancel')) + '</button></div>'
    );
    (m.box.querySelector('#dlOk') as HTMLElement).onclick = () => { m.close(); resolve(true); };
    (m.box.querySelector('#dlNo') as HTMLElement).onclick = () => { m.close(); resolve(false); };
  });
}

const errText = (code?: string) =>
  code === 'not-published' ? t('language.errNotPublished')
    : code === 'unreachable' ? t('language.errUnreachable')
    : code === 'empty' ? t('language.errEmpty')
    : t('language.errGeneric');

export function languagePane(): HTMLElement {
  const wrap = el('div', 'pane', null);
  wrap.appendChild(head('language', false));

  const locales = localeList();
  const active = activeLocaleId();
  const render = () => { const host = wrap.parentElement; if (host) { host.innerHTML = ''; host.appendChild(languagePane()); } };

  const choose = async (l: any) => {
    if (l.id === active) return;
    if (l.placeholder) { toast(t('language.notPublishedYet'), 'err'); return; }
    if (!l.installed) {
      if (!(await askDownload(l.name, l.code))) return;
      const r = await downloadPack(l.id);
      if (!r.ok) { toast(errText(r.error), 'err'); render(); return; }
      toast(l.name + ' — ' + t('language.downloaded'), 'ok');
    }
    const res = await setLocale(l.code);
    if (!res.ok) { toast(t('language.errGeneric'), 'err'); render(); return; }
    toast(l.name, 'ok');
    render();
  };

  /* ---------------- the choice ---------------- */
  wrap.appendChild(el('div', 'pane-sec', t('language.active')));
  const sel = document.createElement('select');
  sel.innerHTML = locales.map(l =>
    '<option value="' + l.id + '"' + (active === l.id ? ' selected' : '') + '>' +
    esc(l.name) + (l.placeholder ? ' — ' + t('language.notPublished') : '') + '</option>').join('');
  sel.onchange = () => { const l = locales.find(x => x.id === sel.value); if (l) choose(l); };
  wrap.appendChild(field(t('language.current'), sel));

  /* ---------------- the packs ---------------- */
  wrap.appendChild(el('div', 'pane-sec', t('language.available')));
  for (const l of locales) {
    const inUse = active === l.id;
    const card = el('div', 'plugin-card' + (inUse ? ' on' : ''), null);
    const cov = l.coverage;
    card.innerHTML = '<div class="pc-head"><div class="pc-main"><div class="pc-name">' + esc(l.name) +
      (inUse ? ' <span class="tag">' + esc(t('language.inUse')) + '</span>' : '') +
      (l.builtin ? ' <span class="tag">' + esc(t('language.builtIn')) + '</span>' : '') + '</div>' +
      '<div class="pc-desc">' + esc(l.code) + ' · ' + esc(l.dir) +
      (cov != null && !l.builtin ? ' · ' + cov + '% ' + esc(t('language.coverage')) : '') + '</div>' +
      '<div class="pc-meta">' + esc(l.placeholder ? t('language.notPublished')
        : l.installed ? t('language.installed') : t('language.notInstalled')) + '</div></div></div>';
    const acts = el('div', 'pc-actions', null);
    if (l.placeholder) {
      acts.appendChild(el('span', 'tag', t('language.notPublished')));
    } else if (l.builtin) {
      const use = btn(inUse ? t('language.inUse') : t('language.use'), inUse ? 'btn ghost' : 'btn primary');
      if (inUse) use.disabled = true;
      use.onclick = () => choose(l);
      acts.appendChild(use);
    } else if (l.installed) {
      const use = btn(inUse ? t('language.inUse') : t('language.use'), inUse ? 'btn ghost' : 'btn primary');
      if (inUse) use.disabled = true;
      use.onclick = () => choose(l);
      acts.appendChild(use);
      const rm = btn(t('language.remove'), 'btn ghost');
      rm.onclick = async () => { await removePack(l.id); toast(l.name + ' — ' + t('language.removed'), 'ok'); render(); };
      acts.appendChild(rm);
    } else {
      const dl = btn(t('language.download'), 'btn primary');
      dl.onclick = () => choose(l);
      acts.appendChild(dl);
    }
    (card.querySelector('.pc-head') as HTMLElement).appendChild(acts);
    wrap.appendChild(card);
  }

  /* ---------------- what the pack is missing ----------------
     This is the part that makes a partial pack honest instead of quietly wrong. */
  wrap.appendChild(el('div', 'pane-sec', t('language.missing')));
  const activeLocale = locales.find(l => l.id === active);
  if (!activeLocale || activeLocale.builtin) {
    wrap.appendChild(note(t('language.missingNone')));
  } else {
    const misses = missList();
    const n = missCount();
    if (!n) {
      wrap.appendChild(note(t('language.missingClean')));
    } else {
      wrap.appendChild(note(esc(t('language.missingSome', { n, count: misses.length }))));
      const box = el('div', 'miss-list', null);
      for (const m of misses.slice(0, 40)) {
        const row = el('div', 'miss-row', null);
        row.innerHTML = '<code>' + esc(m.key) + '</code><span>' + m.count + '×</span>';
        box.appendChild(row);
      }
      wrap.appendChild(box);
      const clr = btn(t('language.missingClear'), 'btn ghost');
      clr.onclick = () => { clearMisses(); render(); };
      wrap.appendChild(clr);
    }
  }

  wrap.appendChild(note(esc(t('language.note'))));
  wrap.appendChild(note(esc(t('language.versioned', { v: APP_VERSION }))));
  return wrap;
}
