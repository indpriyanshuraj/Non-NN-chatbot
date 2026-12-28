// aira · src/app/log.ts
// Developer logging. OFF by default. When on, it records what the app is doing
// so a problem can be diagnosed from the UI — but it is written to be safe to
// paste: no message content, no secrets, no file names, nothing personal.
//
// Redaction is structural, not best-effort: only metadata we choose is ever
// passed in (method names, error codes, timings, counts), strings are truncated,
// and anything whose KEY looks sensitive is dropped entirely.

export type LogLevel = 'info' | 'warn' | 'error';
export type LogEntry = { t: number; level: LogLevel; area: string; msg: string; data?: any };

const RING_MAX = 300;
const ring: LogEntry[] = [];
let enabled = false;
const listeners = new Set<() => void>();

const SENSITIVE = /(pass|secret|token|auth|cookie|credential|apikey|api_key|key|salt|verifier|recovery)/i;
const truncate = (s: string, n = 140) => (s.length > n ? s.slice(0, n) + '…' : s);

/* Only primitives survive; long strings are cut; sensitive keys are dropped. */
export function scrub(v: any, depth = 0): any {
  if (v == null) return v;
  if (depth > 3) return '[deep]';
  const t = typeof v;
  if (t === 'number' || t === 'boolean') return v;
  if (t === 'string') return truncate(String(v));
  if (Array.isArray(v)) return v.slice(0, 8).map(x => scrub(x, depth + 1));
  if (t === 'object') {
    const out: any = {};
    for (const k of Object.keys(v).slice(0, 16)) {
      if (SENSITIVE.test(k)) { out[k] = '[redacted]'; continue; }
      out[k] = scrub(v[k], depth + 1);
    }
    return out;
  }
  return '[unloggable]';
}

export function setDevLog(on: boolean) { enabled = !!on; if (on) log('log', 'info', 'developer logging enabled'); }
export const devLogEnabled = () => enabled;

export function log(area: string, level: LogLevel, msg: string, data?: any) {
  if (!enabled) return;
  ring.push({ t: Date.now(), level, area, msg: truncate(String(msg)), data: data === undefined ? undefined : scrub(data) });
  if (ring.length > RING_MAX) ring.shift();
  for (const fn of listeners) { try { fn(); } catch (e) { } }
}
export const onLog = (fn: () => void) => { listeners.add(fn); return () => listeners.delete(fn); };
const notify = () => { for (const fn of listeners) { try { fn(); } catch (e) { } } };

/* ---------- filtering ----------
   Two knobs, both persisted with the profile:
     level  — show only one severity
     ignore — substrings to drop, e.g. "send · ok", so a noisy success line can be
              silenced without turning logging off entirely. */
export type LogFilter = { level: 'all' | LogLevel; ignore: string[] };
let filter: LogFilter = { level: 'all', ignore: [] };

export const getLogFilter = (): LogFilter => ({ level: filter.level, ignore: filter.ignore.slice() });
export function setLogFilter(f: Partial<LogFilter>) {
  if (f.level) filter.level = f.level;
  if (Array.isArray(f.ignore)) filter.ignore = f.ignore.filter(Boolean).slice(0, 40);
  notify();
}
export function addIgnore(pattern: string) {
  const p = String(pattern || '').trim();
  if (!p || filter.ignore.includes(p)) return false;
  filter.ignore.push(p); notify(); return true;
}
export function removeIgnore(pattern: string) {
  const before = filter.ignore.length;
  filter.ignore = filter.ignore.filter(x => x !== pattern);
  if (filter.ignore.length !== before) notify();
}
export const isIgnored = (e: LogEntry) => filter.ignore.some(p => e.msg.includes(p) || e.area.includes(p));
export const matchesFilter = (e: LogEntry) =>
  (filter.level === 'all' || e.level === filter.level) && !isIgnored(e);

/** The entries the Developer pane should show, newest last. */
export const filteredEntries = () => ring.filter(matchesFilter);
/** How many are being hidden by the current filter — shown so it is never a mystery. */
export const hiddenCount = () => ring.length - filteredEntries().length;
export const entries = () => ring.slice();
export const clearLog = () => { ring.length = 0; };
export const logCount = () => ring.length;

/* Convenience wrappers used across the app. */
export const logApi = (method: string, ms: number, okv: boolean, err?: any) =>
  log('api', okv ? 'info' : 'error', method + (okv ? ' · ok' : ' · failed') + ' · ' + ms + 'ms',
    err ? { code: err && err.code, message: err && err.message } : undefined);
export const logNet = (provider: string, code: string, ms: number, cached: boolean) =>
  log('net', code === 'ok' ? 'info' : 'warn', provider + ' · ' + code + ' · ' + ms + 'ms' + (cached ? ' · cached' : ''));
export const logPlugin = (family: string, id: string, action: string, okv: boolean) =>
  log('plugin', okv ? 'info' : 'error', family + ' · ' + id + ' · ' + action);

/* Global handlers: capture crashes so they are visible in the dev panel. */
export function installGlobalHandlers() {
  if (typeof window === 'undefined') return;
  window.addEventListener('error', (e: any) => log('window', 'error', e && e.message ? e.message : 'uncaught error',
    { line: e && e.lineno, source: e && e.filename ? 'external' : 'app' }));
  window.addEventListener('unhandledrejection', (e: any) => {
    const r = e && e.reason;
    log('promise', 'error', (r && r.message) ? r.message : String(r));
  });
}
