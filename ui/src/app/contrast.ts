// aira · src/app/contrast.ts
// WCAG contrast, applied to the pairs that actually appear together.
//
// A palette is not a bag of colours; it is a set of RELATIONSHIPS. `--text` only
// means anything against `--surface`, `--accent-text` only against `--accent`. So
// the guard checks pairs, not colours in isolation — a dark grey and a light grey
// are both fine until you put one on the other.
//
// The arithmetic is the WCAG 2.x relative-luminance formula. It is not a
// perception model; it is a floor that catches "this is unreadable", which is the
// only thing a save-time guard should ever block on.

export type Problem = { pair: string; ratio: number; need: number; detail: string };

/** #rgb / #rrggbb → [r,g,b] 0-255, or null if it is not a colour we can read. */
export function parseHex(c: string): [number, number, number] | null {
  if (typeof c !== 'string') return null;
  let s = c.trim().toLowerCase();
  if (!s.startsWith('#')) return null;
  s = s.slice(1);
  if (s.length === 3) s = s[0] + s[0] + s[1] + s[1] + s[2] + s[2];
  if (s.length !== 6 || !/^[0-9a-f]{6}$/.test(s)) return null;
  return [parseInt(s.slice(0, 2), 16), parseInt(s.slice(2, 4), 16), parseInt(s.slice(4, 6), 16)];
}

const chan = (v: number) => { const c = v / 255; return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4); };

/** WCAG relative luminance, 0 (black) to 1 (white). */
export function luminance(hex: string): number | null {
  const rgb = parseHex(hex);
  if (!rgb) return null;
  return 0.2126 * chan(rgb[0]) + 0.7152 * chan(rgb[1]) + 0.0722 * chan(rgb[2]);
}

/** Contrast ratio, 1 (identical) to 21 (black on white). Null if either is unreadable. */
export function ratio(a: string, b: string): number | null {
  const la = luminance(a), lb = luminance(b);
  if (la == null || lb == null) return null;
  const hi = Math.max(la, lb), lo = Math.min(la, lb);
  return (hi + 0.05) / (lo + 0.05);
}

/* The pairs that actually co-occur in this interface. `critical` is the line
   between "this cannot ship" and "this is worth a word": a body-text pair below
   4.5 is unreadable and BLOCKS; everything else warns and is the author's call,
   because low-contrast accent-on-accent is a legitimate stylistic choice. */
export const PAIRS: { a: string; b: string; label: string; need: number; critical: boolean }[] = [
  { a: '--text', b: '--surface', label: 'Body text on surface', need: 4.5, critical: true },
  { a: '--text', b: '--bg', label: 'Body text on background', need: 4.5, critical: true },
  { a: '--dim', b: '--surface', label: 'Secondary text on surface', need: 4.5, critical: false },
  { a: '--dim', b: '--bg', label: 'Secondary text on background', need: 4.5, critical: false },
  /* --accent-text is accent-COLOURED text on a dark surface (links, icons,
     labels) — not a label for the accent button, which is white-on-accent. */
  { a: '--accent-text', b: '--surface', label: 'Links and accent labels on surface', need: 4.5, critical: false },
  { a: '--accent-text', b: '--bg', label: 'Links and accent labels on background', need: 4.5, critical: false },
  /* .btn.primary is white on --accent, and a UI component owes 3:1 (WCAG 1.4.11). */
  { a: '#ffffff', b: '--accent', label: 'Button label on the accent', need: 3, critical: false },
  { a: '--faint', b: '--bg', label: 'Faint text (icons, captions)', need: 2, critical: false },
  { a: '--border', b: '--bg', label: 'Border against background', need: 1.4, critical: false },
];

/** Grade a palette. `blocking` must stop a save; `warnings` are shown and allowed. */
export function checkTheme(vars: Record<string, string>): { blocking: Problem[]; warnings: Problem[]; unreadable: string[] } {
  const blocking: Problem[] = [], warnings: Problem[] = [], unreadable: string[] = [];
  for (const k of Object.keys(vars)) if (vars[k] && parseHex(vars[k]) == null && !unreadable.includes(k)) unreadable.push(k);
  for (const p of PAIRS) {
    const r = ratio(vars[p.a], vars[p.b]);
    if (r == null) continue;                       // already reported as unreadable
    if (r + 1e-9 < p.need) {
      const problem = { pair: p.label, ratio: Math.round(r * 100) / 100, need: p.need, detail: p.a + ' on ' + p.b };
      (p.critical ? blocking : warnings).push(problem);
    }
  }
  return { blocking, warnings, unreadable };
}

/** A one-line verdict, for the UI. */
export function verdict(vars: Record<string, string>): { ok: boolean; level: 'pass' | 'warn' | 'fail'; blocking: Problem[]; warnings: Problem[] } {
  const c = checkTheme(vars);
  return { ok: c.blocking.length === 0, level: c.blocking.length ? 'fail' : c.warnings.length ? 'warn' : 'pass', blocking: c.blocking, warnings: c.warnings };
}
