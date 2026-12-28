// aira · src/plugins/manager.ts
// The app-customisation family: themes, locales, accessibility and the app's own
// libraries. Same verbs as the tool marketplace (install / enable / active), so
// Settings can present both families with one mental model.

import { save, state } from '../state.js';
import { APP_CATALOG, appCatalogEntry, appCatalogByKind, type AppPluginKind } from './catalogs/app.js';
import { isEnabled as libEnabled, setEnabled as setLibEnabled } from './registry.js';
import { applyTheme } from '../app/theme.js';
import { customTheme } from '../app/themes.js';

/* The app's libraries keep their existing registry; the catalog addresses them by
   a stable id so one UI can drive both. */
export const LIB_BRIDGE: Record<string, string> = {
  'lib-markdown': 'markdown', 'lib-sanitize': 'sanitize', 'lib-highlight': 'highlight',
  'lib-math': 'math', 'lib-pos': 'pos', 'lib-speech': 'speech',
};

type Store = { installed: Record<string, boolean>; active?: string };
function cfg(key: string): Store {
  const s: any = state.settings;
  if (!s[key]) s[key] = { installed: {} };
  s[key].installed = s[key].installed || {};
  return s[key] as Store;
}
const THEMES = 'themePlugins', LOCALES = 'localePlugins', A11Y = 'appPlugins';

export function isAppInstalled(id: string): boolean {
  const e = appCatalogEntry(id);
  if (!e) return false;
  if (e.kind === 'library') return libEnabled(LIB_BRIDGE[id] || '');
  const key = e.kind === 'theme' ? THEMES : e.kind === 'locale' ? LOCALES : A11Y;
  const c = cfg(key);
  return typeof c.installed[id] === 'boolean' ? c.installed[id] : !!e.installedByDefault;
}
export function setAppInstalled(id: string, on: boolean) {
  const e = appCatalogEntry(id);
  if (!e) return false;
  if (e.kind === 'library') { setLibEnabled(LIB_BRIDGE[id] || '', on); return true; }
  const key = e.kind === 'theme' ? THEMES : e.kind === 'locale' ? LOCALES : A11Y;
  cfg(key).installed[id] = !!on;
  save();
  return true;
}

/* ---------- active theme ---------- */
export const activeThemeId = () => cfg(THEMES).active || 'theme-dark';
export function setActiveTheme(id: string) {
  /* a theme the user made is as active as a bundled one */
  const custom = customTheme(id);
  if (custom) { cfg(THEMES).installed[id] = true; cfg(THEMES).active = id; save(); applyTheme(); return true; }
  const e = appCatalogEntry(id);
  if (!e || e.kind !== 'theme' || e.placeholder) return false;
  cfg(THEMES).installed[id] = true;
  cfg(THEMES).active = id;
  save();
  applyTheme();
  return true;
}
export function themeVarsFor(id = activeThemeId()) {
  const e = appCatalogEntry(id);
  return e && e.theme ? e.theme.vars : null;
}
export const activeThemeMode = (): 'dark' | 'light' | null => {
  const e = appCatalogEntry(activeThemeId());
  return e && e.theme ? e.theme.mode : null;
};

/* ---------- active locale ---------- */
export const activeLocaleId = () => cfg(LOCALES).active || 'locale-en';
export function setActiveLocale(id: string) {
  const e = appCatalogEntry(id);
  if (!e || e.kind !== 'locale' || e.placeholder) return false;
  cfg(LOCALES).installed[id] = true;
  cfg(LOCALES).active = id;
  save();
  return true;
}
export function localeStringsFor(id = activeLocaleId()) {
  const e = appCatalogEntry(id);
  return e && e.locale ? e.locale.strings : null;
}

/* ---------- the marketplace view ---------- */
export function appMarketList(opts: { kind?: AppPluginKind; category?: string; q?: string } = {}) {
  const q = (opts.q || '').trim().toLowerCase();
  const items = APP_CATALOG
    .filter(e => !opts.kind || e.kind === opts.kind)
    .filter(e => !opts.category || e.category === opts.category)
    .filter(e => !q || (e.id + ' ' + e.name + ' ' + e.description + ' ' + (e.tags || []).join(' ')).toLowerCase().includes(q))
    .map(e => ({
      ...e,
      installed: isAppInstalled(e.id),
      active: (e.kind === 'theme' && activeThemeId() === e.id) || (e.kind === 'locale' && activeLocaleId() === e.id),
    }));
  const counts: Record<string, number> = {};
  for (const e of APP_CATALOG) counts[e.category] = (counts[e.category] || 0) + 1;
  return { items, counts, kinds: ['theme', 'locale', 'accessibility', 'library'] as AppPluginKind[] };
}
export const appPluginSummary = () => ({
  themes: appCatalogByKind('theme').filter(e => isAppInstalled(e.id)).length,
  locales: appCatalogByKind('locale').filter(e => isAppInstalled(e.id)).length,
  activeTheme: activeThemeId(), activeLocale: activeLocaleId(),
});
