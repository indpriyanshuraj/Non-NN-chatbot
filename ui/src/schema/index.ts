// aira · src/schema/index.ts
// Validation, deliberately staged.
//
// Phase 0 ran in `report` mode: it counted and logged what did not match and never
// altered a value, so we could see what real stored data looks like before anything
// was allowed to enforce it. Phase 6 flipped the default to `enforce`, which
// repair-or-quarantines at the read boundary (see enforce.ts). `report` remains
// available as a setting, because it is the right mode when investigating.
//
// Cost discipline: validation happens at BOUNDARIES (a storage read, a catalog
// load, a network response) and never on the render path.

import * as v from 'valibot';
import { log } from '../app/log.js';

export type ValidationMode = 'off' | 'report' | 'enforce';

let mode: ValidationMode = 'enforce';
const stats = { checked: 0, issues: 0, byShape: {} as Record<string, number>, lastIssue: '' as string };

export const validationMode = () => mode;
export function setValidationMode(m: ValidationMode) { mode = m; }

/* What enforcement has done to real data. Surfaced in the Developer pane, because
   silent repair is indistinguishable from silent data loss unless you can see it. */
const repairs = { runs: 0, repaired: 0, quarantined: 0, lastSummary: [] as string[] };
export function recordRepair(report: { repaired: string[]; quarantined: any[]; summary: string[] }) {
  repairs.runs++;
  repairs.repaired += report.repaired.length;
  repairs.quarantined += report.quarantined.length;
  repairs.lastSummary = report.summary.slice(0, 6);
  if (report.repaired.length || report.quarantined.length) {
    log('schema', 'warn', 'repaired ' + report.repaired.length + ', quarantined ' + report.quarantined.length,
      { fields: report.repaired.slice(0, 6) });
  }
}
export const repairStats = () => ({ mode, ...repairs, lastSummary: repairs.lastSummary.slice() });
export function resetRepairStats() { repairs.runs = 0; repairs.repaired = 0; repairs.quarantined = 0; repairs.lastSummary = []; }
export function resetValidationStats() { stats.checked = 0; stats.issues = 0; stats.byShape = {}; stats.lastIssue = ''; }
export const validationStats = () => ({ mode, ...stats, byShape: { ...stats.byShape } });

/**
 * Check `value` against `schema`. In `report` mode the value is returned exactly
 * as it arrived, whatever the result — this function cannot corrupt anything.
 */
export function validateOnRead<T>(shape: string, schema: any, value: T, where: string): T {
  if (mode === 'off' || value == null) return value;
  stats.checked++;
  let result: any;
  try {
    result = v.safeParse(schema, value);
  } catch (e: any) {
    // A validator must never be the thing that breaks a read.
    log('schema', 'error', shape + ' · validator threw · ' + ((e && e.message) || e));
    return value;
  }
  if (!result.success) {
    stats.issues++;
    stats.byShape[shape] = (stats.byShape[shape] || 0) + 1;
    const first = result.issues && result.issues[0];
    const path = first && first.path ? first.path.map((p: any) => p.key).join('.') : '';
    const msg = shape + ' · ' + where + (path ? ' · at ' + path : '') + ' · ' + ((first && first.message) || 'invalid');
    stats.lastIssue = msg;
    log('schema', 'warn', msg, { issues: result.issues ? result.issues.length : 0 });
  }
  return value;
}
