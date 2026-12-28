// aira · src/ui/settings.ts
// Settings is a PAGE, not a modal: it takes over the whole viewport with its own
// header and its own left-hand menu, so nothing behind it competes for attention.
//
// Each section is a pane renderer. Anything that used to be a one-off modal
// (profile editor, memory manager, library toggles) now lives here as a section,
// and the old entry points deep-link into the right one.

import { APP_NAME } from '../config.js';
import { activeChat, save, state } from '../state.js';
import { $, ICON, el, esc, fmtAgo, fmtBytes } from '../lib/utils.js';
import { t } from '../app/i18n.js';
import { LOCALES, currentLocale, setLocale } from '../app/i18n.js';
import { THEMES, currentThemeMode, resolvedTheme, setTheme } from '../app/theme.js';
import { pluginInfo, setEnabled } from '../plugins/registry.js';
import { CATEGORIES, CATALOG } from '../plugins/tools/catalog.js';
import { install, isInstalled, marketplaceList, setFunction, uninstall } from '../plugins/tools/manager.js';
import { providerStates, resetLimits } from '../net/ratelimit.js';
import { cacheClear } from '../net/cache.js';
import { netEnabled } from '../net/fetch.js';
import { ensureConsent } from './consent.js';
import { runWebTool } from '../tools/web.js';
import { api, backend, resolveBackend } from '../api/client.js';
import { APP_VERSION } from '../api/local.js';
import {
  activeProfile, activeProfileId, createProfile, deleteProfile, profileInfo, profiles,
  setPassword, clearPassword, switchProfile, updateProfile,
} from '../app/profiles.js';
import { AUTH_LIMITS, biometricAvailable, defaultAuth, enrollBiometric, normalizeTotp } from '../app/auth.js';
import { canEnrollBiometric, recoveryCount } from '../app/profiles.js';
import {
  activeProject, activeWorkspace, createProject, createWorkspace, createWorkspaceGroup, deleteProject,
  deleteWorkspace, deleteWorkspaceGroup, projectsOf, renameProject, renameWorkspace, setGroupShareMemory,
  setProjectInstructions, setWorkspaceGroup, setWorkspaceInstructions, workspaceGroups, workspaceList,
} from '../app/workspaces.js';
import { addMemory, clearMemoryScope, listMemory, memoryCounts, removeMemory, updateMemory } from '../app/memory.js';
import { doExport, doImport, resetAll } from '../app/settings.js';
import { confirmM, openModal, promptM, toast, trapFocus } from './overlays.js';
import { markNewProfile } from './account.js';
import { appearancePane } from './panes/appearance.js';
import { accessibilityPane } from './panes/accessibility.js';
import { languagePane } from './panes/language.js';
import { componentsPane } from './panes/components.js';
import { accountPane } from './panes/account.js';
import { statusPane } from './panes/status.js';
import { storagePane } from './panes/storage.js';
import { marketplacePane } from './panes/marketplace.js';
import { developerPane } from './panes/developer.js';
import { permissionsPane } from './panes/permissions.js';
import { head, field, textInput, textArea, row, btn, note, avatarHTML, checkboxRow } from './panes/common.js';
import { renderChatList, renderMessages } from './render.js';

/* Settings is grouped by CATEGORY, each group holding its subsections. The nav shows
   the group label with its entries beneath it, so the menu reads as a map rather than
   a flat list of twelve things. */
const SETTINGS_GROUPS = [
  { id: 'general', sections: ['appearance', 'accessibility', 'language'] },
  { id: 'data', sections: ['memory', 'instructions', 'storage', 'backend'] },
  { id: 'advanced', sections: ['developer', 'status', 'about'] },
] as const;

const SECTIONS = SETTINGS_GROUPS.flatMap(g => g.sections) as readonly string[];
type SectionId = typeof SECTIONS[number];

/* Developer tools are HIDDEN until App status turns them on. An always-listed "Developer"
   section is a plain log, not a shop, and it reads as unfinished to everyone who is not one. */
const developerOn = () => !!(state.settings as any).developerEnabled;
const visibleGroups = () => SETTINGS_GROUPS
  .map(g => ({ id: g.id, sections: (g.sections as readonly string[]).filter(s => s !== 'developer' || developerOn()) }))
  .filter(g => g.sections.length);

/* One-line hints so hovering the menu explains each section (see ui/hints.ts). */
const SECTION_HINTS: Record<string, string> = {
  profile: 'Your identity — name, photo and bio',
  account: 'Password, two-factor and biometrics — asks for your password again',
  workspaces: 'Separate knowledge, memory and instructions per area',
  projects: 'Projects inside the current workspace',
  memory: 'What I remember, and where it lives',
  instructions: 'Standing guidance for this workspace or project',
  appearance: 'The palette, and how the app looks and moves',
  accessibility: 'Motion, contrast and link treatment — works with nothing installed',
  language: 'English is built in; other languages are packs you can add',
  permissions: 'Notifications, storage, microphone and clipboard — what is asked, and when',
  components: 'Optional pieces that change how the app renders — highlighting, accessibility',
  plugins: 'Packs of tools; allow or deny each function',
  storage: 'Export, import, upload limits and drafts',
  backend: 'Point the app at a real server, or keep it local',
  status: 'Updates, installation and what the app tells you about itself',
  developer: 'Logging, plugin storage tiers, backend shape',
  about: 'Version, engine and privacy notes',
};

let page: HTMLElement | null = null;
let current: SectionId = 'profile';
let lastFocus: any = null;
let untrap: null | (() => void) = null;
/* On a narrow screen Settings is a LIST, then a pushed section with Back in the top bar.
   `pushed` is that second state; on a wide screen the nav is permanent and it is never set. */
let pushed = false;
const isNarrow = () => { try { return matchMedia('(max-width: 820px)').matches; } catch (e) { return false; } };
/* Back returns to the LIST that opened the page, and only closes Settings when the list is
   already showing (or the screen is wide). It never jumps straight to the chat from a section. */
export function settingsBack() {
  if (!page) return;
  if (page.classList.contains('set-pushed')) { pushed = false; page.classList.remove('set-pushed'); return; }
  closeSettings();
}

export const settingsOpen = () => !!page;

/* Tell the rest of the app something visible changed (account bar, chat list). */
const changed = () => { try { document.dispatchEvent(new CustomEvent('aira:refresh')); } catch (e) { } };

export function closeSettings() {
  if (!page) return;
  if (untrap) { untrap(); untrap = null; }
  page.remove(); page = null;
  document.body.classList.remove('settings-open');
  if (lastFocus && lastFocus.focus) { try { lastFocus.focus(); } catch (e) { } }
}

export function openSettings(section?: SectionId) {
  if (page) { showSection(section || current); return page; }
  /* A section passed by the CALLER is explicit: on a narrow screen it is pushed over the
     list. A section merely RESTORED from the last visit is not — opening Settings on a
     phone lands on the list, with the last section still marked. */
  const explicit = !!section;
  if (!section) { try { const last = sessionStorage.getItem('aira:setSection') as SectionId | null; if (last && (SECTIONS as readonly string[]).includes(last)) section = last; } catch (e) { } }
  lastFocus = document.activeElement;

  page = el('div', 'set-page');
  page.id = 'settingsPage';
  page.setAttribute('role', 'dialog');
  page.setAttribute('aria-modal', 'true');
  page.setAttribute('aria-label', t('settings.title'));

  const head = el('div', 'set-head');
  head.innerHTML =
    '<button class="btn ghost set-back" data-hint="' + esc(t('nav.back')) + '">← ' + esc(t('nav.back')) + '</button>' +
    '<div class="set-titles"><h2>' + esc(t('settings.title')) + '</h2><p>' + esc(t('settings.subtitle')) + '</p></div>' +
    '<span class="set-who"></span>' +
    '<select class="set-jump" aria-label="' + esc(t('settings.title')) + '"></select>';
  const body = el('div', 'set-body');
  const nav = el('nav', 'set-nav');
  nav.setAttribute('aria-label', t('settings.title'));
  const pane = el('div', 'set-pane');
  pane.id = 'setPane';
  body.append(nav, pane);
  page.append(head, body);
  document.body.appendChild(page);
  document.body.classList.add('settings-open');

  buildNav(nav);
  const jump = head.querySelector('.set-jump') as HTMLSelectElement | null;
  if (jump) {
    jump.innerHTML = '';
    for (const group of visibleGroups()) {
      for (const id of group.sections) {
        const opt = document.createElement('option');
        opt.value = id;
        opt.textContent = t('settings.section.' + id);
        jump.appendChild(opt);
      }
    }
    jump.onchange = () => showSection(jump.value as SectionId);
  }
  head.querySelector('.set-back').onclick = settingsBack;

  page.addEventListener('keydown', e => {
    if ((e as any).key === 'Escape') { e.preventDefault(); closeSettings(); }
  });

  untrap = trapFocus(page);
  showSection(section || 'profile', explicit);
  const backBtn = page.querySelector('.set-back') as HTMLElement | null;
  if (backBtn) { try { backBtn.focus(); } catch (e) { } }
  return page;
}

/* Build the nav from the VISIBLE groups, so a hidden section simply is not there. */
function buildNav(nav: HTMLElement) {
  nav.innerHTML = '';
  for (const group of visibleGroups()) {
    nav.appendChild(el('div', 'set-nav-group', esc(t('settings.group.' + group.id))));
    for (const id of group.sections) {
      const b = el('button', 'set-nav-item');
      b.dataset.section = id;
      b.innerHTML = '<span class="sn-dot"></span><span>' + esc(t('settings.section.' + id)) + '</span>';
      if (SECTION_HINTS[id]) b.setAttribute('data-hint', SECTION_HINTS[id]);
      b.onclick = () => showSection(id);
      nav.appendChild(b);
    }
  }
}

/* App status can turn Developer on or off while the page is open. Rebuild the nav so the
   change is real immediately, and fall back to a visible section if Developer was showing. */
export function refreshSettingsNav() {
  if (!page) return;
  const nav = page.querySelector('.set-nav') as HTMLElement | null;
  if (nav) buildNav(nav);
  if (current === 'developer' && !developerOn()) showSection('status');
  else if (nav) nav.querySelectorAll('.set-nav-item').forEach(b => {
    const on = (b as HTMLElement).dataset.section === current;
    b.classList.toggle('on', on);
    b.setAttribute('aria-current', on ? 'page' : 'false');
  });
}

function showSection(id: SectionId, push = true) {
  if (!page) return;
  current = (SECTIONS as readonly string[]).includes(id) ? id : 'appearance';
  /* On a narrow screen, opening a section PUSHES it over the list. */
  pushed = push && isNarrow();
  page.classList.toggle('set-pushed', pushed);
  try { sessionStorage.setItem('aira:setSection', current); } catch (e) { }
  const jumpSel = page.querySelector('.set-jump') as HTMLSelectElement | null;
  if (jumpSel) jumpSel.value = current;
  page.querySelectorAll('.set-nav-item').forEach(b => {
    const on = (b as HTMLElement).dataset.section === current;
    b.classList.toggle('on', on);
    b.setAttribute('aria-current', on ? 'page' : 'false');
  });
  const who = page.querySelector('.set-who');
  if (who) {
    const p = activeProfile();
    who.textContent = (p ? p.name : '') + ' · ' + activeWorkspace().name;
  }
  const pane = page.querySelector('#setPane') as HTMLElement;
  pane.innerHTML = '';
  pane.scrollTop = 0;
  pane.appendChild(PANES[current]());
}

/* One-time display of freshly minted recovery codes. */
function showRecoveryCodes(codes: string[]) {
  const { box, close } = openModal(
    '<h3>Save your recovery codes</h3>' +
    '<p class="dim">These are shown <b>once</b>. Each one unlocks this profile if you lose the password (the password is still needed to decrypt an encrypted profile). Store them somewhere safe and offline.</p>' +
    '<div class="recovery-grid">' + codes.map(c => '<code>' + esc(c) + '</code>').join('') + '</div>'
  );
  const bar = el('div', 'mrow');
  const copy = btn('Copy all', 'btn');
  copy.onclick = () => { try { navigator.clipboard.writeText(codes.join('\n')); toast('Copied', 'ok'); } catch (e) { toast('Copy failed', 'err'); } };
  const done = btn('I have saved them', 'btn primary');
  done.onclick = () => { close(); showSection('profile'); };
  bar.append(copy, done);
  box.appendChild(bar);
}

/* ============================ panes ============================ */
const PANES: Record<SectionId, () => HTMLElement> = {
  /* ---------------- profile ---------------- */
  profile() {
    const wrap = el('div', 'pane');
    wrap.appendChild(head('profile', false));

    // profile switcher
    const list = el('div', 'prof-list');
    for (const p of profileInfo()) {
      const r = el('div', 'prof-row' + (p.active ? ' on' : ''));
      r.innerHTML = avatarHTML(p) +
        '<div class="pr-main"><div class="pr-name">' + esc(p.name) + (p.auth.mode !== 'none' ? ' 🔒' : '') + '</div>' +
        '<div class="pr-sub">' + esc(p.auth.mode === 'none' ? 'no lock' : (p.auth.mode === 'password' ? 'password-locked' : 'biometric lock')) + (p.auth.totp ? ' · 2FA' : '') + '</div></div>';
      if (!p.active) {
        const sw = btn(t('profile.switch'), 'btn ghost');
        sw.onclick = async () => { await switchProfile(p.id); try { location.reload(); } catch (e) { } };
        r.appendChild(sw);
      } else {
        r.appendChild(el('span', 'pr-here', '●'));
      }
      list.appendChild(r);
    }
    wrap.appendChild(list);
    const addRow = row(
      (() => { const b = btn(t('profile.create'), 'btn', ICON.plus); b.onclick = async () => { const n = await promptM(t('profile.create'), '', 'e.g. Work'); if (n) { const np = await createProfile(n); await switchProfile(np.id); markNewProfile(); try { location.reload(); } catch (e) { } } }; return b; })(),
      (() => { const b = btn(t('profile.delete'), 'btn danger', ICON.trash); b.onclick = async () => { const p = activeProfile(); if (!p) return; if (!(await confirmM('Delete profile "' + p.name + '"?', 'Its workspaces, projects, chats, files and settings are removed from this browser.', 'Delete profile'))) return; if (await deleteProfile(p.id)) { try { location.reload(); } catch (e) { } } else toast('You need at least one profile', 'err'); }; return b; })(),
    );
    wrap.appendChild(addRow);

    const p = activeProfile();
    if (!p) return wrap;
    const auth = Object.assign(defaultAuth(), p.auth || {});
    const totp = normalizeTotp(auth.totp);

    wrap.appendChild(el('div', 'pane-sec', 'Details'));
    const photoWrap = el('div', 'prof-edit-head');
    photoWrap.innerHTML = avatarHTML(p, 'av big');
    const file = document.createElement('input');
    file.type = 'file'; file.accept = 'image/*'; file.hidden = true;
    const pick = btn(t('profile.photo'), 'btn');
    pick.onclick = () => file.click();
    let photoDraft: string | null = null;
    file.onchange = () => {
      const f = file.files && file.files[0];
      if (!f) return;
      if (f.size > 300 * 1024) { toast('Photo too large — keep it under 300 KB', 'err'); return; }
      const rd = new FileReader();
      rd.onload = () => {
        photoDraft = String(rd.result);
        const old = photoWrap.querySelector('.av');
        if (old) old.outerHTML = '<span class="av big"><img src="' + photoDraft + '" alt=""></span>';
      };
      rd.readAsDataURL(f);
    };
    photoWrap.append(file, pick);
    wrap.appendChild(photoWrap);

    const nameIn = textInput(p.name);
    const bioIn = textArea(p.bio || '', 3);
    wrap.append(field(t('profile.name'), nameIn), field(t('profile.bio'), bioIn));

    /* The lock, two-factor and biometrics now live in Account, behind a re-auth gate.
       This pane is identity only. */
    wrap.appendChild(el('div', 'pane-sec', t('profile.security')));
    wrap.appendChild(note(esc(t('profile.securityMoved'))));
    const goAcct = btn(t('profile.openAccount'), 'btn');
    goAcct.onclick = () => showSection('account' as any);
    wrap.appendChild(goAcct);

    const bar = row(
      (() => { const b = btn(t('common.save'), 'btn primary'); b.onclick = async () => {
        await updateProfile(p.id, {
          name: nameIn.value.trim() || p.name,
          bio: bioIn.value,
          photo: photoDraft || p.photo || '',
        });
        toast(t('profile.saved'), 'ok');
        changed();
        showSection('profile');
      }; return b; })(),
      (() => { const b = btn(t('common.cancel'), 'btn ghost'); b.onclick = () => showSection('profile'); return b; })(),
    );
    wrap.appendChild(bar);
    return wrap;
  },

  /* ---------------- workspaces ---------------- */
  workspaces() {
    const wrap = el('div', 'pane');
    wrap.appendChild(head('ws'));
    const list = el('div', 'card-list');
    for (const w of workspaceList()) {
      const g = workspaceGroups().find(x => x.id === w.groupId);
      const c = el('div', 'card-row' + (w.id === state.activeWorkspaceId ? ' on' : ''));
      c.innerHTML = '<div class="cr-main"><div class="cr-title">' + esc(w.name) + (g ? ' <span class="tag">' + esc(g.name) + '</span>' : '') + '</div>' +
        '<div class="cr-sub">' + (w.projects || []).length + ' ' + esc(t('settings.section.projects')).toLowerCase() + ' · ' +
        (w.knowledge || []).length + ' ' + esc(t('ws.knowledge')) + ' · ' + (w.memory || []).length + ' ' + esc(t('ws.memory')) + '</div></div>';
      if (w.id === state.activeWorkspaceId) c.appendChild(el('span', 'pr-here', '●'));
      const actions = el('div', 'cr-actions');
      const open = btn('Open', 'btn ghost');
      open.onclick = () => { import('../app/workspaces.js').then(m => { m.switchWorkspace(w.id); closeSettings(); changed(); }); };
      const rn = el('button', 'icon-btn', ICON.pencil); rn.setAttribute('aria-label', t('common.rename'));
      rn.onclick = async () => { const n = await promptM(t('common.rename'), w.name); if (n) { renameWorkspace(w.id, n); showSection('workspaces'); changed(); } };
      actions.append(open, rn);
      if (workspaceList().length > 1) {
        const del = el('button', 'icon-btn', ICON.trash); del.setAttribute('aria-label', t('common.delete'));
        del.onclick = async () => { if (await confirmM('Delete "' + w.name + '"?', 'Its chats, projects and knowledge go with it.', 'Delete')) { deleteWorkspace(w.id); showSection('workspaces'); changed(); } };
        actions.appendChild(del);
      }
      c.appendChild(actions);
      list.appendChild(c);
    }
    wrap.appendChild(list);

    const newRow = row((() => { const b = btn(t('ws.new'), 'btn', ICON.plus); b.onclick = async () => { const n = await promptM(t('ws.new'), '', 'e.g. Research'); if (n) { createWorkspace(n); showSection('workspaces'); changed(); } }; return b; })());
    wrap.appendChild(newRow);

    // groups
    wrap.appendChild(el('div', 'pane-sec', t('ws.group')));
    const w = activeWorkspace();
    const grp = el('div', 'card-list');
    for (const g of workspaceGroups()) {
      const c = el('div', 'card-row');
      const share = document.createElement('input');
      share.type = 'checkbox'; share.checked = !!g.shareMemory;
      const lab = el('label', 'p-tog');
      lab.append(share, el('span', null, esc(t('ws.shareMemory')) + ' <b>' + esc(g.name) + '</b>'));
      share.onchange = () => { setGroupShareMemory(g.id, share.checked); save(); toast(share.checked ? 'Memory shared across "' + g.name + '"' : 'Memory sharing off', 'ok'); };
      c.appendChild(lab);
      const rn = el('button', 'icon-btn', ICON.pencil); rn.setAttribute('aria-label', t('common.rename'));
      rn.onclick = async () => { const n = await promptM(t('common.rename'), g.name); if (n) { renameWorkspaceGroup(g.id, n); showSection('workspaces'); } };
      const del = el('button', 'icon-btn', ICON.trash); del.setAttribute('aria-label', t('common.delete'));
      del.onclick = async () => { if (await confirmM('Delete group "' + g.name + '"?', 'Workspaces keep existing, they just leave the group.', 'Delete')) { deleteWorkspaceGroup(g.id); showSection('workspaces'); changed(); } };
      const act = el('div', 'cr-actions'); act.append(rn, del); c.appendChild(act);
      grp.appendChild(c);
    }
    if (!workspaceGroups().length) grp.appendChild(note('No groups yet — groups are visual, and can optionally share memory across their workspaces.'));
    wrap.appendChild(grp);

    if (w) {
      const assign = document.createElement('select');
      assign.innerHTML = '<option value="">' + esc(t('ws.noGroup')) + '</option>' +
        workspaceGroups().map(g => '<option value="' + g.id + '"' + (w.groupId === g.id ? ' selected' : '') + '>' + esc(g.name) + '</option>').join('');
      assign.onchange = () => { setWorkspaceGroup(w.id, assign.value || null); save(); showSection('workspaces'); changed(); };
      wrap.appendChild(field(t('ws.group') + ' — ' + w.name, assign));
    }
    const ng = btn(t('ws.new').replace('…', '') + ' group…', 'btn', ICON.plus);
    ng.onclick = async () => { const n = await promptM('New workspace group', '', 'e.g. Client work'); if (n) { createWorkspaceGroup(n, false); showSection('workspaces'); } };
    wrap.appendChild(row(ng));
    return wrap;
  },

  /* ---------------- projects ---------------- */
  projects() {
    const wrap = el('div', 'pane');
    wrap.appendChild(head('proj', false));
    const w = activeWorkspace();
    wrap.appendChild(note('Projects live inside <b>' + esc(w.name) + '</b>. A project gets its own files, memory and instructions.'));
    const list = el('div', 'card-list');
    for (const pr of projectsOf()) {
      const c = el('div', 'card-row' + (pr.id === state.activeProjectId ? ' on' : ''));
      c.innerHTML = '<div class="cr-main"><div class="cr-title">' + esc(pr.name) + '</div>' +
        '<div class="cr-sub">' + (pr.knowledge || []).length + ' ' + esc(t('ws.knowledge')) + ' · ' + (pr.memory || []).length + ' ' + esc(t('ws.memory')) + '</div></div>';
      if (pr.id === state.activeProjectId) c.appendChild(el('span', 'pr-here', '●'));
      const act = el('div', 'cr-actions');
      const open = btn('Open', 'btn ghost');
      open.onclick = () => { import('../app/workspaces.js').then(m => { m.switchProject(pr.id); closeSettings(); changed(); }); };
      const rn = el('button', 'icon-btn', ICON.pencil); rn.setAttribute('aria-label', t('common.rename'));
      rn.onclick = async () => { const n = await promptM(t('common.rename'), pr.name); if (n) { renameProject(pr.id, n); showSection('projects'); changed(); } };
      const del = el('button', 'icon-btn', ICON.trash); del.setAttribute('aria-label', t('common.delete'));
      del.onclick = async () => { if (await confirmM('Delete "' + pr.name + '"?', 'Its chats and knowledge are removed.', 'Delete')) { deleteProject(pr.id); showSection('projects'); changed(); } };
      act.append(open, rn, del);
      c.appendChild(act);
      list.appendChild(c);
    }
    if (!projectsOf().length) list.appendChild(note(t('proj.none')));
    wrap.appendChild(list);
    const nb = btn(t('proj.new'), 'btn', ICON.plus);
    nb.onclick = async () => { const n = await promptM(t('proj.new'), '', 'e.g. Q4 report'); if (n) { createProject(n); showSection('projects'); changed(); } };
    wrap.appendChild(row(nb));
    return wrap;
  },

  /* ---------------- memory ---------------- */
  memory() {
    const wrap = el('div', 'pane');
    wrap.appendChild(head('memory'));

    const scopeSel = document.createElement('select');
    scopeSel.innerHTML = '<option value="profile">' + esc(t('memory.scope.profile')) + '</option>' +
      '<option value="workspace">' + esc(t('memory.scope.workspace')) + '</option>' +
      '<option value="project">' + esc(t('memory.scope.project')) + '</option>';
    const inp = textInput('', 'text', t('memory.placeholder'));
    const addBtn = btn(t('memory.add'), 'btn primary');
    const list = el('div', 'mem-list');

    const render = () => {
      list.innerHTML = '';
      const items = listMemory();
      if (!items.length) { list.appendChild(note(t('memory.empty'))); return; }
      for (const m of items) {
        const r = el('div', 'mem-row');
        r.innerHTML = '<div class="mem-main"><div class="mem-text">' + esc(m.text) + '</div>' +
          '<div class="mem-meta">' + esc(m.scopeLabel) + (m.ts ? ' · ' + fmtAgo(m.ts) : '') + (m.readonly ? ' · read-only' : '') + '</div></div>';
        if (!m.readonly) {
          const edit = el('button', 'icon-btn', ICON.pencil); edit.setAttribute('aria-label', 'Edit');
          edit.onclick = async () => { const v = await promptM('Edit memory', m.text); if (v) { updateMemory(m.scope, m.id, v); save(); render(); } };
          const del = el('button', 'icon-btn', ICON.trash); del.setAttribute('aria-label', t('common.delete'));
          del.onclick = () => { removeMemory(m.scope, m.id); save(); render(); };
          r.append(edit, del);
        }
        list.appendChild(r);
      }
    };
    addBtn.onclick = () => { if (addMemory(scopeSel.value as any, inp.value)) { inp.value = ''; save(); render(); toast('Remembered', 'ok'); } };
    const addRow = el('div', 'mem-add');
    addRow.append(scopeSel, inp, addBtn);
    wrap.appendChild(addRow);
    wrap.appendChild(list);
    render();

    const counts = memoryCounts();
    wrap.appendChild(note('Counts — shared <b>' + counts.profile + '</b> · workspace <b>' + counts.workspace + '</b> · project <b>' + counts.project + '</b> · this chat <b>' + counts.chat + '</b>'));

    const exp = btn(t('memory.export'), 'btn', ICON.dl);
    exp.onclick = () => {
      const blob = new Blob([JSON.stringify({ exportedAt: new Date().toISOString(), memory: listMemory() }, null, 2)], { type: 'application/json' });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob); a.download = 'aira-memory.json';
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    };
    const clr = btn(t('memory.clear'), 'btn danger', ICON.trash);
    clr.onclick = async () => { if (await confirmM('Clear memory?', 'Removes entries for the selected scope.', 'Clear')) { clearMemoryScope(scopeSel.value as any); save(); render(); } };
    wrap.appendChild(row(exp, clr));
    return wrap;
  },

  /* ---------------- instructions ---------------- */
  instructions() {
    const wrap = el('div', 'pane');
    wrap.appendChild(head('instr'));
    const w = activeWorkspace();
    const wsArea = textArea(w.instructions || '', 6);
    const wsSave = btn(t('common.save'), 'btn primary');
    wsSave.onclick = () => { setWorkspaceInstructions(w.id, wsArea.value); toast(t('instr.saved'), 'ok'); changed(); };
    wrap.append(el('div', 'pane-sec', t('instr.workspace') + ' — ' + w.name), wsArea, row(wsSave));

    const p = activeProject();
    if (p) {
      const pArea = textArea(p.instructions || '', 6);
      const pSave = btn(t('common.save'), 'btn primary');
      pSave.onclick = () => { setProjectInstructions(p.id, pArea.value); toast(t('instr.saved'), 'ok'); changed(); };
      wrap.append(el('div', 'pane-sec', t('instr.project') + ' — ' + p.name), pArea, row(pSave));
    } else {
      wrap.appendChild(note('Open a project to give it its own instructions.'));
    }
    return wrap;
  },

  appearance: () => appearancePane(),
  accessibility: () => accessibilityPane(),
  language: () => languagePane(),
  permissions: () => permissionsPane(),
  account: () => accountPane(),
  components: () => componentsPane(),
  plugins: () => marketplacePane(),
  status: () => statusPane(),

  developer: () => developerPane(),

  storage: () => storagePane(),

  /* ---------------- backend ---------------- */
  backend() {
    const wrap = el('div', 'pane');
    wrap.appendChild(head('backend'));
    const base = textInput(state.settings.apiBase || '', 'text', 'https://my-server.example/api/v1');
    base.onchange = () => {
      state.settings.apiBase = base.value.trim();
      save();
      const b = resolveBackend();
      toast(b.mode === 'remote' ? 'Using remote backend: ' + b.base : 'Using the built-in local backend', 'ok');
      showSection('backend'); changed();
    };
    wrap.appendChild(field(t('backend.base'), base));
    const server = textInput(state.settings.serverBase || '', 'text', 'http://127.0.0.1:8080');
    server.onchange = () => {
      state.settings.serverBase = server.value.trim().replace(/\/+$/, '');
      save();
      toast(state.settings.serverBase ? 'Answers come from the Non-NN server: ' + state.settings.serverBase : 'Using the built-in local engine', 'ok');
    };
    const srvWrap = el('div', 'field');
    srvWrap.innerHTML = '<label class="fl">Non-NN server URL (answers)</label>';
    srvWrap.appendChild(server);
    wrap.appendChild(srvWrap);
    wrap.appendChild(note('Leave blank to answer with the built-in local engine. With a server URL set, each message is sent to <code>/answer</code> on the Non-NN Assistant daemon.'));
    const mcpUrl = (state.settings.serverBase || 'http://127.0.0.1:8080').replace(/\/+$/, '') + '/mcp';
    const mcpNote = el('div', 'pane-sec', 'MCP endpoint');
    const mcpRow = el('div', 'tool-row');
    mcpRow.innerHTML = '<span class="tr-name">' + esc(mcpUrl) + '</span><span class="tr-state">JSON-RPC 2.0</span>';
    wrap.append(mcpNote, mcpRow);
    wrap.appendChild(note('Any MCP client can POST <code>initialize</code>, <code>tools/list</code> and <code>tools/call</code> to that URL. Tools: maths, text_tool, search, news, joke, weather, time.'));
    wrap.appendChild(note(t('backend.mode') + ': <b>' + esc(backend.mode) + '</b>' + (backend.base ? ' → ' + esc(backend.base) : '')));
    wrap.appendChild(el('div', 'pane-sec', 'Contract'));
    const host = el('div', 'tool-list');
    wrap.appendChild(host);
    api<any>('app.info').then(r => {
      host.innerHTML = '';
      if (!r.ok) { host.appendChild(note('Backend did not answer.')); return; }
      const info = r.result;
      for (const [k, v] of Object.entries(info)) {
        const rr = el('div', 'tool-row');
        rr.innerHTML = '<span class="tr-name">' + esc(k) + '</span><span class="tr-state">' + esc(String(v)) + '</span>';
        host.appendChild(rr);
      }
    });
    return wrap;
  },

  /* ---------------- about ---------------- */
  about() {
    const wrap = el('div', 'pane');
    wrap.appendChild(head('about', false));
    const dl = el('div', 'about-grid');
    const add = (k: string, v: string) => { dl.innerHTML += '<div class="ag-k">' + esc(k) + '</div><div class="ag-v">' + v + '</div>'; };
    add(t('about.version'), esc(APP_VERSION));
    add(t('about.engine'), esc(t('about.engineValue')));
    add(t('about.privacy'), esc(t('about.privacyValue')));
    add('Profile', esc((activeProfile() || {}).name || ''));
    add('Workspace', esc(activeWorkspace().name));
    wrap.appendChild(dl);
    wrap.appendChild(note(APP_NAME + ' · MIT · <b>Ctrl/⌘ + K</b> opens the command palette.'));
    return wrap;
  },
};

export { SECTIONS };
