// aira · src/ui/consent.ts
// The one-time network consent prompt. Aira's promise is that nothing leaves
// the browser; the first time a web tool is about to run, that promise changes,
// so the user is asked — explicitly, once, with the destination named.

import { save, state } from '../state.js';
import { esc } from '../lib/utils.js';
import { openModal } from './overlays.js';

let pendingPrompt: Promise<boolean> | null = null;

export function consentGiven() { return !!(state && state.settings && (state.settings as any).netConsent); }

export function ensureConsent(): Promise<boolean> {
  if (consentGiven()) return Promise.resolve(true);
  if (pendingPrompt) return pendingPrompt;
  pendingPrompt = new Promise<boolean>(resolve => {
    const { box, close } = openModal(
      '<h3>Allow web lookups?</h3>' +
      '<p class="dim">You are about to ask Aira to look something up online. This is the first time — from now on the browser will contact public, keyless APIs directly.</p>' +
      '<ul class="consent-list">' +
      '<li>Only your <b>search terms</b> are sent — no chats, no files, no account.</li>' +
      '<li>Destinations are public endpoints such as <code>en.wikipedia.org</code> and <code>api.open-meteo.com</code>.</li>' +
      '<li>Every request is listed in the <b>execution trace</b> under each answer, so you can see exactly where it went.</li>' +
      '<li>No cookies, no referrer, no telemetry. You can switch it off again in Settings → Plugins.</li>' +
      '</ul>'
    );
    const bar = document.createElement('div');
    bar.className = 'mrow';
    bar.innerHTML = '<button class="btn ghost" data-no>Not now</button><button class="btn primary" data-yes>Allow web lookups</button>';
    box.appendChild(bar);
    (box.querySelector('[data-yes]') as HTMLElement).onclick = () => {
      (state.settings as any).netConsent = true; save(); close(); resolve(true);
    };
    (box.querySelector('[data-no]') as HTMLElement).onclick = () => { close(); resolve(false); };
  }).finally(() => { pendingPrompt = null; });
  return pendingPrompt;
}
