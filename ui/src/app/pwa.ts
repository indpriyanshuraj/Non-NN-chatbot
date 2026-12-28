// aira · src/app/pwa.ts
// Install prompt and update prompt — with the first-visit guard.
//
// THE GUARD. A brand-new visitor is being greeted by name and shown a tour. A
// "new version is ready, reload?" bar appearing over that is the worst possible
// first impression, and it is also the easiest thing in this codebase to break
// silently. So both prompts are suppressed until onboarding is dismissed, and
// `announce()` holds the pending one until then. There is a regression test.

import { registerSW } from 'virtual:pwa-register';
import { log } from './log.js';
import { registerMessage, removeMessage } from './messages.js';

export type PwaStatus = { needRefresh: boolean; offlineReady: boolean; installAvailable: boolean };

const listeners = new Set<() => void>();
let status: PwaStatus = { needRefresh: false, offlineReady: false, installAvailable: false };
let updateSW: ((reload?: boolean) => Promise<void>) | null = null;
let deferredPrompt: any = null;

/* --- the guard --- */
let onboardingDone = false;
let pendingAnnounce: (() => void) | null = null;

export function setOnboardingDone(v: boolean) {
  onboardingDone = !!v;
  if (onboardingDone && pendingAnnounce) { const f = pendingAnnounce; pendingAnnounce = null; f(); }
}
export const isOnboardingDone = () => onboardingDone;
/** Run now if onboarding is finished, otherwise as soon as it is. */
function announce(fn: () => void) { if (onboardingDone) fn(); else pendingAnnounce = fn; }

const emit = () => { for (const f of listeners) { try { f(); } catch (e) { } } };
export const onPwaChange = (fn: () => void) => { listeners.add(fn); return () => listeners.delete(fn); };
export const pwaStatus = () => ({ ...status });
export const pwaSupported = () => typeof navigator !== 'undefined' && 'serviceWorker' in navigator;

export function initPwa() {
  if (!pwaSupported()) return;
  try {
    updateSW = registerSW({
      immediate: false,
      onNeedRefresh() {
        status.needRefresh = true; emit();
        announce(() => { renderBar(); log('pwa', 'info', 'update available'); });
      },
      onOfflineReady() { status.offlineReady = true; emit(); },
      onRegisterError(e: any) { log('pwa', 'warn', 'service worker registration failed · ' + ((e && e.message) || e)); },
    });
  } catch (e: any) {
    log('pwa', 'warn', 'registerSW unavailable · ' + ((e && e.message) || e));
  }

  window.addEventListener('beforeinstallprompt', (e: any) => {
    e.preventDefault();                 // keep the mini-infobar away; we ask ourselves
    deferredPrompt = e;
    status.installAvailable = true; emit();
    announce(() => { renderBar(); log('pwa', 'info', 'install available'); });
  });
  window.addEventListener('appinstalled', () => {
    deferredPrompt = null; status.installAvailable = false; emit(); renderBar();
  });
}

/** Accept the update: tell the waiting worker to take over, then reload. */
export async function applyUpdate() {
  try { if (updateSW) await updateSW(true); } catch (e) { try { location.reload(); } catch (e2) { } }
}
export function dismissUpdate() { status.needRefresh = false; emit(); renderBar(); }

/** Offer installation. Resolves to whether the user accepted. */
export async function promptInstall(): Promise<boolean> {
  if (!deferredPrompt) return false;
  try {
    deferredPrompt.prompt();
    const choice = await deferredPrompt.userChoice;
    deferredPrompt = null; status.installAvailable = false; emit(); renderBar();
    return choice && choice.outcome === 'accepted';
  } catch (e) { return false; }
}

export function dismissInstall() { status.installAvailable = false; emit(); renderBar(); }

/* ---------------- the bar ---------------- */
/* One small, dismissible bar for both prompts. It never appears before onboarding
   (announce() guarantees that) and never blocks the composer. */
/* The update and the install offer are APP-LEVEL MESSAGES now — one place, one shape,
   with an × that actually sticks. */
function renderBar() {
  if (status.needRefresh) {
    registerMessage({
      id: 'pwa-update', title: 'An update is ready', body: 'Aira has a newer version. It will wait until you say so.',
      detail: 'Applying it reloads the app. Nothing you have written is lost — it is all in this browser already.',
      actions: [{ label: 'Update now', run: () => { removeMessage('pwa-update'); applyUpdate(); } }],
    });
  } else removeMessage('pwa-update');
  if (status.installAvailable) {
    registerMessage({
      id: 'pwa-install', title: 'Install Aira', body: 'Add it to your device so it opens like an app and works offline.',
      detail: 'Installed, it launches without a browser bar and keeps working with no connection. You can uninstall it the same way as any app.',
      actions: [{ label: 'Install', run: async () => { const ok = await promptInstall(); if (ok) removeMessage('pwa-install'); } }],
    });
  } else removeMessage('pwa-install');
}
