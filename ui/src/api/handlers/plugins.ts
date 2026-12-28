// aira · src/api/handlers/plugins.ts
// plugins.* — the two marketplace families behind one set of verbs:
//   app customisation (themes, locales, accessibility, libraries)
//   plugins          (MCP-style capability packs)

import { ERR } from '../contract.js';
import { pluginInfo, setEnabled } from '../../plugins/registry.js';
import { marketplaceList, install, uninstall, setFunction, permissionSummary } from '../../plugins/tools/manager.js';
import { CATALOG, CATEGORIES } from '../../plugins/tools/catalog.js';
import { appMarketList, appPluginSummary, setActiveLocale, setActiveTheme, setAppInstalled } from '../../plugins/manager.js';
import { assetTierReport, clearAssetCache } from '../../plugins/loader.js';

export const pluginHandlers: Record<string, (p: any) => any> = {
  /* ---------- app customisation ---------- */
  'plugins.app': (p) => {
    const list = appMarketList({ kind: p && p.kind, category: p && p.category, q: p && p.q });
    return { ...list, summary: appPluginSummary(), libraries: pluginInfo() };
  },
  'plugins.app.install': (p) => {
    if (!setAppInstalled(p.id, p.installed !== false)) throw Object.assign(new Error('no such app plugin'), { code: ERR.NOT_FOUND });
    return { id: p.id, installed: p.installed !== false };
  },
  'plugins.theme': (p) => {
    if (p && p.id) { if (!setActiveTheme(p.id)) throw Object.assign(new Error('no such theme'), { code: ERR.NOT_FOUND }); return { active: p.id }; }
    return { active: appPluginSummary().activeTheme };
  },
  'plugins.locale': (p) => {
    if (p && (p.id || p.code)) { if (!setActiveLocale(p.id || p.code)) throw Object.assign(new Error('no such locale'), { code: ERR.NOT_FOUND }); return { active: appPluginSummary().activeLocale }; }
    return { active: appPluginSummary().activeLocale };
  },

  /* ---------- plugins ---------- */
  'plugins.tools': (p) => ({
    ...marketplaceList({ q: p && p.q, category: p && p.category }),
    categories: CATEGORIES,
    catalog: CATALOG.map(e => ({ id: e.id, name: e.name, category: e.category, version: e.version, size: e.size, placeholder: !!e.placeholder })),
    permissions: permissionSummary(),
  }),
  'plugins.tools.install': (p) => { if (!install(p.id)) throw Object.assign(new Error('no such plugin'), { code: ERR.NOT_FOUND }); return { id: p.id, installed: true }; },
  'plugins.tools.uninstall': (p) => { if (!uninstall(p.id)) throw Object.assign(new Error('no such plugin'), { code: ERR.NOT_FOUND }); return { id: p.id, installed: false }; },
  'plugins.tools.function': (p) => { setFunction(p.tool, p.allowed !== false); return { tool: p.tool, allowed: p.allowed !== false }; },
  'plugins.library': (p) => { setEnabled(p.id, p.enabled !== false); return { id: p.id, enabled: p.enabled !== false }; },

  /* ---------- storage tiers ---------- */
  'plugins.tiers': () => assetTierReport(),
  'plugins.cache.clear': async () => { await clearAssetCache(); return { cleared: true }; },
};
