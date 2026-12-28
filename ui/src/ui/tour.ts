// aira · src/ui/tour.ts
// The guided tour — a self-contained module with its own DOM layer.
//
// It is separate on purpose. The tour's job is to take OVER the app for a moment, and the
// previous version lived inside the onboarding file and could not: the user could click
// into any state the tour did not expect, the Settings panel a step opened was never
// closed, and the highlight was measured before layout had settled so it landed in the
// wrong place. Those were not three bugs, they were one missing thing — ownership.
//
// So this module owns:
//   * a layer of its own (nothing else is added to it),
//   * what is INTERACTIVE while a step runs (everything but the target is inert),
//   * any panel a step needs open, closing it again on the way out,
//   * WHEN it measures (after layout settles, and again on resize/scroll/rotate).
//
// It is lazy-loadable: nothing here runs until startTour() is called.

import { el, esc } from '../lib/utils.js';

export type TourStep = {
  target: string | null;      // CSS selector to spotlight, or null for a centred step
  title: string;
  /* A string, or a function resolved at draw time — so a step can name a shortcut only
     when the device actually has a keyboard. */
  body: string | (() => string);
  requireClick?: boolean;     // the user must use the highlighted control to advance
  pad?: number;
  /* A step that would demand a gesture the layout does not have is SKIPPED, not faked:
     the menu step on a desktop where the sidebar is already open, for instance. */
  skipIf?: () => boolean;
  /* A panel this step needs. The tour opens it on entry and UNDOES it on the way out —
     which is what stops a step from leaving Settings open over the next one. */
  open?: { do: () => void; undo: () => void };
};

/* Five steps. Profile, workspace and the answer trace are REFERENCE material — they belong in
   Help, not in a first walk. The old eight-step version taught the app; this one gets out of
   the way. */
export const STEPS: TourStep[] = [
  { target: '#btnMenu', title: 'Your menu',
    body: 'Profiles, chats, **Help** and Settings are all behind here. **Open it** to continue.',
    requireClick: true, pad: 6, skipIf: () => sidebarVisible(),
    open: { do: () => click('#btnMenu'), undo: () => closeMenu() } },

  { target: '#btnNewChat', title: 'Start a chat',
    body: 'New chats appear here, and name themselves from your first message.' },

  { target: '.theme-grid', title: 'Make it yours',
    body: 'Pick a palette here. A theme is **colours only** — motion and contrast live under Accessibility.',
    open: { do: () => openSettings('appearance'), undo: () => closeSettings() } },

  { target: '#input', title: 'Now say something',
    body: 'Type anything and press Enter — try “what is 12 × (3+4)”. Sending is optional, so you can move on without it.' },

  { target: '#btnPalette', title: 'One shortcut to remember',
    body: () => 'The command palette — jump to a chat, run a tool, or open a panel.' +
      (hasKeyboard() ? ' **Ctrl/⌘ + K** opens it anywhere.' : ' Tap the search button to open it.') },
];

/* Is the sidebar already on screen? On a desktop and in forced landscape it is permanent, so
   the menu step has nothing to teach and is skipped. A drawer parked off-screen (a phone) is
   not visible. In a DOM without layout every rect is 0×0, which reads as not visible — the
   step then runs, which is what the tests expect. */
function sidebarVisible(): boolean {
  const s = document.querySelector('#sidebar') as HTMLElement | null;
  if (!s) return false;
  try {
    const cs = getComputedStyle(s);
    if (cs.display === 'none' || cs.visibility === 'hidden') return false;
    const r = s.getBoundingClientRect();
    return r.width > 0 && r.left >= -1;
  } catch (e) { return false; }
}

/* A coarse pointer means a touch device: name the keyboard shortcut only where there is one. */
function hasKeyboard(): boolean {
  try { return !matchMedia('(pointer: coarse)').matches; } catch (e) { return true; }
}

let layer: HTMLElement | null = null;
let idx = 0;
let inerted: Element[] = [];
let currentOpen: TourStep['open'] | null = null;
let clickCleanup: (() => void) | null = null;
let rafId = 0;
/* A "do it" step's completed-ness must survive a re-measure. draw() rebuilds the card,
   so without this the unlocked Next would be re-created disabled every time the tour
   re-measured — which is exactly when a step is most likely to be mid-use. */
let stepDone = false;
let skips = 0;                                  // guards against a loop of invisible targets
let keyHandler: ((e: KeyboardEvent) => void) | null = null;

export const tourActive = () => !!layer;

/* ---------------- the app's own verbs, reached the same way a user would ---------------- */
const click = (sel: string) => { const n = document.querySelector(sel) as HTMLElement | null; if (n) n.click(); };
function closeMenu() { try { const m = document.querySelector('#menu') as HTMLElement | null; if (m) m.style.display = 'none'; } catch (e) { } }
function openSettings(sec = 'plugins') { try { import('./settings.js').then(m => m.openSettings(sec as any)); } catch (e) { } }
function closeSettings() { try { import('./settings.js').then(m => m.closeSettings()); } catch (e) { } }

/* ---------------- isolation ----------------
   `inert` on the whole app would make the target inert too. So walk from the target up to
   <body> and mark every SIBLING along the way — that leaves the target's ancestry live and
   everything else genuinely untouchable, which is what "cannot wander into a state the tour
   does not expect" means. */
function isTourLayer(n: Element) { return n === layer; }

function isolate(target: Element | null) {
  unisolate();
  const mark = (n: Element) => { if (!n.hasAttribute('inert')) { n.setAttribute('inert', ''); inerted.push(n); } };
  if (!target || !document.body.contains(target)) {
    for (const child of Array.from(document.body.children)) if (!isTourLayer(child)) mark(child);
    return;
  }
  let node: Element | null = target;
  while (node && node !== document.body) {
    const parent = node.parentElement;
    if (!parent) break;
    for (const sib of Array.from(parent.children)) {
      if (sib === node || isTourLayer(sib)) continue;
      mark(sib);
    }
    node = parent;
  }
}

function unisolate() {
  for (const n of inerted) { try { n.removeAttribute('inert'); } catch (e) { } }
  inerted = [];
}

/* ---------------- measuring, once layout has settled ---------------- */
const settle = () => new Promise<void>(resolve => {
  requestAnimationFrame(() => requestAnimationFrame(() => resolve()));
});

/** Is the target actually on screen?
    Ask about DISPLAY, not about the rect: a control hidden with `display:none` has no
    rect, but so does every element in a DOM without layout (the test environment), and
    treating that as "hidden" would skip the whole tour there. `checkVisibility` is the
    precise answer where it exists. */
function visible(sel: string): boolean {
  const t = document.querySelector(sel) as HTMLElement | null;
  if (!t) return false;
  try { if (typeof (t as any).checkVisibility === 'function') return (t as any).checkVisibility(); } catch (e) { }
  try {
    const cs = getComputedStyle(t);
    if (cs.display === 'none' || cs.visibility === 'hidden') return false;
  } catch (e) { }
  return true;
}

function rectOf(sel: string | null): DOMRect | null {
  if (!sel) return null;
  const t = document.querySelector(sel) as HTMLElement | null;
  if (!t) return null;
  const r = t.getBoundingClientRect();
  if (r.width === 0 && r.height === 0) return null;
  return r;
}

/* ---------------- the tour ---------------- */

export function startTour(from = 0) {
  if (layer) return;
  idx = from;
  layer = el('div', 'tour', null);
  layer.setAttribute('data-tour', '1');
  document.body.appendChild(layer);
  keyHandler = (e: KeyboardEvent) => {
    if (!layer) return;
    if (e.key === 'Escape') { e.preventDefault(); endTour(); }
    if (e.key === 'ArrowRight' || e.key === 'Enter') { e.preventDefault(); nextStep(); }
  };
  document.addEventListener('keydown', keyHandler);
  window.addEventListener('resize', schedule);
  window.addEventListener('orientationchange', schedule);
  document.addEventListener('scroll', schedule, true);
  showStep();
}

export function endTour(skipped = true) {
  if (clickCleanup) { clickCleanup(); clickCleanup = null; }
  if (currentOpen) { try { currentOpen.undo(); } catch (e) { } currentOpen = null; }
  unisolate();
  if (keyHandler) { document.removeEventListener('keydown', keyHandler); keyHandler = null; }
  window.removeEventListener('resize', schedule);
  window.removeEventListener('orientationchange', schedule);
  document.removeEventListener('scroll', schedule, true);
  cancelAnimationFrame(rafId);
  if (layer) layer.remove();
  layer = null;
  if (skipped) toastLater();
}

let toastFn: ((m: string, k: string) => void) | null = null;
/** The caller can inject the toast, so this module needs no UI imports beyond el/esc. */
export const setTourToast = (fn: (m: string, k: string) => void) => { toastFn = fn; };
const toastLater = () => { if (toastFn) toastFn('Tour closed — reopen it any time from the menu', 'ok'); };

/** Re-measure and redraw without re-running the step's side effects. */
function schedule() {
  cancelAnimationFrame(rafId);
  rafId = requestAnimationFrame(() => draw());
}

async function showStep() {
  if (!layer) return;
  if (clickCleanup) { clickCleanup(); clickCleanup = null; }
  const s = STEPS[idx];
  if (!s) { endTour(false); if (toastFn) toastFn('That’s the tour — enjoy Aira', 'ok'); return; }
  stepDone = false;

  /* 1. Take over the panels this step needs, and give back the last one's. */
  if (s.open !== currentOpen) {
    if (currentOpen) { try { currentOpen.undo(); } catch (e) { } }
    currentOpen = s.open || null;
    if (currentOpen) { try { currentOpen.do(); } catch (e) { } }
  }

  /* 2. Let layout settle BEFORE measuring. Measuring early is why the highlight landed
        in the wrong place: the panel had not finished laying out. */
  await settle();
  if (!layer || STEPS[idx] !== s) return;      // a step change happened while we waited

  /* 3. A step whose target is not on screen — the drawer button on a desktop, say — has
        nothing to spotlight, and a ring around nothing is precisely the "wrong
        highlighting" this module exists to fix. Skip it rather than draw a lie. */
  /* A step can declare itself irrelevant to this layout (the menu step on a desktop). That is
     a SKIP, and it is not the same as a missing target: the step is simply not for this device. */
  const irrelevant = !!s.skipIf && (() => { try { return s.skipIf!(); } catch (e) { return false; } })();
  if (irrelevant || (s.target && !visible(s.target) && skips < STEPS.length)) {
    skips++; idx++;
    if (idx >= STEPS.length) { endTour(false); if (toastFn) toastFn('That’s the tour — enjoy Aira', 'ok'); return; }
    return showStep();
  }
  skips = 0;
  draw();
}

function draw() {
  if (!layer) return;
  const s = STEPS[idx];
  if (!s) return;

  const pad = s.pad == null ? 8 : s.pad;
  const target = s.target ? (document.querySelector(s.target) as HTMLElement | null) : null;
  const r = rectOf(s.target);

  /* 3. Everything but the target (and the tour layer) becomes untouchable. */
  isolate(target);

  layer.innerHTML = '';
  layer.classList.toggle('spot', !!r);

  if (r) {
    const x = Math.max(0, r.left - pad), y = Math.max(0, r.top - pad);
    const w = r.width + pad * 2, h = r.height + pad * 2;
    const shade = el('div', 'tour-shade', null);
    shade.style.cssText = 'left:0;top:0;right:0;bottom:0;' +
      'clip-path:polygon(0 0,100% 0,100% 100%,0 100%,0 0,' +
      x + 'px ' + y + 'px,' + x + 'px ' + (y + h) + 'px,' +
      (x + w) + 'px ' + (y + h) + 'px,' + (x + w) + 'px ' + y + 'px,' + x + 'px ' + y + 'px)';
    layer.appendChild(shade);
    const ring = el('div', 'tour-ring', null);
    ring.style.cssText = 'left:' + x + 'px;top:' + y + 'px;width:' + w + 'px;height:' + h + 'px';
    layer.appendChild(ring);
  }

  const body = typeof s.body === 'function' ? s.body() : s.body;
  const card = el('div', 'tour-card', null);
  card.innerHTML =
    '<div class="tour-step">Step ' + (idx + 1) + ' of ' + STEPS.length + '</div>' +
    '<h4>' + esc(s.title) + '</h4>' +
    '<div class="tour-body">' + body.replace(/\*\*(.+?)\*\*/g, '<b>$1</b>') + '</div>' +
    (s.requireClick ? '<div class="tour-wait">' + (stepDone ? '✓ nice — press Next' : 'Use the highlighted control to continue') + '</div>' : '') +
    '<div class="tour-btns">' +
    '<button class="btn ghost" data-skip>Skip tour</button>' +
    (idx > 0 ? '<button class="btn ghost" data-back>Back</button>' : '') +
    '<button class="btn primary" data-next' + (s.requireClick && !stepDone ? ' disabled' : '') + '>' +
    (idx === STEPS.length - 1 ? 'Finish' : 'Next') + '</button>' +
    '</div>';

  /* place the card where it will not cover the target */
  const vh = window.innerHeight, vw = window.innerWidth;
  if (r) {
    const below = r.bottom + 16, above = r.top - 16;
    const estH = 210;
    if (below + estH < vh) card.style.top = below + 'px';
    else if (above - estH > 0) card.style.bottom = (vh - above) + 'px';
    else card.style.top = '50%';
    card.style.left = Math.max(12, Math.min(r.left, Math.max(12, vw - 360))) + 'px';
  } else {
    card.style.left = '50%'; card.style.top = '50%'; card.style.transform = 'translate(-50%,-50%)';
  }
  layer.appendChild(card);

  card.querySelector('[data-skip]')!.addEventListener('click', () => endTour(true));
  const back = card.querySelector('[data-back]');
  if (back) back.addEventListener('click', () => { idx = Math.max(0, idx - 1); showStep(); });
  const next = card.querySelector('[data-next]') as HTMLButtonElement;
  next.addEventListener('click', () => nextStep());

  /* a "do it" step: watch the target, then unlock Next */
  if (s.requireClick && target) {
    const on = () => {
      stepDone = true;
      next.disabled = false;
      const w = card.querySelector('.tour-wait');
      if (w) (w as HTMLElement).textContent = '✓ nice — press Next';
      /* the click may have opened a panel; let it lay out, then re-measure. The state
         above survives the redraw, so Next does not re-lock. */
      schedule();
    };
    target.addEventListener('click', on, { once: true });
    clickCleanup = () => target.removeEventListener('click', on);
  } else if (s.requireClick) {
    next.disabled = false;
  }
}

function nextStep() {
  idx++;
  if (idx >= STEPS.length) { endTour(false); if (toastFn) toastFn('That’s the tour — enjoy Aira', 'ok'); return; }
  showStep();
}
