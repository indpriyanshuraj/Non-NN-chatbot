// aira · src/app/themes.ts
// Custom themes: a palette you make, export as a small JSON file, and import back.
//
// A theme here is COLOURS ONLY. That is not a limitation, it is the point — it is
// what lets a theme be a ~700-byte file that means the same thing on someone else's
// machine. Motion, link treatment and contrast level are display preferences that
// live beside a theme and travel separately: exporting a palette must not carry
// someone's reduced-motion setting with it, and importing one must not overwrite it.

import { state } from '../state.js';
import { verdict, type Problem } from './contrast.js';

export type ThemeVars = Record<string, string>;
export type CustomTheme = { id: string; name: string; mode: 'dark' | 'light'; vars: ThemeVars; created: number };

/* The colours a theme may set — the full set the interface reads. Grouped the way
   someone editing a palette actually thinks about it: surfaces, then text, then
   accents, then the semantic colours. */
export const THEME_FIELDS: { key: string; label: string; group: string }[] = [
  { key: '--bg', label: 'Background', group: 'Surfaces' },
  { key: '--surface', label: 'Surface', group: 'Surfaces' },
  { key: '--surface2', label: 'Surface, raised', group: 'Surfaces' },
  { key: '--surface3', label: 'Surface, control', group: 'Surfaces' },
  { key: '--border', label: 'Border', group: 'Surfaces' },
  { key: '--border2', label: 'Border, strong', group: 'Surfaces' },
  { key: '--text', label: 'Text', group: 'Text' },
  { key: '--dim', label: 'Text, secondary', group: 'Text' },
  { key: '--faint', label: 'Text, faint', group: 'Text' },
  { key: '--accent', label: 'Accent', group: 'Accent' },
  { key: '--accent-dim', label: 'Accent, muted', group: 'Accent' },
  { key: '--accent-text', label: 'Accent text and links', group: 'Accent' },
  { key: '--green', label: 'Success', group: 'Status' },
  { key: '--amber', label: 'Warning', group: 'Status' },
  { key: '--red', label: 'Danger', group: 'Status' },
];

export const BASE_DARK: ThemeVars = {
  '--bg': '#000000', '--surface': '#070707', '--surface2': '#0d0d0d', '--surface3': '#141414',
  '--border': '#1b1b1b', '--border2': '#262626',
  '--text': '#f2f2f2', '--dim': '#9a9a9a', '--faint': '#5c5c5c',
  '--accent': '#e6e6e6', '--accent-dim': '#2e2e2e', '--accent-text': '#ffffff',
  '--green': '#00d4aa', '--red': '#ff5470', '--amber': '#ffb454',
};
export const BASE_LIGHT: ThemeVars = {
  '--bg': '#f6f6fa', '--surface': '#ffffff', '--surface2': '#f1f1f7', '--surface3': '#e7e7f0',
  '--border': '#e3e3ec', '--border2': '#d3d3e0',
  '--text': '#17171f', '--dim': '#5b5b6c', '--faint': '#8b8b9c',
  '--accent': '#1a1a1a', '--accent-dim': '#e2e2e2', '--accent-text': '#111111',
  '--green': '#0f9d7a', '--red': '#d33a58', '--amber': '#b1741a',
};

const ARTEFACT = 'aira-theme';
const store = (): CustomTheme[] => {
  const s: any = state && state.settings;
  if (!s) return [];
  if (!Array.isArray(s.customThemes)) s.customThemes = [];
  return s.customThemes;
};

export const customThemes = (): CustomTheme[] => store().slice();
export const customTheme = (id: string): CustomTheme | null => store().find(t => t.id === id) || null;

/** A blank draft to edit. Starts from the palette you are looking at now. */
export function newThemeDraft(mode: 'dark' | 'light' = 'dark'): CustomTheme {
  return { id: '', name: '', mode, vars: Object.assign({}, mode === 'light' ? BASE_LIGHT : BASE_DARK), created: 0 };
}

/** Keep only colours we know, as valid hex — a theme file is untrusted input. */
export function sanitiseVars(raw: any): ThemeVars {
  const out: ThemeVars = {};
  if (!raw || typeof raw !== 'object') return out;
  for (const f of THEME_FIELDS) {
    const v = raw[f.key];
    if (typeof v === 'string' && /^#[0-9a-fA-F]{3}([0-9a-fA-F]{3})?$/.test(v.trim())) out[f.key] = v.trim().toLowerCase();
  }
  return out;
}

export type SaveResult = { ok: boolean; level: 'pass' | 'warn' | 'fail'; blocking: Problem[]; warnings: Problem[]; id?: string; error?: string };

/** Create or update. A palette that fails the guard is REFUSED, and the pair is named. */
export function saveCustomTheme(theme: CustomTheme): SaveResult {
  const vars = sanitiseVars(theme.vars);
  const name = (theme.name || '').trim();
  if (!name) return { ok: false, level: 'fail', blocking: [], warnings: [], error: 'Give the theme a name.' };
  const v = verdict(vars);
  if (!v.ok) return { ok: false, level: v.level, blocking: v.blocking, warnings: v.warnings };

  const list = store();
  if (theme.id) {
    const i = list.findIndex(t => t.id === theme.id);
    if (i >= 0) { list[i] = Object.assign({}, list[i], { name, mode: theme.mode, vars }); return { ok: true, level: v.level, blocking: [], warnings: v.warnings, id: list[i].id }; }
  }
  const id = 'theme-custom-' + Date.now().toString(36) + Math.random().toString(36).slice(2, 6);
  list.push({ id, name, mode: theme.mode, vars, created: Date.now() });
  return { ok: true, level: v.level, blocking: [], warnings: v.warnings, id };
}

export function removeCustomTheme(id: string) {
  const list = store();
  const i = list.findIndex(t => t.id === id);
  if (i >= 0) list.splice(i, 1);
}

/* ---------------- the file ---------------- */

export function themeArtefact(t: { name: string; mode: string; vars: ThemeVars }): string {
  return JSON.stringify({ format: ARTEFACT, version: 1, name: t.name, mode: t.mode, vars: t.vars }, null, 2);
}

/** Read a theme file. Refuses anything that is not one, or that fails the guard. */
export function parseArtefact(text: string): { ok: boolean; theme?: { name: string; mode: 'dark' | 'light'; vars: ThemeVars }; error?: string; blocking?: Problem[] } {
  let j: any;
  try { j = JSON.parse(text); } catch (e) { return { ok: false, error: 'That is not a JSON file.' }; }
  if (!j || j.format !== ARTEFACT) return { ok: false, error: 'That is not an Aira theme file.' };
  const vars = sanitiseVars(j.vars);
  if (!Object.keys(vars).length) return { ok: false, error: 'The file carries no colours.' };
  const v = verdict(vars);
  if (!v.ok) return { ok: false, error: 'That palette fails the contrast check.', blocking: v.blocking };
  return { ok: true, theme: { name: String(j.name || 'Imported theme').slice(0, 60), mode: j.mode === 'light' ? 'light' : 'dark', vars } };
}

/* ---------------- code highlighting, a SECOND independent choice ----------------
   The syntax palette is not part of the app theme. You can read the interface in
   Paper and code in One Dark, and neither should drag the other along. It is only
   offered when the highlighting component (hljs) is installed, because without it
   code is plain and a palette for it would be a setting that does nothing. */

export type CodeTheme = { id: string; name: string; mode: 'dark' | 'light'; vars: Record<string, string> };

export const CODE_THEMES: CodeTheme[] = [
  { id: 'code-match', name: 'Match the interface', mode: 'dark', vars: {} },
  { id: 'code-one-dark', name: 'One Dark', mode: 'dark', vars: {
    '--code-bg': '#282c34', '--code-border': '#3a3f4b', '--code-fg': '#abb2bf',
    '--code-kw': '#c678dd', '--code-str': '#98c379', '--code-num': '#d19a66', '--code-com': '#5c6370',
    '--code-fn': '#61afef', '--code-type': '#e5c07b', '--code-attr': '#d19a66' } },
  { id: 'code-one-light', name: 'One Light', mode: 'light', vars: {
    '--code-bg': '#fafafa', '--code-border': '#e3e3e6', '--code-fg': '#383a42',
    '--code-kw': '#a626a4', '--code-str': '#50a14f', '--code-num': '#986801', '--code-com': '#a0a1a7',
    '--code-fn': '#4078f2', '--code-type': '#c18401', '--code-attr': '#986801' } },
  { id: 'code-solarized', name: 'Solarized', mode: 'dark', vars: {
    '--code-bg': '#002b36', '--code-border': '#12505f', '--code-fg': '#93a1a1',
    '--code-kw': '#859900', '--code-str': '#2aa198', '--code-num': '#d33682', '--code-com': '#586e75',
    '--code-fn': '#268bd2', '--code-type': '#b58900', '--code-attr': '#cb4b16' } },
];

export const activeCodeThemeId = () => {
  const s: any = state && state.settings;
  return (s && s.highlightTheme) || 'code-match';
};
export const activeCodeTheme = (): CodeTheme => CODE_THEMES.find(c => c.id === activeCodeThemeId()) || CODE_THEMES[0];

/** Paint the code palette. `code-match` means "inherit the app theme", so it clears. */
export function applyCodeTheme() {
  if (typeof document === 'undefined') return;
  const root = document.documentElement;
  if (!root || typeof root.setAttribute !== 'function') return;   // a DOM-free host (the engine suite)
  const t = activeCodeTheme();
  if (!t.vars || !Object.keys(t.vars).length) { root.removeAttribute('data-code-theme'); }
  else { root.setAttribute('data-code-theme', t.id); }
  let el = document.getElementById('codeVars');
  if (!t.vars || !Object.keys(t.vars).length) { if (el) el.remove(); return; }
  if (!el) { el = document.createElement('style'); el.id = 'codeVars'; document.head.appendChild(el); }
  el.textContent = ':root{' + Object.keys(t.vars).map(k => k + ':' + t.vars[k]).join(';') + '}';
}

export function setCodeTheme(id: string) {
  const s: any = state && state.settings;
  if (!s) return;
  s.highlightTheme = CODE_THEMES.some(c => c.id === id) ? id : 'code-match';
  applyCodeTheme();
}
