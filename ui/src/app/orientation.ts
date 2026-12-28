// aira · src/app/orientation.ts
// Orientation, as a preference the CSS can act on.
//
// The manifest hint can be ignored by the OS (and is, often), so the manifest declaring
// `any` is only half the story. The real work is here: an attribute on <html> that the
// stylesheet turns into an actual layout, with `auto` following the device's own
// orientation — and the sensor, via the media query, which is what makes it respond to a
// rotation rather than only to how the device was held when it loaded.

import { save, state } from '../state.js';

export type OrientationPref = 'auto' | 'portrait' | 'landscape';

export const orientationPref = (): OrientationPref => {
  const v = state && state.settings && (state.settings as any).orientation;
  return (v === 'portrait' || v === 'landscape') ? v : 'auto';
};

export function setOrientationPref(v: OrientationPref) {
  const s: any = state.settings;
  s.orientation = (v === 'portrait' || v === 'landscape') ? v : 'auto';
  applyOrientation();
  save();
}

/** What the device is actually in, whatever the preference says. */
export const deviceLandscape = () => {
  try { return typeof matchMedia === 'function' ? matchMedia('(orientation: landscape)').matches : false; } catch (e) { return false; }
};

/** The orientation the layout is really using. */
export function effectiveOrientation(): 'portrait' | 'landscape' {
  const p = orientationPref();
  if (p === 'portrait' || p === 'landscape') return p;
  return deviceLandscape() ? 'landscape' : 'portrait';
}

export function applyOrientation() {
  if (typeof document === 'undefined') return;
  const root = document.documentElement;
  if (!root || typeof root.setAttribute !== 'function') return;
  root.setAttribute('data-orientation', orientationPref());
}

/** Follow the sensor: `auto` must react to a rotation, not only to the first reading. */
export function watchOrientation() {
  try {
    if (typeof matchMedia !== 'function') return;
    const mq = matchMedia('(orientation: landscape)');
    const onChange = () => { if (orientationPref() === 'auto') applyOrientation(); };
    if (mq.addEventListener) mq.addEventListener('change', onChange);
    else if (mq.addListener) mq.addListener(onChange);
  } catch (e) { }
}
