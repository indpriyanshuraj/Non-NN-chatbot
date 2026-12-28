// aira · src/app/shortcuts.ts
// Keyboard shortcuts, as a registry rather than scattered listeners.
//
// Two rules, both of which the app was quietly breaking:
//   1. a binding belongs to a COMMAND, so rebinding one thing cannot silently change
//      another, and a clash can be detected instead of guessed at;
//   2. every command also has a CLICKABLE path. A shortcut with no visible route is
//      invisible on a phone, which is where "the keyword attached to the button" matters.

import { save, state } from '../state.js';

export type Command = {
  id: string;
  label: string;
  hint?: string;
  /** The default binding, as a spec string: 'mod+k', 'shift+/', 'Escape'. */
  def: string;
  run: () => void;
};

/* The commands the app exposes. `mod` means Ctrl on Windows/Linux and ⌘ on a Mac. */
export const COMMANDS: Command[] = [];

/** Registered by the app at boot, so this module needs no UI imports of its own. */
export function registerCommands(cmds: Command[]) {
  COMMANDS.length = 0;
  for (const c of cmds) COMMANDS.push(c);
}

/* ---------------- binding specs ----------------
   A spec is lowercase, `mod` + the key, e.g. 'mod+k'. Keeping it a string means it can be
   stored, shown, and compared without inventing a keyboard-event serialiser everywhere. */
export const isMac = () => { try { return /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent || ''); } catch (e) { return false; } };

export function specFromEvent(e: KeyboardEvent): string | null {
  const k = e.key;
  if (!k || k === 'Shift' || k === 'Control' || k === 'Alt' || k === 'Meta') return null;
  const parts: string[] = [];
  if (e.ctrlKey || e.metaKey) parts.push('mod');
  if (e.altKey) parts.push('alt');
  if (e.shiftKey && k.length > 1) parts.push('shift');
  let key = k.toLowerCase();
  if (key === ' ') key = 'space';
  if (e.shiftKey && k.length === 1) key = k;             // keep the shifted symbol
  parts.push(key);
  return parts.join('+');
}

/** 'mod+k' → '⌘K' on a Mac, 'Ctrl+K' elsewhere. */
export function prettySpec(spec: string): string {
  const mac = isMac();
  return String(spec || '').split('+').map(p => {
    if (p === 'mod') return mac ? '⌘' : 'Ctrl';
    if (p === 'alt') return mac ? '⌥' : 'Alt';
    if (p === 'shift') return mac ? '⇧' : 'Shift';
    if (p === 'space') return 'Space';
    if (p === 'escape') return 'Esc';
    return p.length === 1 ? p.toUpperCase() : p[0].toUpperCase() + p.slice(1);
  }).join(mac ? '' : '+');
}

/* ---------------- the store ---------------- */

const store = (): Record<string, string> => {
  const s: any = state && state.settings;
  if (!s) return {};
  if (!s.shortcuts || typeof s.shortcuts !== 'object') s.shortcuts = {};
  return s.shortcuts;
};

export const bindingFor = (id: string): string => {
  const c = COMMANDS.find(x => x.id === id);
  const v = store()[id];
  return typeof v === 'string' && v ? v : (c ? c.def : '');
};

/** Which OTHER command already uses this spec, if any. */
export const conflictFor = (id: string, spec: string): Command | null => {
  const s = (spec || '').toLowerCase();
  if (!s) return null;
  return COMMANDS.find(c => c.id !== id && bindingFor(c.id).toLowerCase() === s) || null;
};

export type SetResult = { ok: boolean; conflict?: Command };
export function setBinding(id: string, spec: string): SetResult {
  if (!COMMANDS.find(c => c.id === id)) return { ok: false };
  const clash = conflictFor(id, spec);
  if (clash) return { ok: false, conflict: clash };      // never silently steal a binding
  store()[id] = spec;
  save();
  return { ok: true };
}
export function clearBinding(id: string) { delete store()[id]; save(); }
export function resetBindings() { const s: any = state.settings; s.shortcuts = {}; save(); }

/* ---------------- dispatch ---------------- */

/** Run the command a keyboard event maps to, if any. Returns whether it did. */
export function handleShortcut(e: KeyboardEvent): boolean {
  if (e.defaultPrevented) return false;
  const spec = specFromEvent(e);
  if (!spec) return false;
  const cmd = COMMANDS.find(c => bindingFor(c.id).toLowerCase() === spec.toLowerCase());
  if (!cmd) return false;
  e.preventDefault();
  cmd.run();
  return true;
}

/** The same command, reachable by click — which is what makes it usable on a phone. */
export function runCommand(id: string): boolean {
  const c = COMMANDS.find(x => x.id === id);
  if (!c) return false;
  c.run();
  return true;
}
