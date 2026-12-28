/// <reference lib="webworker" />
// aira · src/sw.ts
// The service worker, as ordinary code.
//
// Workbox's injectManifest fills `self.__WB_MANIFEST` with the precache list
// generated from the build, so the list can never drift from what was emitted —
// which is the bug the hand-rolled worker kept having. Everything app-specific
// stays as plain code below, because that is what we actually need to control:
// the API is never cached, plugin payloads are cached deliberately, and a
// navigation falls back to the shell.

import { precacheAndRoute, cleanupOutdatedCaches, matchPrecache } from 'workbox-precaching';
import { registerRoute, NavigationRoute } from 'workbox-routing';
import { CacheFirst } from 'workbox-strategies';
import { clientsClaim } from 'workbox-core';

declare const self: ServiceWorkerGlobalScope & { __WB_MANIFEST: any[] };
declare const __TV_BASE__: string;

const BASE = typeof __TV_BASE__ !== 'undefined' ? __TV_BASE__ : '';
const at = (p: string) => BASE + p;

cleanupOutdatedCaches();
precacheAndRoute(self.__WB_MANIFEST);
clientsClaim();

/* Plugin payloads are content-stable and integrity-checked when they load, so
   cache-first is right — and it is what makes an installed app work offline. */
registerRoute(
  ({ url }) => url.pathname.startsWith(at('/plugins/')),
  new CacheFirst({ cacheName: 'aira-plugins-v1' }),
);

/* Icons and locale bundles are content-stable: cache-first keeps them instant. */
registerRoute(
  ({ url }) => url.pathname.startsWith(at('/icons/')) || url.pathname.startsWith(at('/locales/')),
  new CacheFirst({ cacheName: 'aira-static-v1' }),
);

/* The API is NEVER cached and never handled here: local mode answers in-process,
   and a real backend must always be reached live. */
registerRoute(
  ({ url }) => url.pathname.startsWith(at('/api/')),
  ({ request }) => fetch(request),
);

/* Any navigation falls back to the shell, so a deep link works offline. */
registerRoute(new NavigationRoute(async () => {
  const cached = await matchPrecache(at('/index.html'));
  return cached || fetch(at('/index.html'));
}));

/* The page asks for this when the user accepts an update, so the new worker takes
   over at a moment they chose rather than mid-typing. */
self.addEventListener('message', (event: any) => {
  if (!event.data) return;
  if (event.data.type === 'SKIP_WAITING') self.skipWaiting();
  if (event.data.type === 'CLEAR_CACHES') {
    event.waitUntil(
      caches.keys().then((keys) => Promise.all(keys.map((k) => caches.delete(k)))),
    );
  }
});
