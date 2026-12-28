// aira · src/app/messages.ts
// ONE place for app-level messages: an available update, the install offer, and the
// first-visit suggestions.
//
// They all have the same shape, which is the point — a title, a line of body, an optional
// detail behind "Show more", actions, and an × that dismisses it FOR GOOD. A message that
// comes back after you have dismissed it is worse than one you never saw.
//
// Dismissal is device-level (localStorage), not per profile: "I have seen this" is about
// the device, and it should not reappear just because you switched profile.

import { el, esc } from '../lib/utils.js';
import { t } from './i18n.js';

export type AppAction = { label: string; run: () => void };
export type AppMessage = {
  id: string;
  kind?: 'info' | 'warn';
  title: string;
  body: string;
  detail?: string;
  actions?: AppAction[];
};

const DISMISS_KEY = 'aira:messagesDismissed';
const live = new Map<string, AppMessage>();

const dismissed = (): Record<string, boolean> => {
  try { return JSON.parse(localStorage.getItem(DISMISS_KEY) || '{}') || {}; } catch (e) { return {}; }
};
const persistDismiss = (id: string) => {
  try { const d = dismissed(); d[id] = true; localStorage.setItem(DISMISS_KEY, JSON.stringify(d)); } catch (e) { }
};
export const isDismissed = (id: string) => !!dismissed()[id];

/** Show a message. Ignored if it has been dismissed before. */
export function registerMessage(m: AppMessage) {
  if (isDismissed(m.id)) return false;
  live.set(m.id, m);
  renderAppMessages();
  return true;
}
export function removeMessage(id: string) { live.delete(id); renderAppMessages(); }
export function dismissMessage(id: string) { persistDismiss(id); live.delete(id); renderAppMessages(); }
export const activeMessages = () => [...live.values()];

export function renderAppMessages() {
  if (typeof document === 'undefined') return;
  const host = document.getElementById('appBar');
  if (!host) return;
  host.innerHTML = '';
  for (const m of live.values()) {
    const box = el('div', 'app-msg' + (m.kind ? ' ' + m.kind : ''), null);
    box.setAttribute('data-msg', m.id);
    box.innerHTML =
      '<div class="am-main"><div class="am-title">' + esc(m.title) + '</div>' +
      '<div class="am-body">' + esc(m.body) + '</div>' +
      (m.detail ? '<div class="am-detail" hidden>' + esc(m.detail) + '</div>' : '') +
      '<div class="am-acts"></div></div>';

    const acts = box.querySelector('.am-acts') as HTMLElement;
    if (m.detail) {
      const more = el('button', 'btn ghost', t('msg.showMore'));
      more.type = 'button';
      more.onclick = () => {
        const d = box.querySelector('.am-detail') as HTMLElement;
        const open = d.hidden;
        d.hidden = !open;
        more.textContent = open ? t('msg.showLess') : t('msg.showMore');
      };
      acts.appendChild(more);
    }
    for (const a of (m.actions || [])) {
      const b = el('button', 'btn', a.label);
      b.type = 'button';
      b.onclick = () => a.run();
      acts.appendChild(b);
    }
    const x = el('button', 'am-x', '×');
    x.type = 'button';
    x.setAttribute('aria-label', t('msg.dismiss'));
    x.title = t('msg.dismiss');
    x.onclick = () => dismissMessage(m.id);
    box.appendChild(x);
    host.appendChild(box);
  }
}

/* ---------------- the first-visit offers ----------------
   Dismissible, never blocking, and gone for good once closed — the same shape as the
   update and install messages, deliberately. */
export function firstVisitOffers() {
  /* The tour is OFFERED here, as a banner — never auto-started and never an assistant message.
     Opening the app is not a reason to take it over; tapping this is. */
  registerMessage({
    id: 'offer-tour',
    kind: 'info',
    title: t('offer.tourTitle'),
    body: t('offer.tourBody'),
    detail: t('offer.tourDetail'),
    actions: [{ label: t('offer.tourGo'), run: () => { import('../ui/tour.js').then(m => m.startTour()); dismissMessage('offer-tour'); } }],
  });
  registerMessage({
    id: 'offer-components',
    kind: 'info',
    title: t('offer.componentsTitle'),
    body: t('offer.componentsBody'),
    detail: t('offer.componentsDetail'),
    actions: [{ label: t('offer.componentsGo'), run: () => { import('../ui/settings.js').then(m => m.openSettings('components')); dismissMessage('offer-components'); } }],
  });
  registerMessage({
    id: 'offer-password',
    kind: 'info',
    title: t('offer.passwordTitle'),
    body: t('offer.passwordBody'),
    detail: t('offer.passwordDetail'),
    actions: [{ label: t('offer.passwordGo'), run: () => { import('../ui/settings.js').then(m => m.openSettings('account')); dismissMessage('offer-password'); } }],
  });
}

/** Test/again helper: forget every dismissal. */
export function resetMessages() {
  try { localStorage.removeItem(DISMISS_KEY); } catch (e) { }
  renderAppMessages();
}
