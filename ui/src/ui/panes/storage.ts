// aira · src/ui/panes/storage.ts
// Storage — what is used, and the one place data can be destroyed.
//
// The destructive action is deliberately shaped by how much is at stake:
//
//   more than one profile → it deletes THIS profile and nothing else
//   the last profile      → there is nothing left to protect, so it wipes everything
//
// and either way it asks for the password when one is set. A locked profile's data
// cannot be read without it, so it should not be possible to destroy it without it
// either — that is the whole point of the lock.

import { state } from '../../state.js';
import { el, esc, fmtBytes } from '../../lib/utils.js';
import { t } from '../../app/i18n.js';
import { activeProfile, activeProfileId, deleteProfile, profiles, unlock } from '../../app/profiles.js';
import { doExport, doImport, resetAll } from '../../app/settings.js';
import { openModal, toast } from '../overlays.js';
import { head, note, row, btn } from './common.js';

/** Ask for the profile password. Resolves null if cancelled. */
function askPassword(title: string, body: string): Promise<string | null> {
  return new Promise(resolve => {
    const m = openModal(
      '<h3>' + esc(title) + '</h3><p class="dim">' + esc(body) + '</p>' +
      '<input type="password" id="delPw" autocomplete="current-password" placeholder="' + esc(t('storage.password')) + '" style="width:100%">' +
      '<div class="mrow" style="margin-top:10px">' +
      '<button type="button" class="btn primary" id="delOk">' + esc(t('storage.confirm')) + '</button>' +
      '<button type="button" class="btn ghost" id="delCancel">' + esc(t('storage.cancel')) + '</button></div>'
    );
    const inp = m.box.querySelector('#delPw') as HTMLInputElement;
    inp.focus();
    const done = (v: string | null) => { m.close(); resolve(v); };
    (m.box.querySelector('#delOk') as HTMLElement).onclick = () => done(inp.value);
    (m.box.querySelector('#delCancel') as HTMLElement).onclick = () => done(null);
    inp.addEventListener('keydown', e => { if ((e as KeyboardEvent).key === 'Enter') done(inp.value); });
  });
}

async function gate(profile: any): Promise<boolean> {
  const locked = !!(profile && profile.auth && profile.auth.mode !== 'none');
  if (!locked) return true;                       // nothing to prove
  const pw = await askPassword(t('storage.passwordTitle'), t('storage.passwordBody'));
  if (pw == null) return false;
  if (!pw) return false;
  const r: any = await unlock(profile, pw, '');
  if (!r || !r.ok) { toast(t('storage.wrongPassword'), 'err'); return false; }
  return true;
}

export function storagePane(): HTMLElement {
  const wrap = el('div', 'pane', null);
  wrap.appendChild(head('storage', false));

  const me = activeProfile();
  const all = profiles();
  const lastOne = all.length <= 1;

  /* ---------------- what is used ---------------- */
  wrap.appendChild(el('div', 'pane-sec', t('storage.used')));
  const usage = el('div', 'pane-note', t('storage.measuring'));
  wrap.appendChild(usage);
  (async () => {
    try {
      const est = await (navigator as any).storage?.estimate?.();
      if (!est) { usage.textContent = t('storage.noEstimate'); return; }
      const used = est.usage || 0, quota = est.quota || 0;
      const pct = quota ? Math.min(100, Math.round((used / quota) * 100)) : 0;
      usage.innerHTML = '<div class="use-bar"><span style="width:' + pct + '%"></span></div>' +
        '<div class="dim">' + esc(fmtBytes(used)) + ' ' + esc(t('storage.of')) + ' ' + esc(fmtBytes(quota)) +
        ' · ' + pct + '%</div>';
    } catch (e) { usage.textContent = t('storage.noEstimate'); }
  })();

  /* ---------------- what is here ---------------- */
  wrap.appendChild(el('div', 'pane-sec', t('storage.profiles')));
  for (const p of all) {
    const r = el('div', 'tool-row', null);
    r.innerHTML = '<span class="tr-name">' + esc(p.name) +
      (p.id === activeProfileId() ? ' <span class="tag">' + esc(t('storage.current')) + '</span>' : '') +
      '</span><span class="tr-state">' + esc((p.auth && p.auth.mode !== 'none') ? t('storage.locked') : t('storage.open')) + '</span>';
    wrap.appendChild(r);
  }

  /* ---------------- export / import ---------------- */
  wrap.appendChild(el('div', 'pane-sec', t('storage.move')));
  const exp = btn(t('data.export'), 'btn');
  exp.onclick = () => doExport();
  const im = btn(t('data.import'), 'btn');
  im.onclick = () => doImport();
  const bar = el('div', 'mrow', null);
  bar.append(exp, im);
  wrap.appendChild(bar);

  /* ---------------- the destructive action ---------------- */
  wrap.appendChild(el('div', 'pane-sec', lastOne ? t('storage.dangerAll') : t('storage.dangerOne')));
  const del = btn(lastOne ? t('storage.deleteAll') : t('storage.deleteOne'), 'btn danger');
  del.onclick = async () => {
    const label = lastOne
      ? t('storage.deleteAll') + ' — ' + t('storage.wipeBody')
      : t('storage.deleteOne') + ' “' + (me ? me.name : '') + '”?';
    if (!(await confirmM(lastOne ? t('storage.wipeTitle') : t('storage.deleteTitle'), label, lastOne ? t('storage.wipeConfirm') : t('storage.confirm')))) return;

    // the password is required BEFORE anything is removed, so a cancelled or wrong
    // password leaves the data exactly as it was
    if (!(await gate(me))) return;

    try {
      if (lastOne) { await resetAll(); toast(t('storage.wiped'), 'ok'); location.reload(); }
      else { await deleteProfile(me.id); toast(t('storage.deleted'), 'ok'); location.reload(); }
    } catch (e: any) { toast(String((e && e.message) || e), 'err'); }
  };
  wrap.appendChild(del);
  wrap.appendChild(note(esc(lastOne ? t('storage.wipeNote') : t('storage.deleteNote'))));

  return wrap;
}

/* local confirm, so this pane does not depend on the settings module's helper */
function confirmM(title: string, body: string, okLabel: string): Promise<boolean> {
  return new Promise(resolve => {
    const m = openModal(
      '<h3>' + esc(title) + '</h3><p class="dim">' + esc(body) + '</p>' +
      '<div class="mrow" style="margin-top:10px">' +
      '<button type="button" class="btn danger" id="cOk">' + esc(okLabel) + '</button>' +
      '<button type="button" class="btn ghost" id="cNo">' + esc(t('storage.cancel')) + '</button></div>'
    );
    (m.box.querySelector('#cOk') as HTMLElement).onclick = () => { m.close(); resolve(true); };
    (m.box.querySelector('#cNo') as HTMLElement).onclick = () => { m.close(); resolve(false); };
  });
}
