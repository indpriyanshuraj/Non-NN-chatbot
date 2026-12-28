// aira · src/app/theme.ts
// Theme = a MODE (dark / light / match-system) plus, optionally, a THEME PLUGIN
// that supplies its own palette. A plugin theme wins over the mode: it declares
// whether it is dark or light and hands over a set of CSS custom properties,
// which are injected as one <style> element. Nothing else in the app knows.

import { save, state } from '../state.js';
import { appCatalogEntry } from '../plugins/catalogs/app.js';
import { customTheme } from './themes.js';

export type ThemeMode = 'dark' | 'light' | 'system';
export const THEMES: ThemeMode[] = ['dark', 'light', 'system'];

/* The default is `system` — follow the OS. `dark` remains a valid explicit choice;
   it is just no longer what you get when you have expressed no preference. */
export const currentThemeMode = (): ThemeMode => {
  const m = state && state.settings && (state.settings as any).theme;
  return (m === 'light' || m === 'dark') ? m : 'system';
};

const prefersLight = () => {
  try { return typeof matchMedia === 'function' && matchMedia('(prefers-color-scheme: light)').matches; }
  catch (e) { return false; }
};

/* The active theme PLUGIN, if it is one that carries a palette. */
export const activeThemePluginId = () => {
  const tp = state && state.settings && (state.settings as any).themePlugins;
  return (tp && tp.active) || null;      // null = the built-in palette, so the mode decides
};
export const activeThemePlugin = () => appCatalogEntry(activeThemePluginId());
/* A palette can come from the bundled catalog OR from a theme the user made. The
   custom one is checked first, because its id is the active id when it is on. */
export const pluginPalette = () => {
  const id = activeThemePluginId();
  if (id) { const c = customTheme(id); if (c) return { mode: c.mode, vars: c.vars }; }
  const e = appCatalogEntry(id);
  return e && e.theme ? e.theme : null;
};

export const resolvedTheme = (): 'dark' | 'light' => {
  const pal = pluginPalette();
  if (pal) return pal.mode;                       // a theme plugin decides
  const m = currentThemeMode();
  return m === 'system' ? (prefersLight() ? 'light' : 'dark') : m;
};

function injectVars(vars: Record<string, string> | null) {
  let el = document.getElementById('themeVars');
  if (!vars) { if (el) el.remove(); return; }
  if (!el) { el = document.createElement('style'); el.id = 'themeVars'; document.head.appendChild(el); }
  el.textContent = ':root{' + Object.keys(vars).map(k => k + ':' + vars[k]).join(';') + '}';
}

/** Temporarily paint an arbitrary palette, for the editor's live preview.
    Passing null (and calling applyTheme) restores whatever is really active. */
export function previewPalette(vars: Record<string, string> | null, mode?: 'dark' | 'light') {
  if (typeof document === 'undefined') return;
  const root = document.documentElement;
  if (!root || typeof root.setAttribute !== 'function') return;
  if (mode) root.setAttribute('data-theme', mode);
  injectVars(vars);
}

export function applyTheme() {
  if (typeof document === 'undefined') return;
  const t = resolvedTheme();
  document.documentElement.setAttribute('data-theme', t);
  injectVars(pluginPalette() ? pluginPalette()!.vars : null);
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute('content', t === 'light' ? '#f6f6fa' : '#000000');
  return t;
}

export function setTheme(mode: ThemeMode) {
  if (!state) return;
  (state.settings as any).theme = THEMES.includes(mode) ? mode : 'system';
  const s: any = state.settings;
  if (!s.themePlugins) s.themePlugins = {};
  /* Choosing a mode means "use the built-in palette". For `system` that means
     pinning NOTHING — a pinned palette would decide the mode itself and the OS
     preference could never show through. */
  s.themePlugins.active = mode === 'system' ? null : (mode === 'light' ? 'theme-light' : 'theme-dark');
  applyTheme();
  save();
}

export function initTheme() {
  applyTheme();
  try {
    if (typeof matchMedia === 'function') {
      const mq = matchMedia('(prefers-color-scheme: light)');
      const onChange = () => { if (currentThemeMode() === 'system' && !pluginPalette()) applyTheme(); };
      mq.addEventListener ? mq.addEventListener('change', onChange) : mq.addListener(onChange);
    }
  } catch (e) { }
}


/* Text size: compact / normal / large, applied as data-text on <html>. */
export function applyTextSize() {
  const size = (state.settings as any).textSize || 'normal';
  try { document.documentElement.setAttribute('data-text', size); } catch (e) { }
}
