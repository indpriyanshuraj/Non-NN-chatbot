// aira · src/api/local.ts
// LocalBackend — the default implementation of the API contract, running entirely
// in the page (no network, works offline and from file://).
//
// This file is deliberately ONLY a dispatcher: it owns the envelope, the timing
// and the error wrapping. Every method lives in ./handlers/<domain>.ts, so
// changing one area never means reading (or risking) the others.

import { ERR, METHODS, fail, ok } from './contract.js';
import { HANDLERS, handlerDomains } from './handlers/index.js';
import { logApi } from '../app/log.js';

export { APP_VERSION } from './version.js';
export { isCallable } from './handlers/tools.js';
export { handlerDomains };

export const LocalBackend = {
  name: 'local',
  methods: METHODS.slice(),
  /** Every method name this backend answers — handy for tests and the dev panel. */
  domains: handlerDomains,
  async call(method: string, params?: any) {
    const h = HANDLERS[method];
    if (!h) return fail(ERR.UNSUPPORTED, 'unsupported method: ' + method, { method, supported: METHODS });
    const t0 = Date.now();
    try {
      const result = await h(params || {});
      logApi(method, Date.now() - t0, true);
      return ok(result);
    } catch (e: any) {
      logApi(method, Date.now() - t0, false, e);
      return fail((e && e.code) ? e.code : ERR.INTERNAL, (e && e.message) || String(e), e && e.data);
    }
  },
};
