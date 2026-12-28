// aira · src/api/handlers/app.ts
// app.* — identity and runtime capability reporting.

import { state } from '../../state.js';
import { Store } from '../../lib/storage.js';
import { detectCapabilities, listTools } from '../tools.js';
import { APP_VERSION } from '../version.js';

export const appHandlers: Record<string, (p: any) => any> = {
  'app.info': () => ({
    name: 'talvaar',
    version: APP_VERSION,
    backend: 'local',
    storage: Store.mode,
    chats: state.chats.length,
    knowledge: (state.knowledge || []).length,
    tools: listTools({ pageSize: 1 }).total,
  }),
  'app.capabilities': () => detectCapabilities(),
};
