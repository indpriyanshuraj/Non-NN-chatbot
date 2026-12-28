// aira · src/api/handlers/dev.ts
// dev.* — the developer log. Off unless the user turns it on; the payload is
// already redacted at the source (see app/log.ts).

import { clearLog, devLogEnabled, entries, setDevLog } from '../../app/log.js';

export const devHandlers: Record<string, (p: any) => any> = {
  'dev.log': () => ({ enabled: devLogEnabled(), entries: entries() }),
  'dev.clear': () => { clearLog(); return { cleared: true }; },
  'dev.set': (p) => { setDevLog(!!(p && p.enabled)); return { enabled: devLogEnabled() }; },
};
