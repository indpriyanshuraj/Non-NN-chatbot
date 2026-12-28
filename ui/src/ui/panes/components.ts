// aira · src/ui/panes/components.ts
// Components — and the lifecycle they share with everything else installable.
//
// The two states that matter, and the difference between them:
//
//   DISABLED  the payload is still here; we just stop using it. Reversible from THIS
//             card — a disabled item always offers Enable right where it is, never only
//             from a menu somewhere else.
//   DELETED   the cached payload is gone and the space is back. The only irreversible
//             action here, so it reports what it actually freed.
//
// Syntax highlighting lives here rather than in a plugin list: it changes how the app
// renders something, which is what this section is for. The engine's own libraries
// (maths, the POS tagger) are deliberately absent — they are machinery, not a choice.

import { save } from '../../state.js';
import { el, esc, fmtBytes } from '../../lib/utils.js';
import { t } from '../../app/i18n.js';
import { pluginInfo, setEnabled, ensurePlugin } from '../../plugins/registry.js';
import { isAppInstalled, setAppInstalled } from '../../plugins/manager.js';
import { appCatalogEntry } from '../../plugins/catalogs/app.js';
import { applyA11yComponent, a11yComponentReport } from '../a11y-component.js';
import { renderMessages } from '../render.js';
import { toast } from '../overlays.js';
import { head, note, btn } from './common.js';
import {
  lifeStateOf, isDeleted, deleteItem, restoreItem, updateInfo, autoUpdateOf, setAutoUpdate,
} from '../../app/lifecycle.js';

/* App components that are not registry libraries, by catalog id. */
const APP_COMPONENTS = ['a11y-pack'];

/** One lifecycle card. `id` is the catalog id; `payload` is the file to reclaim. */
function lifeCard(o: {
  id: string; title: string; description: string; version: string; license: string;
  installed: boolean; enabled: boolean; payload?: string | null; source?: string;
  onToggle: (on: boolean) => void; onChanged: () => void; extra?: HTMLElement | null;
}) {
  const state = lifeStateOf(o.id, o.installed, o.enabled);
  const card = el('div', 'plugin-card' + (state === 'on' ? ' on' : ''), null);
  /* lifeStateOf returns 'on' | 'off' | 'deleted' — 'off' is the DISABLED state, and it
     used to fall through to the deleted badge, so every disabled item read "deleted". */
  const badge = state === 'on' ? t('life.on') : state === 'off' ? t('life.disabled') : t('life.deleted');
  const cls = state === 'on' ? 'on' : state === 'off' ? 'disabled' : 'deleted';
  card.innerHTML = '<div class="pc-head"><div class="pc-main"><div class="pc-name">' + esc(o.title) +
    ' <span class="tag life-' + cls + '">' + esc(badge) + '</span></div>' +
    '<div class="pc-desc">' + esc(o.description) + '</div>' +
    '<div class="pc-meta">v' + esc(o.version) + ' · ' + esc(o.license) + '</div></div></div>';

  const acts = el('div', 'pc-actions', null);

  if (state === 'deleted') {
    /* Deleting is the one thing that cannot be undone in place, so the way back is the
       most prominent control on the card. */
    const again = btn(t('life.install'), 'btn primary');
    again.onclick = () => { restoreItem(o.id); o.onToggle(true); o.onChanged(); toast(o.title + ' — ' + t('life.reinstallNote'), 'ok'); };
    acts.appendChild(again);
  } else if (state === 'off') {
    /* DISABLED ALWAYS OFFERS ENABLE, HERE. */
    const on = btn(t('life.enable'), 'btn primary');
    on.onclick = () => { o.onToggle(true); o.onChanged(); toast(o.title + ' ' + t('life.enabled'), 'ok'); };
    acts.appendChild(on);
    const del = btn(t('life.delete'), 'btn ghost');
    del.onclick = async () => {
      const r = await deleteItem(o.id, o.payload);
      o.onToggle(false);
      o.onChanged();
      toast(o.title + ' — ' + t(r.note), 'ok');
    };
    acts.appendChild(del);
  } else {
    const off = btn(t('life.disable'), 'btn ghost');
    off.onclick = () => { o.onToggle(false); o.onChanged(); toast(o.title + ' ' + t('life.disabledMsg'), 'ok'); };
    acts.appendChild(off);
    const del = btn(t('life.delete'), 'btn ghost');
    del.onclick = async () => {
      const r = await deleteItem(o.id, o.payload);
      o.onToggle(false);
      o.onChanged();
      toast(o.title + ' — ' + t(r.note), 'ok');
    };
    acts.appendChild(del);
  }
  (card.querySelector('.pc-head') as HTMLElement).appendChild(acts);

  const wrap = el('div', 'life-wrap', null);
  wrap.appendChild(card);

  /* ---- update, honestly ---- */
  const up = updateInfo({ source: o.source, bundled: true });
  const upRow = el('div', 'life-row', null);
  if (up.can) {
    const b = btn(t('life.update'), 'btn');
    b.onclick = () => toast(t('life.updateChecked'), 'ok');
    upRow.appendChild(b);
  } else {
    upRow.innerHTML = '<span class="life-note">' + esc(t('life.update')) + ' — ' + esc(t(up.note)) + '</span>';
  }
  wrap.appendChild(upRow);

  /* ---- auto-update, per item ---- */
  const au = el('label', 'life-row life-auto', null);
  const cb = document.createElement('input');
  cb.type = 'checkbox'; cb.checked = autoUpdateOf(o.id);
  cb.onchange = () => {
    setAutoUpdate(o.id, cb.checked);
    toast(o.title + ' — ' + t(cb.checked ? 'life.autoOn' : 'life.autoOff'), 'ok');
  };
  au.append(cb, el('span', '', t('life.auto')));
  if (!up.can) au.appendChild(el('span', 'life-note', ' · ' + t('life.autoNoop')));
  wrap.appendChild(au);

  if (o.extra) wrap.appendChild(o.extra);
  return wrap;
}

export function componentsPane(): HTMLElement {
  const wrap = el('div', 'pane', null);
  wrap.appendChild(head('components', false));

  const rerender = () => { const host = wrap.parentElement; if (host) { host.innerHTML = ''; host.appendChild(componentsPane()); } };

  /* ---------------- registry components ---------------- */
  wrap.appendChild(el('div', 'pane-sec', t('components.installed')));
  const comps = pluginInfo().filter((p: any) => p.family === 'component');
  if (!comps.length) wrap.appendChild(note(t('components.none')));
  for (const p of comps as any[]) {
    const id = 'lib-' + p.name;
    wrap.appendChild(lifeCard({
      id, title: p.title, description: t('life.highlightDesc'), version: '1.0.0', license: 'BSD-3',
      installed: true, enabled: p.enabled, payload: p.src, source: p.bundled ? 'bundled' : 'remote',
      onToggle: (on) => { setEnabled(p.name, on); save(); renderMessages(); if (on) ensurePlugin(p.name); },
      onChanged: rerender,
      extra: el('p', 'pane-note', esc(p.provides.join(' · '))),
    }));
  }

  /* ---------------- app components ---------------- */
  wrap.appendChild(el('div', 'pane-sec', t('components.behaviour')));
  for (const id of APP_COMPONENTS) {
    const e = appCatalogEntry(id);
    if (!e) continue;
    const extra = el('div', 'life-extra', null);
    const on = isAppInstalled(id);
    if (on && !isDeleted(id)) {
      const rep = el('div', 'a11y-report', null);
      for (const r of a11yComponentReport()) {
        const row = el('div', 'ar-row', null);
        row.innerHTML = '<span class="ar-set">' + esc(r.what) + '</span><span class="ar-val">' + esc(r.detail) + '</span>';
        rep.appendChild(row);
      }
      extra.appendChild(rep);
    } else if (isDeleted(id)) {
      extra.appendChild(note(t('life.a11yDeleted')));
    } else {
      extra.appendChild(note(t('components.a11yOffNote')));
    }
    wrap.appendChild(lifeCard({
      id, title: e.name, description: e.description, version: e.version, license: e.license,
      installed: on, enabled: on, payload: null, source: e.source,
      onToggle: (v) => { setAppInstalled(id, v); applyA11yComponent(); renderMessages(); },
      onChanged: rerender,
      extra,
    }));
  }

  wrap.appendChild(note(esc(t('components.note'))));
  return wrap;
}
