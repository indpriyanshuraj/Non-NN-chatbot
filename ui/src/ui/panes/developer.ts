// aira · src/ui/panes/developer.ts
// Developer view: the opt-in log, the plugin storage tiers, and the shape of the
// backend. The log is redacted at the source — it is safe to read aloud, and
// safe to paste. Nothing here records message content or credentials.

import { save, state } from '../../state.js';
import { el, esc, fmtTime } from '../../lib/utils.js';
import { t } from '../../app/i18n.js';
import { api } from '../../api/client.js';
import { APP_VERSION } from '../../api/local.js';
import { addIgnore, clearLog, devLogEnabled, entries, filteredEntries, getLogFilter, hiddenCount, onLog, removeIgnore, setDevLog, setLogFilter } from '../../app/log.js';
import { assetTierReport, clearAssetCache } from '../../plugins/loader.js';
import { workerStats } from '../../workers/index.js';
import { repairStats } from '../../schema/index.js';
import { cacheClear } from '../../net/cache.js';
import { resetLimits } from '../../net/ratelimit.js';
import { toast } from '../overlays.js';
import { head, note, row, btn, checkboxRow } from './common.js';

export function developerPane(): HTMLElement {
  const wrap = el('div', 'pane');
  wrap.appendChild(head('developer', false));

  wrap.appendChild(checkboxRow('Record developer logs', devLogEnabled(), (v) => {
    setDevLog(v); (state.settings as any).devLog = v; save();
    toast(v ? 'Logging on — errors and API calls will be recorded' : 'Logging off', 'ok');
    render();
  }, 'off by default · redacted · kept in memory only'));

  wrap.appendChild(note('Entries contain method names, error codes, timings and counts — never message text, file names, keys or passwords. The log lives in memory and disappears on reload.'));

  /* ---- filter: level, plus user-chosen ignores ---- */
  const flt: any = (state.settings as any).devLogFilter || { level: 'all', ignore: [] };
  setLogFilter(flt);
  const saveFilter = () => { (state.settings as any).devLogFilter = getLogFilter(); save(); };

  wrap.appendChild(el('div', 'pane-sec', 'Filter'));
  const lvRow = el('div', 'dev-levels');
  for (const lv of ['all', 'info', 'warn', 'error'] as const) {
    const b = el('button', 'chip' + (getLogFilter().level === lv ? ' on' : ''), lv === 'all' ? 'All' : lv[0].toUpperCase() + lv.slice(1));
    b.setAttribute('data-hint', lv === 'all' ? 'Show every severity' : 'Show only ' + lv + ' entries');
    b.onclick = () => { setLogFilter({ level: lv }); saveFilter(); render(); };
    lvRow.appendChild(b);
  }
  wrap.appendChild(lvRow);

  const ignInput = document.createElement('input');
  ignInput.type = 'text'; ignInput.placeholder = 'hide entries containing… e.g. send · ok';
  ignInput.className = 'dev-ign-input';
  ignInput.value = (flt.ignore || [])[0] === '' ? '' : '';
  const ignAdd = btn('Hide matching', 'btn ghost');
  ignAdd.setAttribute('data-hint', 'Drop every log line containing this text, without turning logging off');
  ignAdd.onclick = () => { if (addIgnore(ignInput.value)) { saveFilter(); ignInput.value = ''; render(); } };
  wrap.appendChild(row(ignInput, ignAdd));

  const ignList = el('div', 'dev-ign-list');
  const ignores = getLogFilter().ignore;
  if (!ignores.length) ignList.appendChild(note('Nothing is being hidden.'));
  for (const pat of ignores) {
    const c = el('span', 'dev-ign');
    c.innerHTML = '<span>' + esc(pat) + '</span>';
    const x = el('button', 'dev-ign-x', '✕');
    x.setAttribute('data-hint', 'Stop hiding entries that match this');
    x.onclick = () => { removeIgnore(pat); saveFilter(); render(); };
    c.appendChild(x);
    ignList.appendChild(c);
  }
  wrap.appendChild(ignList);

  const list = el('div', 'dev-log');
  wrap.appendChild(list);
  const controls = row(
    (() => { const b = btn('Clear log', 'btn ghost'); b.onclick = () => { clearLog(); render(); }; return b; })(),
    (() => { const b = btn('Copy log', 'btn ghost'); b.setAttribute('data-hint', 'Copy what is shown, filters applied'); b.onclick = () => { try { navigator.clipboard.writeText(filteredEntries().map(e => new Date(e.t).toISOString() + ' [' + e.level + '] ' + e.area + ' — ' + e.msg + (e.data ? ' ' + JSON.stringify(e.data) : '')).join('\n')); toast('Copied', 'ok'); } catch (err) { toast('Copy failed', 'err'); } }; return b; })(),
  );
  wrap.appendChild(controls);

  function render() {
    list.innerHTML = '';
    if (!devLogEnabled()) { list.appendChild(note('Logging is off.')); return; }
    const es = filteredEntries();
    const hid = hiddenCount();
    if (hid) list.appendChild(note(hid + ' entr' + (hid === 1 ? 'y is' : 'ies are') + ' hidden by the filter above.'));
    if (!es.length) { list.appendChild(note('No entries match.')); return; }
    for (const e of es.slice().reverse().slice(0, 150)) {
      const r = el('div', 'dev-row ' + e.level);
      r.innerHTML = '<span class="dev-t">' + esc(fmtTime(e.t)) + '</span>' +
        '<span class="dev-a">' + esc(e.area) + '</span>' +
        '<span class="dev-m">' + esc(e.msg) + (e.data ? ' <code>' + esc(JSON.stringify(e.data)) + '</code>' : '') + '</span>';
      const hide = el('button', 'dev-hide', 'hide');
      hide.setAttribute('data-hint', 'Hide every entry like this one');
      hide.onclick = () => { if (addIgnore(e.msg)) { saveFilter(); render(); } };
      r.appendChild(hide);
      list.appendChild(r);
    }
  }
  onLog(() => { if (document.body.contains(list)) render(); });
  render();

  /* ---------- validation ---------- */
  wrap.appendChild(el('div', 'pane-sec', 'Validation'));
  const vstat: any = repairStats();
  const vl = el('div', 'tool-list');
  for (const [k, val] of [['mode', vstat.mode], ['reads enforced', vstat.runs], ['fields repaired', vstat.repaired], ['records quarantined', vstat.quarantined]] as any[]) {
    const r = el('div', 'tool-row');
    r.innerHTML = '<span class="tr-name">' + esc(k) + '</span><span class="tr-state">' + esc(String(val)) + '</span>';
    vl.appendChild(r);
  }
  wrap.appendChild(vl);
  if (vstat.lastSummary && vstat.lastSummary.length) {
    wrap.appendChild(note('Last read: ' + esc(vstat.lastSummary.join(' · '))));
  } else {
    wrap.appendChild(note('Nothing has needed repair. Enforcement only touches a read that is actually broken.'));
  }

  /* ---------- the worker pool ---------- */
  wrap.appendChild(el('div', 'pane-sec', 'Worker pool'));
  const wl = el('div', 'tool-list');
  wrap.appendChild(wl);
  const wstats: any = workerStats();
  if (!wstats) {
    wl.appendChild(note('No worker has been started yet — the pool is created on first use.'));
  } else {
    for (const [k, v] of Object.entries(wstats) as any[]) {
      const r = el('div', 'tool-row');
      r.innerHTML = '<span class="tr-name">' + esc(k) + '</span><span class="tr-state">' + esc(String(v)) + '</span>';
      wl.appendChild(r);
    }
    wl.appendChild(note('A worker that overruns is terminated and replaced, never reused. A degraded task falls back to running inline.'));
  }

  /* ---------- storage tiers ---------- */
  wrap.appendChild(el('div', 'pane-sec', 'Plugin storage tiers'));
  const tiers = assetTierReport();
  const tierList = el('div', 'tool-list');
  for (const [name, v] of [['memory (session)', tiers.memory], ['CacheStorage (service worker)', tiers.caches], ['IndexedDB', tiers.idb]] as any[]) {
    const r = el('div', 'tool-row');
    r.innerHTML = '<span class="tr-name">' + esc(name) + '</span><span class="tr-state">' + (typeof v === 'boolean' ? (v ? 'available' : 'unavailable') : esc(String(v)) + ' entries') + '</span>';
    tierList.appendChild(r);
  }
  wrap.appendChild(tierList);
  wrap.appendChild(row(
    (() => { const b = btn('Clear plugin assets', 'btn ghost'); b.onclick = async () => { await clearAssetCache(); toast('Plugin assets cleared', 'ok'); }; return b; })(),
    (() => { const b = btn('Clear response cache', 'btn ghost'); b.onclick = async () => { await cacheClear(); toast('Response cache cleared', 'ok'); }; return b; })(),
    (() => { const b = btn('Reset rate limits', 'btn ghost'); b.onclick = () => { resetLimits(); toast('Rate limits reset', 'ok'); }; return b; })(),
  ));

  /* ---------- backend shape ---------- */
  wrap.appendChild(el('div', 'pane-sec', 'Backend'));
  const info = el('div', 'tool-list');
  info.appendChild(note('Loading…'));
  wrap.appendChild(info);
  api<any>('app.info').then(r => {
    info.innerHTML = '';
    const rows: [string, any][] = [['version', APP_VERSION], ['mode', r.ok ? r.result.backend : 'unreachable'], ['storage', r.ok ? r.result.storage : '—'], ['tools', r.ok ? r.result.tools : '—']];
    for (const [k, v] of rows) {
      const rr = el('div', 'tool-row');
      rr.innerHTML = '<span class="tr-name">' + esc(k) + '</span><span class="tr-state">' + esc(String(v)) + '</span>';
      info.appendChild(rr);
    }
  });
  return wrap;
}
