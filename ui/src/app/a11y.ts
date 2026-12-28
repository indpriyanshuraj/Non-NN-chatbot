// aira · src/app/a11y.ts
// The accessibility preferences that need only CSS and a few attributes.
//
// These are CORE — basic CSS and JS, applied the way the theme is, but they need
// far less customisation than a palette does. The accessibility COMPONENT adds the
// deeper options (screen-reader behaviour and other assistive technologies); this
// file is the part that must work whether or not anything is installed.
//
// Everything here is expressed as an attribute on <html>, so the CSS does the work
// and there is no per-render cost.
//
// The OS-level preferences are honoured by the stylesheet itself, which means they
// are respected BEFORE first paint — no script has to run for reduced motion or
// stronger contrast to take effect. The attributes below exist for the explicit
// choices, which have to win over the OS in the directions the user asked for.

import { save, state } from '../state.js';

export type MotionPref = 'auto' | 'reduced' | 'off' | 'more';
export type LinkPref = 'accent' | 'underline';
export type ContrastPref = 'auto' | 'more';
/* Colour-vision deficiency. This does NOT filter the whole interface — a full-document
   filter is expensive and fights a custom palette. It remaps the colours that carry
   MEANING (success / warning / danger), which are the ones a red-green or blue-yellow
   deficiency actually costs you. */
export type VisionPref = 'none' | 'deuteranopia' | 'protanopia' | 'tritanopia' | 'achromatopsia';
/* Making links and buttons stand out by something other than colour alone. */
export type EmphasisPref = 'none' | 'bold' | 'highlight';

export type A11yPrefs = {
  motion: MotionPref; links: LinkPref; contrast: ContrastPref;
  vision: VisionPref; emphasis: EmphasisPref;
};

const DEFAULTS: A11yPrefs = { motion: 'auto', links: 'accent', contrast: 'auto', vision: 'none', emphasis: 'none' };

export const a11yPrefs = (): A11yPrefs => ({ ...DEFAULTS, ...(((state && state.settings && (state.settings as any).a11y) || {})) });

export function setA11yPrefs(patch: Partial<A11yPrefs>) {
  const s: any = state.settings;
  s.a11y = { ...a11yPrefs(), ...patch };
  applyA11y();
  save();
  return a11yPrefs();
}

/** Write the preferences onto <html> so the CSS can act on them. */
export function applyA11y() {
  if (typeof document === 'undefined') return;
  const p = a11yPrefs();
  const root = document.documentElement;
  if (!root || typeof root.setAttribute !== 'function') return;
  root.setAttribute('data-motion', p.motion);
  root.setAttribute('data-links', p.links);
  root.setAttribute('data-contrast', p.contrast);
  root.setAttribute('data-vision', p.vision);
  root.setAttribute('data-emphasis', p.emphasis);
}

/* ---------------- the OS ---------------- */

const mq = (q: string) => {
  try { return typeof matchMedia === 'function' ? matchMedia(q).matches : false; } catch (e) { return false; }
};

/** What the operating system is asking for. Read live — the user can change it. */
export const osPrefs = () => ({
  reducedMotion: mq('(prefers-reduced-motion: reduce)'),
  prefersContrast: mq('(prefers-contrast: more)'),
  forcedColors: mq('(forced-colors: active)'),
});

/**
 * Whether animation should run at all. `auto` follows the OS; the explicit
 * settings override it in both directions — except that "more animated" must still
 * lose to an OS-level reduce, which is why this returns false for `auto` + reduced.
 */
export function motionAllowed(): boolean {
  const p = a11yPrefs();
  if (p.motion === 'off' || p.motion === 'reduced') return false;
  return !osPrefs().reducedMotion;
}

/* ---------------- the report ----------------
   A plain description of what is actually being applied, and where each setting came
   from — the OS, or an explicit choice. "It is on" is not useful to someone trying to
   work out why the app looks the way it does; "on, because you chose it" is. */

export type ReportLine = { setting: string; value: string; source: 'os' | 'you' | 'off' };

export function a11yReport(): ReportLine[] {
  const p = a11yPrefs();
  const os = osPrefs();
  const out: ReportLine[] = [];

  out.push(p.motion === 'auto'
    ? { setting: 'Motion', value: os.reducedMotion ? 'reduced (system)' : 'full', source: 'os' }
    : { setting: 'Motion', value: p.motion === 'off' ? 'off' : p.motion === 'reduced' ? 'reduced' : 'more animated', source: 'you' });

  out.push(p.contrast === 'auto'
    ? { setting: 'Contrast', value: os.prefersContrast ? 'stronger (system)' : 'normal', source: 'os' }
    : { setting: 'Contrast', value: 'stronger', source: 'you' });

  out.push({ setting: 'Links and buttons', value: p.links === 'underline' ? 'underlined' : 'accent colour', source: 'you' });
  if (p.emphasis !== 'none') out.push({ setting: 'Emphasis', value: p.emphasis, source: 'you' });
  out.push({ setting: 'Colour vision', value: p.vision === 'none' ? 'default palette' : p.vision, source: p.vision === 'none' ? 'off' : 'you' });

  if (os.forcedColors) out.push({ setting: 'Forced colours', value: 'your system palette, overriding the theme', source: 'os' });
  return out;
}
