// aira · src/plugins/tools/manager.ts
// Install state and per-function permissions for plugins.
//
// Two separate ideas, deliberately:
//   • INSTALLED — the plugin's code is present.
//   • ALLOWED   — the user permits one specific function to run.
// Installing never grants every function a plugin ships.

import { save, state } from '../../state.js';
import { CATALOG, catalogEntry, CATEGORIES } from './catalog.js';
import type { ToolPluginManifest } from './types.js';

type Cfg = { installed: Record<string, boolean>; functions: Record<string, boolean> };

function cfg(): Cfg {
  const s: any = state.settings;
  if (!s.toolPlugins) s.toolPlugins = { installed: {}, functions: {} };
  const c = s.toolPlugins as Cfg;
  c.installed = c.installed || {};
  c.functions = c.functions || {};
  return c;
}

export function isInstalled(id: string): boolean {
  const e = catalogEntry(id);
  if (!e) return false;
  const c = cfg();
  return typeof c.installed[id] === 'boolean' ? c.installed[id] : !!e.installedByDefault;
}
export function install(id: string) { if (!catalogEntry(id)) return false; cfg().installed[id] = true; save(); return true; }
export function uninstall(id: string) { if (!catalogEntry(id)) return false; cfg().installed[id] = false; save(); return true; }

/* Which plugin (if any) owns a tool. Core tools have no owner → always allowed. */
export const ownerOfTool = (tool: string) => CATALOG.find(e => e.provides.some(f => f.tool === tool)) || null;

export function isFunctionAllowed(tool: string): boolean {
  const owner = ownerOfTool(tool);
  if (!owner) return true;                       // a core tool
  if (!isInstalled(owner.id)) return false;
  return cfg().functions[tool] !== false;        // allowed unless explicitly denied
}
export function setFunction(tool: string, on: boolean) {
  const c = cfg();
  c.functions[tool] = !!on;
  save();
}

export function toolPermission(tool: string) {
  const owner = ownerOfTool(tool);
  if (!owner) return { core: true, installed: true, allowed: true, plugin: null };
  return { core: false, plugin: owner.id, installed: isInstalled(owner.id), allowed: isFunctionAllowed(tool) };
}

/* Marketplace view: entries + install state + every function's state. */
export function marketplaceList(opts: { q?: string; category?: string } = {}) {
  const q = (opts.q || '').trim().toLowerCase();

  /* The haystack is what a search actually reaches. It used to cover only the pack's own
     text, so searching for the TOOL you wanted ("weather", "hash", "wikipedia") found
     nothing even though the card lists it. It now includes each provided function's label
     and tool name, the category name, and the plugin id. */
  const hay = (e: ToolPluginManifest) => [
    e.id, e.name, e.description, (e.tags || []).join(' '), e.category,
    (CATEGORIES.find(c => c.id === e.category) || {}).name || '',
    e.provides.map(f => f.label + ' ' + f.tool).join(' '),
  ].join(' ').toLowerCase();

  const byQuery = (e: ToolPluginManifest) => !q || hay(e).includes(q);
  const byCat = (e: ToolPluginManifest) => !opts.category || e.category === opts.category;

  const decorate = (e: ToolPluginManifest) => ({
    ...e,
    installed: isInstalled(e.id),
    provides: e.provides.map(f => ({ ...f, allowed: isFunctionAllowed(f.tool) })),
    allowedCount: e.provides.filter(f => isFunctionAllowed(f.tool)).length,
    requiresOnline: !!e.requiresOnline,
  });

  const matched = CATALOG.filter(byQuery);
  const items = matched.filter(byCat).map(decorate);

  /* Counts follow the QUERY, not the whole catalog: a rail that says "Web & knowledge 4"
     while the list shows one match is simply wrong. */
  const countsByCategory: Record<string, number> = {};
  for (const e of matched) countsByCategory[e.category] = (countsByCategory[e.category] || 0) + 1;

  const installedCount = CATALOG.filter(e => isInstalled(e.id)).length;
  return {
    items, installedCount, total: CATALOG.length,
    countsByCategory, matchedTotal: matched.length, query: q,
  };
}

export function installedPlugins() { return CATALOG.filter(e => isInstalled(e.id)).map(e => e.id); }
export function permissionSummary() {
  const c = cfg();
  return {
    installed: installedPlugins(),
    denied: Object.keys(c.functions).filter(t => c.functions[t] === false),
  };
}
