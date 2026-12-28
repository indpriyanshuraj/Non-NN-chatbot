// aira · src/api/handlers/index.ts
// One method → one handler, composed from small per-domain modules. Adding a
// method means adding it to its domain file; the dispatcher never changes.

import { appHandlers } from './app.js';
import { toolHandlers } from './tools.js';
import { chatHandlers } from './chat.js';
import { scopeHandlers } from './scopes.js';
import { memoryHandlers } from './memory.js';
import { settingsHandlers } from './settings.js';
import { pluginHandlers } from './plugins.js';
import { devHandlers } from './dev.js';

export const HANDLERS: Record<string, (p: any) => any> = Object.assign(
  {},
  appHandlers, toolHandlers, chatHandlers, scopeHandlers,
  memoryHandlers, settingsHandlers, pluginHandlers, devHandlers,
);

export const handlerDomains = () => ({
  app: Object.keys(appHandlers), tools: Object.keys(toolHandlers), chat: Object.keys(chatHandlers),
  scopes: Object.keys(scopeHandlers), memory: Object.keys(memoryHandlers),
  settings: Object.keys(settingsHandlers), plugins: Object.keys(pluginHandlers), dev: Object.keys(devHandlers),
});
