// aira · src/api/client.ts
// The single entry point the UI uses to talk to "the backend".
//
//   local  (default) → LocalBackend, in-process, offline, zero network
//   remote           → a real HTTP backend at Settings → API base
//
// The UI calls api('tools.list') either way and gets the same envelope back, so
// swapping in a server is a one-field change, not a refactor.

import { API_VERSION, ApiError, ApiResponse, fail } from './contract.js';
import { LocalBackend } from './local.js';
import { state } from '../state.js';

export type BackendMode = 'local' | 'remote';
export const backend: { mode: BackendMode; base: string } = { mode: 'local', base: '' };

export function resolveBackend() {
  const raw = (state && state.settings && (state.settings as any).apiBase) || '';
  const base = String(raw).trim().replace(/\/+$/, '');
  backend.mode = base ? 'remote' : 'local';
  backend.base = base;
  return backend;
}

export async function api<T = any>(method: string, params?: any): Promise<ApiResponse<T>> {
  const b = resolveBackend();
  if (b.mode === 'local') return LocalBackend.call(method, params) as Promise<ApiResponse<T>>;
  try {
    const res = await fetch(b.base + '/' + method, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ apiVersion: API_VERSION, params: params || {} }),
    });
    if (!res.ok) return fail('http_' + res.status, 'backend returned HTTP ' + res.status) as any;
    const json = await res.json();
    if (!json || typeof json.ok !== 'boolean') return fail('bad_response', 'backend response is not an Aira API envelope') as any;
    return json;
  } catch (e: any) {
    return fail('network', 'could not reach the backend: ' + ((e && e.message) || e)) as any;
  }
}

/* Throwing variant for call sites that prefer try/catch. */
export async function apiResult<T = any>(method: string, params?: any): Promise<T> {
  const r = await api<T>(method, params);
  if (!r.ok) throw new ApiError(r.error);
  return r.result;
}

export const setApiBase = (base: string) => { (state.settings as any).apiBase = base || ''; };
