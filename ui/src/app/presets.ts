// aira · src/app/presets.ts
// Preconfigured setups — the replacement for a "simple mode".
//
// A preset is data: which optional libraries are on, how the engine is tuned,
// draft behaviour, upload limits and how many tools are visible. Applying one
// is additive and reversible, and the first-run wizard offers them up front so
// nobody has to assemble a working configuration by hand.

import { APP_SHORT } from '../config.js';
import { BOT_DEFAULTS } from '../engine/analyze.js';
import { PLUGINS, setEnabled } from '../plugins/registry.js';
import { save, state } from '../state.js';
import { esc } from '../lib/utils.js';
import { openModal, toast } from '../ui/overlays.js';

export type PresetId = 'minimal' | 'balanced' | 'power' | 'research';

type PluginMap = Record<string, boolean>;

export type Preset = {
  id: PresetId;
  title: string;
  blurb: string;
  plugins: PluginMap;
  bot: Partial<typeof BOT_DEFAULTS>;
  keepDrafts: boolean;
  maxFileMB: number;
  toolsUnlockLevel: 0 | 1 | 2;
};

export const PRESETS: Preset[] = [
  {
    id: 'minimal', title: 'Minimal',
    blurb: 'Fewest moving parts. Markdown only; everything else uses the built-in fallbacks.',
    plugins: { markdown: true, sanitize: true, highlight: false, math: false, pos: false, speech: false },
    bot: { verbosity: 1, emoji: 0, creativity: 1, steps: false, deepPos: false },
    keepDrafts: false, maxFileMB: 5, toolsUnlockLevel: 0,
  },
  {
    id: 'balanced', title: 'Balanced',
    blurb: 'The everyday default — markdown, highlighting and voice on; engine libraries left to the fallbacks.',
    plugins: { markdown: true, sanitize: true, highlight: true, math: false, pos: false, speech: true },
    bot: { verbosity: 2, emoji: 1, creativity: 2, steps: true, deepPos: false },
    keepDrafts: false, maxFileMB: 10, toolsUnlockLevel: 1,
  },
  {
    id: 'power', title: 'Power',
    blurb: 'Everything on and every tool visible — including advanced crypto and larger uploads.',
    plugins: { markdown: true, sanitize: true, highlight: true, math: true, pos: true, speech: true },
    bot: { verbosity: 3, emoji: 2, creativity: 3, steps: true, deepPos: true },
    keepDrafts: true, maxFileMB: 50, toolsUnlockLevel: 2,
  },
  {
    id: 'research', title: 'Work / Research',
    blurb: 'Knowledge-heavy: maths and POS engines on, drafts kept, bigger files, all tools visible.',
    plugins: { markdown: true, sanitize: true, highlight: true, math: true, pos: true, speech: false },
    bot: { verbosity: 2, emoji: 0, creativity: 2, steps: true, deepPos: true },
    keepDrafts: true, maxFileMB: 25, toolsUnlockLevel: 2,
  },
];

export const presetById = (id: string) => PRESETS.find(p => p.id === id) || null;

export function applyPreset(id: PresetId) {
  const p = presetById(id);
  if (!p || !state) return null;
  const s: any = state.settings;
  s.bot = Object.assign({}, BOT_DEFAULTS, s.bot || {}, p.bot);
  s.keepDrafts = p.keepDrafts;
  s.maxFileMB = p.maxFileMB;
  s.toolsUnlockLevel = p.toolsUnlockLevel;
  s.plugins = Object.assign({}, s.plugins || {});
  for (const pl of PLUGINS) s.plugins[pl.name] = !!p.plugins[pl.name];
  for (const pl of PLUGINS) setEnabled(pl.name, !!p.plugins[pl.name]);
  s.preset = p.id;
  save();
  return p;
}

/* ---------- first-run wizard ---------- */
export function openSetupWizard(firstRun = true) {
  const cards = PRESETS.map(p =>
    '<button class="preset-card" data-preset="' + p.id + '">' +
    '<span class="pc-title">' + esc(p.title) + '</span>' +
    '<span class="pc-blurb">' + esc(p.blurb) + '</span>' +
    '<span class="pc-meta">' + Object.keys(p.plugins).filter(k => p.plugins[k]).length + ' libraries · ' +
    p.maxFileMB + ' MB uploads · ' + (p.keepDrafts ? 'keeps drafts' : 'drafts per tab') + '</span>' +
    '</button>').join('');

  const { box, close } = openModal(
    '<h3>' + (firstRun ? 'Welcome to ' + APP_SHORT : 'Choose a setup') + '</h3>' +
    '<p class="dim">Pick a starting point — you can change any of it later in Settings. ' +
    'Everything runs in your browser; the only thing that ever leaves it is fetching an optional library you enable.</p>' +
    '<div class="preset-grid">' + cards + '</div>' +
    '<div class="mrow"><button class="btn ghost" data-skip>' + (firstRun ? 'Skip — decide later' : 'Cancel') + '</button></div>'
  );
  box.querySelectorAll('[data-preset]').forEach(btn => {
    (btn as HTMLElement).onclick = () => {
      const p = applyPreset((btn as HTMLElement).dataset.preset as PresetId);
      close();
      if (p) toast('Setup applied: ' + p.title, 'ok');
    };
  });
  const skip = box.querySelector('[data-skip]');
  if (skip) (skip as HTMLElement).onclick = () => { state.settings.preset = state.settings.preset || 'custom'; save(); close(); };
  return box;
}
