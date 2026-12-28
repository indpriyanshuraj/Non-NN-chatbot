// aira · src/ui/panes/marketplace.ts
// PLUGINS — the MCP-style family. Install a pack, then allow or deny each
// function it provides. Core tools (no owning plugin) are listed too, so one
// screen answers "what can this assistant actually do right now?".

import { state, save } from '../../state.js';
import { el, esc, fmtBytes } from '../../lib/utils.js';
import { t } from '../../app/i18n.js';
import { api } from '../../api/client.js';
import { CATEGORIES } from '../../plugins/tools/catalog.js';
import { install, marketplaceList, setFunction, uninstall } from '../../plugins/tools/manager.js';
import { providerStates, resetLimits } from '../../net/ratelimit.js';
import { cacheClear } from '../../net/cache.js';
import { netEnabled } from '../../net/fetch.js';
import { ensureConsent } from '../consent.js';
import { runWebTool } from '../../tools/web.js';
import { toast } from '../overlays.js';
import { head, note, field, row, btn, textInput } from './common.js';
import { debounce } from '../../lib/utils.js';

/* A tool that is not usable says WHY, in words. `offline` and `web-off` are the plain
   reasons the manifest's requiresOnline declaration produces. */
function reasonText(m: string): string {
  if (m === 'offline') return t('tools.whyOffline');
  if (m === 'web-off') return t('tools.whyWebOff');
  if (m === 'permission') return t('tools.whyPermission');
  if (m.startsWith('plugin:')) return t('tools.whyPlugin') + ' ' + m.slice(7);
  return m;
}

  /* ---------------- plugins (the marketplace) ---------------- */
export function marketplacePane(): HTMLElement {
  const wrap = el('div', 'pane');
  wrap.appendChild(head('market'));

  /* web access master switch */
  const netRow = el('div', 'market-net');
  const netCb = document.createElement('input');
  netCb.type = 'checkbox'; netCb.checked = netEnabled();
  netCb.onchange = async () => {
    if (netCb.checked) { const ok = await ensureConsent(); if (!ok) { netCb.checked = false; return; } }
    else { (state.settings as any).netConsent = false; save(); }
    toast(netEnabled() ? t('market.netOn') : t('market.netOff'), 'ok');
    render(); render();
  };
  const netLab = el('label', 'p-tog');
  netLab.append(netCb, el('span', null, '<b>' + esc(t('market.net')) + '</b> — ' + esc(netEnabled() ? t('market.netOn') : t('market.netOff'))));
  netRow.appendChild(netLab);
  wrap.appendChild(netRow);

  /* search + category filter */
  const bar = el('div', 'market-bar');
  const search = textInput('', 'text', 'Search plugins…');
  const catSel = document.createElement('select');
  catSel.innerHTML = '<option value="">All categories</option>' + CATEGORIES.map(c => '<option value="' + c.id + '">' + esc(c.name) + '</option>').join('');
  bar.append(search, catSel);
  wrap.appendChild(bar);

  const rail = el('div', 'market-rail');
  const list = el('div', 'market-list');
  const render = () => {
    const q = search.value.trim();
    const cat = catSel.value;
    const { items, installedCount, total } = marketplaceList({ q, category: cat });

    rail.innerHTML = '';
    const counts = marketplaceList({}).items;
    const mkCat = (id: string, name: string, n: number) => {
      const b = el('button', 'cat' + ((cat === id) ? ' on' : ''));
      b.innerHTML = '<span>' + esc(name) + '</span><span class="cat-n">' + n + '</span>';
      b.onclick = () => { catSel.value = id; render(); };
      return b;
    };
    rail.appendChild(mkCat('', 'All', counts.length));
    for (const c of CATEGORIES) {
      const n = counts.filter(e => e.category === c.id).length;
      if (!n && c.id !== 'core') { const b = mkCat(c.id, c.name, 0); b.classList.add('empty'); rail.appendChild(b); continue; }
      rail.appendChild(mkCat(c.id, c.name, n));
    }

    list.innerHTML = '';
    list.appendChild(el('div', 'pane-sec', installedCount + ' of ' + total + ' installed'));
    if (!items.length) { list.appendChild(note(t('market.empty'))); return; }
    for (const e of items) {
      const card = el('div', 'plugin-card' + (e.installed ? ' on' : ''));
      const head2 = el('div', 'pc-head');
      head2.innerHTML = '<div class="pc-main"><div class="pc-name">' + esc(e.name) +
        (e.thirdParty ? ' <span class="tag warn">third-party</span>' : '') +
        (e.source === 'remote' ? ' <span class="tag">remote</span>' : '') + '</div>' +
        '<div class="pc-desc">' + esc(e.description) + '</div>' +
        '<div class="pc-meta">v' + esc(e.version) + ' · ' + fmtBytes(e.size) + ' · ' + esc(e.license) + ' · ' + esc(e.category) + '</div></div>';
      const actions = el('div', 'pc-actions');
      if (e.placeholder) {
        const soon = el('span', 'tag', 'Not published yet');
        actions.appendChild(soon);
      } else {
        const btnInstall = btn(e.installed ? t('market.remove') : t('market.install'), e.installed ? 'btn ghost' : 'btn primary');
        btnInstall.onclick = () => {
          if (e.installed) { uninstall(e.id); toast(e.name + ' removed', 'ok'); }
          else { install(e.id); toast(e.name + ' installed', 'ok'); }
          render(); render();
        };
        actions.appendChild(btnInstall);
      }
      head2.appendChild(actions);
      card.appendChild(head2);

      const fnBox = el('div', 'pc-functions');
      fnBox.appendChild(el('div', 'pc-fn-lab', t('market.functions') + ' — ' + e.allowedCount + '/' + e.provides.length + ' ' + t('market.allowed')));
      for (const f of e.provides) {
        const row2 = el('label', 'fn-row');
        const cb2 = document.createElement('input');
        cb2.type = 'checkbox'; cb2.checked = f.allowed && !e.placeholder; cb2.disabled = !e.installed || !!e.placeholder;
        cb2.onchange = () => { setFunction(f.tool, cb2.checked); toast(f.label + (cb2.checked ? ' allowed' : ' denied'), 'ok'); render(); };
        row2.append(cb2, el('span', null, esc(f.label) + ' <code>' + esc(f.tool) + '</code>'));
        if (e.installed && !e.placeholder) {
          const test = el('button', 'fn-test', t('market.test'));
          test.onclick = async () => {
            const okNet = await ensureConsent();
            if (!okNet) return;
            const sample: any = { query: 'Ada Lovelace', q: 'Ada Lovelace', word: 'hello', city: 'Delhi', country: 'India', package: 'requests', latitude: 28.6, longitude: 77.2, originalText: 'a\nb', modifiedText: 'a\nc', text: 'a b a b', find: 'a', replace: 'x' };
            try {
              const r = await runWebTool(f.tool, sample);
              toast(r ? (r.output || '').slice(0, 120) : 'no result', 'ok');
            } catch (err: any) { toast('Test failed: ' + (err && err.message || err), 'err'); }
          };
          row2.appendChild(test);
        }
        fnBox.appendChild(row2);
      }
      card.appendChild(fnBox);
      list.appendChild(card);
    }
  };
  search.oninput = debounce(render, 120); catSel.onchange = render;
  const body = el('div', 'market-body');
  body.append(rail, list);
  wrap.appendChild(body);
  render();

  /* providers + budgets */
  wrap.appendChild(el('div', 'pane-sec', t('market.providers')));
  const prov = el('div', 'tool-list');
  const states = providerStates();
  if (!states.length) prov.appendChild(note('No requests made yet this session.'));
  for (const st of states) {
    const r = el('div', 'tool-row' + (st.cooldownMs > 0 ? ' off' : ''));
    r.innerHTML = '<span class="tr-name">' + esc(st.name) + '</span><span class="tr-state">' +
      st.usedMinute + '/' + st.limitMinute + ' per min · ' + st.usedHour + '/' + st.limitHour + ' per hour' +
      (st.cooldownMs > 0 ? ' · cooling down ' + Math.ceil(st.cooldownMs / 1000) + 's' : '') + '</span>';
    prov.appendChild(r);
  }
  wrap.appendChild(prov);
  const rl = btn('Reset limits', 'btn ghost');
  rl.onclick = () => { resetLimits(); toast('Rate limits reset', 'ok'); render(); };
  const cc = btn('Clear response cache', 'btn ghost');
  cc.onclick = async () => { await cacheClear(); toast('Cache cleared', 'ok'); };
  wrap.appendChild(row(rl, cc));

  /* core tools */
  wrap.appendChild(el('div', 'pane-sec', t('market.core')));
  const lvl = document.createElement('select');
  lvl.innerHTML = [0, 1, 2].map(n => '<option value="' + n + '"' + ((state.settings.toolsUnlockLevel == null ? 2 : state.settings.toolsUnlockLevel) === n ? ' selected' : '') + '>' + esc(t('tools.unlock.' + n)) + '</option>').join('');
  lvl.onchange = () => { state.settings.toolsUnlockLevel = parseInt(lvl.value); save(); render(); render(); };
  wrap.appendChild(field(t('tools.unlock'), lvl));
  const core = el('div', 'tool-list');
  core.appendChild(note('Loading…'));
  wrap.appendChild(core);
  api<any>('tools.list', { pageSize: 200 }).then(r => {
    core.innerHTML = '';
    if (!r.ok) { core.appendChild(note('Tool list unavailable.')); return; }
    const byCat: Record<string, any[]> = {};
    for (const it of r.result.items) (byCat[it.category] || (byCat[it.category] = [])).push(it);
    for (const c of Object.keys(byCat)) {
      core.appendChild(el('div', 'pane-sec', c));
      for (const it of byCat[c]) {
        const r2 = el('div', 'tool-row' + (it.available ? '' : ' off'));
        r2.innerHTML = '<span class="tr-name">' + (it.command ? '<code>' + esc(it.command) + '</code> ' : '') + esc(it.title) + '</span>' +
          '<span class="tr-state">' + esc(it.available ? t('tools.available') : t('tools.unavailable') + (it.missing.length ? ' · ' + it.missing.map(reasonText).join(', ') : '')) + '</span>';
        core.appendChild(r2);
      }
    }
  });
  return wrap;
}
