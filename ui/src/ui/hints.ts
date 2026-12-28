// aira · src/ui/hints.ts
// Non-blocking hover / long-press hints.
// Any element carrying a `data-hint` attribute gets a hint after a short
// hover-intent delay (desktop) or a long press (touch). The hint renders in a
// pointer-events:none portal layer, flips to stay inside the viewport, and
// scrolls internally when the text is long. Nothing is ever blocked.

import { el, esc } from '../lib/utils.js';

let layer = null;
let timer = null;
let cur = null;

function ensureLayer() {
  if (layer && layer.isConnected) return layer;
  layer = el('div', 'hint-layer');
  layer.id = 'hintLayer';
  document.body.appendChild(layer);
  return layer;
}

export function hideHints() {
  if (timer) { clearTimeout(timer); timer = null; }
  cur = null;
  if (layer) { layer.innerHTML = ''; layer.classList.remove('show'); }
}

function place(target, pop) {
  const r = target.getBoundingClientRect();
  const pr = pop.getBoundingClientRect();
  const gap = 8, pad = 8;
  let left = r.left + r.width / 2 - pr.width / 2;
  left = Math.max(pad, Math.min(left, innerWidth - pr.width - pad));
  let top = r.top - pr.height - gap;
  if (top < pad) top = r.bottom + gap;                       // flip below when there is no room above
  if (top + pr.height > innerHeight - pad) top = Math.max(pad, innerHeight - pr.height - pad);
  pop.style.left = Math.round(left) + 'px';
  pop.style.top = Math.round(top) + 'px';
}

function show(target) {
  const text = target.getAttribute('data-hint');
  if (!text) return;
  const l = ensureLayer();
  l.innerHTML = '<div class="hint-pop">' + esc(text) + '</div>';
  l.classList.add('show');
  cur = target;
  place(target, l.firstChild);
}

export function initHints() {
  const HOVER_MS = 600, TOUCH_MS = 500;
  const closest = e => (e.target && e.target.closest) ? e.target.closest('[data-hint]') : null;

  document.addEventListener('pointerover', e => {
    if (e.pointerType === 'touch') return;
    const t = closest(e);
    if (!t) return;
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => show(t), HOVER_MS);
  });
  document.addEventListener('pointerout', e => {
    const t = closest(e);
    if (!t) return;
    if (cur === t) hideHints();
    else if (timer) { clearTimeout(timer); timer = null; }
  });

  // tapping elsewhere dismisses a touch hint (capture, before the press timer)
  document.addEventListener('touchstart', e => { const t = closest(e); if (cur && cur !== t) hideHints(); }, { passive: true, capture: true });

  let lt = null;
  document.addEventListener('touchstart', e => {
    const t = closest(e);
    if (!t) return;
    lt = setTimeout(() => show(t), TOUCH_MS);
  }, { passive: true });
  const stopLt = () => { if (lt) { clearTimeout(lt); lt = null; } };
  document.addEventListener('touchend', stopLt, { passive: true });
  document.addEventListener('touchmove', stopLt, { passive: true });
  document.addEventListener('touchcancel', stopLt, { passive: true });

  // mouse: any press dismisses (pointerout would too, this is just snappier)
  document.addEventListener('pointerdown', e => { if (e.pointerType !== 'touch') hideHints(); });
  document.addEventListener('scroll', hideHints, true);
  document.addEventListener('keydown', e => { if (e.key === 'Escape') hideHints(); });
  window.addEventListener('resize', hideHints);
  window.addEventListener('blur', hideHints);
}
