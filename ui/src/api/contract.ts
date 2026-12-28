// aira · src/api/contract.ts
// The one boundary between the UI and "the backend".
//
// Every operation the UI needs is named here and has a fixed request/response
// shape. Today the only implementation is LocalBackend (in-process, offline).
// A real server can be dropped in by pointing Settings → API base at it — the
// UI code does not change, because it only ever speaks this contract.

export const API_VERSION = '1';
export const API_BASE = '/api/v1';

/* ---------- error codes ---------- */
export const ERR = {
  BAD_REQUEST: 'bad_request',
  NOT_FOUND: 'not_found',
  UNSUPPORTED: 'unsupported_method',
  UNAVAILABLE: 'unavailable',
  INTERNAL: 'internal',
} as const;

export type ApiErrorShape = { code: string; message: string; data?: any };
export type ApiOk<T> = { ok: true; apiVersion: string; result: T };
export type ApiErr = { ok: false; apiVersion: string; error: ApiErrorShape };
export type ApiResponse<T> = ApiOk<T> | ApiErr;

export const ok = <T>(result: T): ApiOk<T> => ({ ok: true, apiVersion: API_VERSION, result });
export const fail = (code: string, message: string, data?: any): ApiErr =>
  ({ ok: false, apiVersion: API_VERSION, error: { code, message, data } });

/* ---------- client-side error wrapper ---------- */
export class ApiError extends Error {
  code: string; data: any;
  constructor(e: ApiErrorShape) { super(e.message); this.name = 'ApiError'; this.code = e.code; this.data = e.data; }
}

/* ---------- the method surface ---------- */
export const METHODS = [
  'app.info', 'app.capabilities',
  'tools.list', 'tools.get', 'tools.call',
  'chats.list', 'chats.get',
  'chat.send', 'chat.branch', 'chat.branchChat', 'chat.regenerate', 'chat.edit', 'chat.delete',
  'files.list',
  'memory.list',
  'settings.get', 'settings.set',
  'profiles.list', 'profiles.create', 'profiles.update', 'profiles.delete', 'profiles.switch', 'profiles.unlock', 'profiles.lock',
  'workspaces.list', 'workspaces.create', 'workspaces.rename', 'workspaces.delete', 'workspaces.switch', 'workspaces.update',
  'projects.list', 'projects.create', 'projects.rename', 'projects.delete', 'projects.switch', 'projects.update',
  'memory.list', 'memory.add', 'memory.update', 'memory.remove', 'memory.clear',
  'plugins.app', 'plugins.app.install', 'plugins.theme', 'plugins.locale', 'plugins.library',
  'plugins.tools', 'plugins.tools.install', 'plugins.tools.uninstall', 'plugins.tools.function',
  'plugins.tiers', 'plugins.cache.clear',
  'dev.log', 'dev.clear', 'dev.set',
] as const;
export type Method = typeof METHODS[number];

export type ApiRequest = { apiVersion?: string; params?: any };
