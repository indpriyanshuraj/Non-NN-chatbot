// aira · src/ui/account.ts
// The sidebar account bar (profile chip + workspace / project switchers), the
// lock screen, and the idle auto-lock.
//
// Editing lives in the Settings page — these menus are quick switches with a
// "manage" entry that deep-links into the right section.

import { $, ICON, el, esc } from '../lib/utils.js';
import { confirmM, menuPopup, promptM, toast } from './overlays.js';
import { openSettings } from './settings.js';
import { startTour } from './tour.js';
import { activeProfile, createProfile, deleteProfile, lock, needsUnlock, profileInfo, switchProfile, sessionRemaining, touch } from '../app/profiles.js';
import { biometricAvailable, defaultAuth } from '../app/auth.js';
import {
  activeProject, activeWorkspace, createProject, createWorkspace, deleteWorkspace,
  projectsOf, switchProject, switchWorkspace, workspaceGroups, workspaceList,
} from '../app/workspaces.js';

const reload = () => { try { location.reload(); } catch (e) { } };
/* A new profile gets the setup picker and the tour — both skippable. */
export function markNewProfile() { try { sessionStorage.setItem('aira:setup', '1'); sessionStorage.setItem('aira:tour', '1'); } catch (e) { } }

export function avatarHTML(p: any, cls = 'av') {
  if (p && p.photo) return '<span class="' + cls + '"><img src="' + esc(p.photo) + '" alt=""></span>';
  const initial = String((p && p.name) || '?').trim().charAt(0).toUpperCase() || '?';
  return '<span class="' + cls + ' av-letter">' + esc(initial) + '</span>';
}

/* ---------- the sidebar account bar ---------- */
export function renderAccountBar() {
  const p = activeProfile() || { name: 'Profile' };
  const chip = $('#profBtn');
  if (chip) {
    chip.innerHTML = avatarHTML(p) + '<span class="prof-meta"><span class="prof-name">' + esc(p.name) + '</span>' +
      '<span class="prof-sub">' + (p.auth && p.auth.mode !== 'none' ? (p.auth.mode === 'password' ? 'password-locked' : 'biometric lock') : 'local profile') + '</span></span>' +
      '<span class="prof-caret">▾</span>';
  }
  const ws = activeWorkspace();
  const wsBtn = $('#wsBtn');
  if (wsBtn) wsBtn.innerHTML = '<span class="sc-ic">◧</span><span class="sc-name">' + esc(ws ? ws.name : 'Workspace') + '</span><span class="sc-caret">▾</span>';
  const pj = activeProject();
  const pjBtn = $('#projBtn');
  if (pjBtn) {
    pjBtn.innerHTML = '<span class="sc-ic">◇</span><span class="sc-name">' + esc(pj ? pj.name : 'All projects') + '</span><span class="sc-caret">▾</span>';
    pjBtn.classList.toggle('on', !!pj);
  }
}

/* ---------- profile menu ---------- */
export function openProfileMenu() {
  const b = $('#profBtn');
  const r = b ? b.getBoundingClientRect() : { left: 12, bottom: 60 };
  const items: any[] = [];
  for (const p of profileInfo()) {
    items.push({
      label: (p.active ? '● ' : '○ ') + p.name + (p.auth.mode !== 'none' ? ' 🔒' : ''),
      fn: () => { if (!p.active) switchProfile(p.id).then(() => reload()); },
    });
  }
  items.push({ sep: true });
  items.push({ label: 'New profile…', icon: ICON.plus, fn: async () => { const n = await promptM('New profile', '', 'e.g. Work, Personal…'); if (!n) return; const p = await createProfile(n); await switchProfile(p.id); markNewProfile(); reload(); } });
  items.push({ label: 'How to use', icon: ICON.info, fn: () => startTour() });
  items.push({ label: 'Manage profiles…', icon: ICON.gear, fn: () => openSettings('profile') });
  items.push({ label: 'Memory…', icon: ICON.file, fn: () => openSettings('memory') });
  items.push({ sep: true });
  items.push({ label: 'Lock now', icon: ICON.info, fn: () => { lock(); reload(); } });
  items.push({ label: 'Delete this profile', icon: ICON.trash, danger: true, fn: async () => {
    const p = activeProfile();
    if (!p) return;
    if (!(await confirmM('Delete profile "' + p.name + '"?', 'Its workspaces, projects, chats, files and settings are removed from this browser.', 'Delete profile'))) return;
    if (!(await deleteProfile(p.id))) { toast('You need at least one profile', 'err'); return; }
    reload();
  } });
  menuPopup(r.left, r.bottom + 6, items);
}

/* ---------- workspace / project menus ---------- */
export function openWorkspaceMenu() {
  const b = $('#wsBtn');
  const r = b ? b.getBoundingClientRect() : { left: 12, bottom: 90 };
  const items: any[] = [];
  for (const w of workspaceList()) {
    const g = workspaceGroups().find(x => x.id === w.groupId);
    items.push({ label: (w.id === activeWorkspace().id ? '● ' : '○ ') + w.name + (g ? '  · ' + g.name : ''), fn: () => { switchWorkspace(w.id); renderAccountBar(); } });
  }
  items.push({ sep: true });
  items.push({ label: 'New workspace…', icon: ICON.plus, fn: async () => { const n = await promptM('New workspace', '', 'e.g. Research'); if (n) { createWorkspace(n); renderAccountBar(); } } });
  items.push({ label: 'Manage workspaces…', icon: ICON.gear, fn: () => openSettings('workspaces') });
  items.push({ sep: true });
  items.push({ label: 'Delete this workspace', icon: ICON.trash, danger: true, fn: async () => {
    const w = activeWorkspace();
    if (!(await confirmM('Delete "' + w.name + '"?', 'Its chats, projects and knowledge go with it. Other workspaces are untouched.', 'Delete'))) return;
    if (!deleteWorkspace(w.id)) { toast('You need at least one workspace', 'err'); return; }
    renderAccountBar(); toast('Workspace deleted', 'ok');
  } });
  menuPopup(r.left, r.bottom + 6, items);
}

export function openProjectMenu() {
  const b = $('#projBtn');
  const r = b ? b.getBoundingClientRect() : { left: 12, bottom: 120 };
  const items: any[] = [{ label: (activeProject() ? '○ ' : '● ') + 'All projects', fn: () => { switchProject(null); renderAccountBar(); } }];
  for (const p of projectsOf()) {
    items.push({ label: (p.id === activeProject()?.id ? '● ' : '○ ') + p.name, fn: () => { switchProject(p.id); renderAccountBar(); } });
  }
  items.push({ sep: true });
  items.push({ label: 'New project…', icon: ICON.plus, fn: async () => { const n = await promptM('New project', '', 'e.g. Q4 report'); if (n) { createProject(n); renderAccountBar(); } } });
  items.push({ label: 'Manage projects…', icon: ICON.gear, fn: () => openSettings('projects') });
  menuPopup(r.left, r.bottom + 6, items);
}

/* ---------- lock screen ---------- */
export function mountLockScreen(onUnlocked: (profile: any, doc: any) => void) {
  const p = activeProfile();
  if (!p) return;
  const auth = Object.assign(defaultAuth(), p.auth || {});
  const hasBio = !!(auth.credentialId && biometricAvailable());

  const back = el('div', 'lock-back');
  back.innerHTML =
    '<div class="lock-card" role="dialog" aria-modal="true" aria-label="Unlock profile">' +
    avatarHTML(p, 'av big') +
    '<h3>' + esc(p.name) + '</h3>' +
    '<p class="dim">This profile is encrypted. Enter its password to unlock.</p>' +
    '<input type="password" class="lock-pw" placeholder="Password" autocomplete="current-password" aria-label="Password">' +
    '<input type="text" class="lock-totp" hidden inputmode="numeric" autocomplete="one-time-code" placeholder="One-time code" aria-label="One-time code">' +
    '<input type="text" class="lock-rec" hidden placeholder="Recovery code" aria-label="Recovery code">' +
    '<div class="lock-err" hidden role="alert"></div>' +
    '<div class="mrow" style="justify-content:center">' +
    '<button class="btn primary lock-go">Unlock</button>' +
    (hasBio ? '<button class="btn lock-bio">Skip the code with biometrics</button>' : '') +
    '</div>' +
    '<button class="btn ghost lock-other2" hidden style="width:100%;margin-top:6px">Use a recovery code instead</button>' +
    '<button class="btn ghost lock-other" style="width:100%;margin-top:6px">Switch profile</button>' +
    '<p class="dim" style="font-size:11px;margin-top:10px">The password is the only thing that decrypts this profile. Two-factor, if you have it on, is a second <i>step</i> — it is stored inside the encrypted document, so anyone who knows the password can bypass it.</p>' +
    '</div>';
  document.body.appendChild(back);
  document.body.classList.add('locked');

  const err = back.querySelector('.lock-err') as HTMLElement;
  const showErr = (m: string) => { err.hidden = false; err.textContent = m; };
  const pwEl: any = back.querySelector('.lock-pw');
  const totpEl: any = back.querySelector('.lock-totp');
  const recEl: any = back.querySelector('.lock-rec');
  const other2: any = back.querySelector('.lock-other2');
  if (pwEl) pwEl.focus();

  /* The code fields only appear once the password has actually decrypted the document —
     before that we genuinely do not know whether a second step is needed. */
  const revealSecondStep = () => {
    if (totpEl) { totpEl.hidden = false; }
    if (other2) other2.hidden = false;
    if (totpEl) totpEl.focus();
  };

  let bioOk = false;
  const bioBtn: any = back.querySelector('.lock-bio');
  if (bioBtn) bioBtn.onclick = async () => {
    const m = await import('../app/profiles.js');
    const r = await m.assertBiometricSkip(p);
    if (!r.ok) { showErr(r.error as string); return; }
    bioOk = true;
    bioBtn.textContent = 'Biometrics confirmed — the code will be skipped';
    bioBtn.classList.remove('btn'); bioBtn.classList.add('btn', 'ghost');
    if (totpEl) totpEl.hidden = true;
    toast('Biometrics confirmed. Your password is still required.', 'ok');
  };

  const go = async () => {
    err.hidden = true;
    const pw = pwEl ? pwEl.value : '';
    if (!pw) { showErr('Enter the password.'); return; }
    const m = await import('../app/profiles.js');
    const r: any = await m.unlock(p, pw, totpEl ? totpEl.value : '', recEl && !recEl.hidden ? recEl.value : undefined, { skipTotp: bioOk });
    if (r.ok) { back.remove(); document.body.classList.remove('locked'); onUnlocked(p, r.doc); return; }
    if (r.needsTotp) { revealSecondStep(); }
    showErr(r.error || 'Could not unlock.');
  };

  const goBtn: any = back.querySelector('.lock-go');
  if (goBtn) goBtn.onclick = go;
  [pwEl, totpEl, recEl].forEach(elx => { if (elx) elx.addEventListener('keydown', (e: any) => { if (e.key === 'Enter') go(); }); });

  if (other2) other2.onclick = () => {
    if (recEl) { recEl.hidden = false; recEl.focus(); }
    other2.hidden = true;
  };

  const sw: any = back.querySelector('.lock-other');
  if (sw) sw.onclick = async () => { const m = await import('../app/profiles.js'); m.lock(); try { location.reload(); } catch (e) { } };
}


export function initSessionWatch() {
  let last = Date.now();
  const activity = () => { last = Date.now(); touch(); };
  ['pointerdown', 'keydown', 'wheel', 'touchstart'].forEach(ev => document.addEventListener(ev, activity, { passive: true }));
  setInterval(async () => {
    const p = activeProfile();
    if (!p || !p.auth || p.auth.mode === 'none') return;
    const m = await import('../app/profiles.js');
    if (m.isLockedNow()) { m.lock(); reload(); return; }
    const mins = p.auth.timeoutMinutes || 5;
    if (Date.now() - last > mins * 60000) { m.lock(); reload(); }
  }, 10000);
}

export { needsUnlock, sessionRemaining };
