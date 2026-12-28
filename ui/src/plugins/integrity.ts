// aira · src/plugins/integrity.ts
// The build writes integrity.json next to the app: every emitted file with its
// sha256, sha384 and sha512. Scripts and stylesheets are then loaded with the
// browser's OWN Subresource Integrity check, so a tampered payload is refused
// by the engine rather than by our code. This module just serves the hashes.

import { asset, unasset } from '../lib/base.js';
import { log } from '../app/log.js';

type Hashes = { sha256?: string; sha384?: string; sha512?: string };
let map: Record<string, Hashes> | null = null;
let inflight: Promise<void> | null = null;

export function loadIntegrity(): Promise<void> {
  if (map) return Promise.resolve();
  if (inflight) return inflight;
  inflight = (async () => {
    try {
      const r = await fetch(asset('/integrity.json'), { credentials: 'omit' });
      const j = r.ok ? await r.json() : null;
      map = (j && j.files) || {};
    } catch (e) {
      map = {};                                   // no manifest → load without SRI
      log('plugin', 'warn', 'integrity manifest unavailable; loading without SRI');
    }
  })();
  return inflight;
}

export const integrityReady = () => !!map;
export const integrityManifest = () => (map ? { ...map } : {});

/** "sha256-… sha384-… sha512-…" — the browser picks the strongest it supports. */
export function sriFor(path: string): string {
  if (!map) return '';
  const key = unasset(path);
  const e = map[key] || map[path] || null;
  if (!e) return '';
  return [e.sha256 && 'sha256-' + e.sha256, e.sha384 && 'sha384-' + e.sha384, e.sha512 && 'sha512-' + e.sha512]
    .filter(Boolean).join(' ');
}
