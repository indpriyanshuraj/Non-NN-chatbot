// aira · src/api/handlers/settings.ts
// settings.* — read and patch the active profile's settings.

import { save, state } from '../../state.js';

export const settingsHandlers: Record<string, (p: any) => any> = {
  'settings.get': () => {
    const s: any = state.settings || {};
    return {
      maxFileMB: s.maxFileMB, keepDrafts: !!s.keepDrafts, apiBase: s.apiBase || '',
      toolsUnlockLevel: s.toolsUnlockLevel == null ? 2 : s.toolsUnlockLevel, preset: s.preset || null,
      plugins: { ...(s.plugins || {}) },
      theme: s.theme || 'dark', locale: s.locale || 'en-IN',
      netConsent: !!s.netConsent, devLog: !!s.devLog,
      toolPlugins: { ...(s.toolPlugins || {}) },
      themePlugins: { ...(s.themePlugins || {}) },
      localePlugins: { ...(s.localePlugins || {}) },
    };
  },
  'settings.set': (p) => {
    Object.assign(state.settings, (p && p.patch) || {});
    save();
    return settingsHandlers['settings.get']({});
  },
};
