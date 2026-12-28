// aira · src/ui/a11y-component.ts
// The accessibility COMPONENT — what a screen reader needs that plain CSS cannot do.
//
// The core preferences (General → Accessibility) are CSS and attributes and work with
// nothing installed. This is the optional part: it is installed from Components, and it
// is the only thing in the app that speaks to assistive technology on your behalf.
//
// THE ONE THING THAT MATTERS HERE: the message list is torn down and rebuilt on every
// render (that is what keeps rendering simple and correct). So putting `aria-live` on
// the list would make a screen reader read the ENTIRE conversation aloud every time
// anything re-rendered — on every keystroke that triggers a render, every theme change,
// every branch switch. That is worse than silence.
//
// So the list is given `aria-live="off"` explicitly, and announcements go through a
// SEPARATE, visually-hidden region that we write a short summary into. One sentence per
// real event, and nothing on a re-render.

import { isAppInstalled } from '../plugins/manager.js';
import { t } from '../app/i18n.js';

export const a11yComponentActive = () => { try { return isAppInstalled('a11y-pack'); } catch (e) { return false; } };

const LIVE_ID = 'a11yLive';

/** The dedicated live region. Created once, never inside the rebuilt message list. */
function liveRegion(): HTMLElement | null {
  if (typeof document === 'undefined' || !document.body) return null;
  let el = document.getElementById(LIVE_ID);
  if (!el) {
    el = document.createElement('div');
    el.id = LIVE_ID;
    el.className = 'sr-only';
    el.setAttribute('role', 'status');
    el.setAttribute('aria-live', 'polite');
    el.setAttribute('aria-atomic', 'true');
    document.body.appendChild(el);
  }
  return el;
}

/** Say something, once. `urgent` switches the region to assertive for errors. */
export function announce(text: string, urgent = false) {
  if (!a11yComponentActive()) return;
  const el = liveRegion();
  if (!el) return;
  el.setAttribute('aria-live', urgent ? 'assertive' : 'polite');
  el.textContent = '';
  // a tick later, so a repeated identical message is still announced
  setTimeout(() => { el.textContent = String(text).slice(0, 400); }, 30);
}

/** Roles and labels for the conversation. Called after each render. */
export function applyA11yComponent() {
  if (typeof document === 'undefined') return;
  const on = a11yComponentActive();
  /* The live region is created as soon as the component is applied — not lazily on the
     first announcement, or the very first reply of a session would have nowhere to go. */
  if (on) liveRegion();
  else { const dead = document.getElementById(LIVE_ID); if (dead) dead.remove(); }
  const list = document.getElementById('msgList');
  if (list) {
    if (on) {
      list.setAttribute('role', 'log');
      /* Explicitly OFF: the list is rebuilt every render, so a live region here would
         re-read the whole conversation each time. Announcements go through #a11yLive. */
      list.setAttribute('aria-live', 'off');
      list.setAttribute('aria-label', t('a11yComp.conversation'));
      for (const m of Array.from(list.querySelectorAll('.msg')) as HTMLElement[]) {
        const role = m.classList.contains('user') ? t('a11yComp.you') : m.classList.contains('tool') ? t('a11yComp.tool') : t('a11yComp.aira');
        const time = m.querySelector('.meta') ? (m.querySelector('.meta') as HTMLElement).textContent : '';
        m.setAttribute('role', 'article');
        m.setAttribute('aria-label', role + (time ? ', ' + time : ''));
      }
    } else {
      list.removeAttribute('role'); list.removeAttribute('aria-live'); list.removeAttribute('aria-label');
      for (const m of Array.from(list.querySelectorAll('.msg')) as HTMLElement[]) {
        m.removeAttribute('role'); m.removeAttribute('aria-label');
      }
    }
  }
  const chats = document.getElementById('chatList');
  if (chats) {
    if (on) { chats.setAttribute('role', 'list'); chats.setAttribute('aria-label', t('a11yComp.chats')); }
    else { chats.removeAttribute('role'); chats.removeAttribute('aria-label'); }
  }
}

/* A reply is announced as a sentence, not as markdown. Kept local rather than imported
   from the speech module: voice.ts imports render.ts, which imports echo.ts, which would
   make this a cycle for the sake of one regex. */
export function plainForAnnounce(md: string): string {
  return String(md || '')
    .replace(/```[\s\S]*?```/g, ' code block ')
    .replace(/`([^`]*)`/g, '$1')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, ' image ')
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/^\s*#{1,6}\s*/gm, '')
    .replace(/[*_~>]/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}

/** The label a message is announced with — used by the tests and the report. */
export const messageLabel = (role: 'user' | 'bot' | 'tool') =>
  role === 'user' ? t('a11yComp.you') : role === 'tool' ? t('a11yComp.tool') : t('a11yComp.aira');

/** What the component is actually applying — shown in Components. */
export function a11yComponentReport(): { what: string; detail: string }[] {
  return [
    { what: t('a11yComp.rLive'), detail: t('a11yComp.rLiveDetail') },
    { what: t('a11yComp.rRoles'), detail: t('a11yComp.rRolesDetail') },
    { what: t('a11yComp.rFocus'), detail: t('a11yComp.rFocusDetail') },
    { what: t('a11yComp.rQuiet'), detail: t('a11yComp.rQuietDetail') },
  ];
}

/** Focus stays where the person put it; after a send it belongs in the composer. */
export function keepFocusInComposer() {
  if (!a11yComponentActive()) return;
  try {
    const i = document.getElementById('input') as HTMLTextAreaElement | null;
    if (i && document.activeElement !== i) i.focus({ preventScroll: true });
  } catch (e) { }
}
