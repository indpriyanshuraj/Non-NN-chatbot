// aira · src/plugins/catalogs/app.ts
// The APP CUSTOMISATION catalog: themes, interface languages, accessibility
// helpers and the app's own libraries. Same manifest shape as the tool catalog,
// so install / enable / per-feature permissions work identically for every
// family — only the `kind` differs.

export type AppPluginKind = 'theme' | 'locale' | 'library' | 'accessibility';

export type AppPluginManifest = {
  id: string;
  kind: AppPluginKind;
  name: string;
  category: string;
  description: string;
  version: string;
  size: number;
  license: string;
  source: 'bundled' | 'remote';
  url?: string;
  sri?: string;
  installedByDefault?: boolean;
  placeholder?: boolean;
  builtIn?: boolean;
  tags?: string[];
  theme?: { mode: 'dark' | 'light'; vars: Record<string, string> };
  locale?: { code: string; name: string; dir: 'ltr' | 'rtl'; strings: Record<string, string> };
};

export const APP_CATEGORIES: { id: string; name: string; blurb: string }[] = [
  { id: 'themes', name: 'Themes', blurb: 'Colour schemes for the interface' },
  { id: 'languages', name: 'Languages', blurb: 'Interface translations' },
  { id: 'accessibility', name: 'Accessibility', blurb: 'Reading, motion and contrast aids' },
  { id: 'libraries', name: 'App libraries', blurb: 'Rendering and reasoning engines the app uses' },
];

const SOLARIZED_DARK: Record<string, string> = {
  '--bg': '#002b36', '--surface': '#073642', '--surface2': '#0a4553', '--surface3': '#11505f',
  '--border': '#12505f', '--border2': '#1c6474', '--text': '#eee8d5', '--dim': '#93a1a1', '--faint': '#6b8484',
  '--accent': '#b58900', '--accent-dim': '#5a4a12', '--accent-text': '#e0b53c',
  '--green': '#2aa198', '--red': '#dc322f', '--amber': '#cb4b16',
};
const NORD_DARK: Record<string, string> = {
  '--bg': '#2e3440', '--surface': '#3b4252', '--surface2': '#434c5e', '--surface3': '#4c566a',
  '--border': '#434c5e', '--border2': '#4c566a', '--text': '#eceff4', '--dim': '#d8dee9', '--faint': '#9aa5b5',
  '--accent': '#88c0d0', '--accent-dim': '#3b5262', '--accent-text': '#8fbcbb',
  '--green': '#a3be8c', '--red': '#bf616a', '--amber': '#ebcb8b',
};
const PAPER_LIGHT: Record<string, string> = {
  '--bg': '#faf7f0', '--surface': '#ffffff', '--surface2': '#f2eee4', '--surface3': '#e8e2d4',
  '--border': '#e3ddd0', '--border2': '#d3cbba', '--text': '#2b2620', '--dim': '#6b6357', '--faint': '#968c7d',
  '--accent': '#8a5a2b', '--accent-dim': '#e6d8c6', '--accent-text': '#7a4a1f',
  '--green': '#2f7d5f', '--red': '#b0402f', '--amber': '#a8741a',
};

export const APP_CATALOG: AppPluginManifest[] = [
  { id: 'theme-dark', kind: 'theme', name: 'Midnight', category: 'themes', description: 'The default dark scheme.', version: '1.0.0', size: 0, license: 'MIT', source: 'bundled', builtIn: true, installedByDefault: true, tags: ['dark', 'default'] },
  { id: 'theme-light', kind: 'theme', name: 'Daylight', category: 'themes', description: 'The default light scheme.', version: '1.0.0', size: 0, license: 'MIT', source: 'bundled', builtIn: true, installedByDefault: true, tags: ['light', 'default'] },
  { id: 'theme-solarized', kind: 'theme', name: 'Solarized', category: 'themes', description: 'Ethan Schoonover’s low-contrast palette — easy on the eyes for long sessions.', version: '1.0.0', size: 900, license: 'MIT', source: 'bundled', installedByDefault: false, theme: { mode: 'dark', vars: SOLARIZED_DARK }, tags: ['dark', 'contrast', 'reading'] },
  { id: 'theme-nord', kind: 'theme', name: 'Nord', category: 'themes', description: 'Cool blue-grey palette with soft contrast.', version: '1.0.0', size: 900, license: 'MIT', source: 'bundled', installedByDefault: false, theme: { mode: 'dark', vars: NORD_DARK }, tags: ['dark', 'blue'] },
  { id: 'theme-paper', kind: 'theme', name: 'Paper', category: 'themes', description: 'Warm, low-glare light theme for daylight reading.', version: '1.0.0', size: 900, license: 'MIT', source: 'bundled', installedByDefault: false, theme: { mode: 'light', vars: PAPER_LIGHT }, tags: ['light', 'warm', 'reading'] },

  { id: 'locale-en', kind: 'locale', name: 'English', category: 'languages', description: 'The built-in interface language.', version: '1.0.0', size: 0, license: 'MIT', source: 'bundled', builtIn: true, installedByDefault: true, locale: { code: 'en-IN', name: 'English', dir: 'ltr', strings: {} }, tags: ['english'] },
  { id: 'locale-hi', kind: 'locale', name: 'हिन्दी (Hindi)', category: 'languages', description: 'Hindi interface strings — a starter pack covering navigation, settings and the common actions. Anything it does not cover falls back to English and is reported.', version: '1.0.0', size: 0, license: 'MIT', source: 'bundled', url: '', installedByDefault: false, locale: { code: 'hi-IN', name: 'हिन्दी', dir: 'ltr', strings: {} }, tags: ['hindi'] },
  { id: 'locale-ta', kind: 'locale', name: 'தமிழ் (Tamil)', category: 'languages', description: 'Tamil interface strings. Not published yet.', version: '0.1.0', size: 0, license: 'MIT', source: 'remote', url: '', installedByDefault: false, placeholder: true, locale: { code: 'ta-IN', name: 'தமிழ்', dir: 'ltr', strings: {} }, tags: ['tamil'] },

  { id: 'a11y-pack', kind: 'accessibility', name: 'Accessibility pack', category: 'accessibility', description: 'Screen-reader behaviour: announces each reply once, labels the conversation and the chat list, and keeps focus where you put it. The core preferences in General → Accessibility work without it.', version: '1.0.0', size: 0, license: 'MIT', source: 'bundled', installedByDefault: false, tags: ['a11y', 'screen reader', 'live region', 'focus'] },

  { id: 'lib-markdown', kind: 'library', name: 'Markdown renderer', category: 'libraries', description: 'Renders message formatting. Falls back to the built-in subset.', version: '1.0.0', size: 39000, license: 'MIT', source: 'bundled', builtIn: true, installedByDefault: true, tags: ['markdown'] },
  { id: 'lib-sanitize', kind: 'library', name: 'HTML sanitizer', category: 'libraries', description: 'Strips unsafe markup from rendered content.', version: '1.0.0', size: 22000, license: 'Apache-2.0', source: 'bundled', builtIn: true, installedByDefault: true, tags: ['security'] },
  { id: 'lib-highlight', kind: 'library', name: 'Syntax highlighting', category: 'libraries', description: 'Colours code blocks. Off → plain code.', version: '1.0.0', size: 90000, license: 'BSD-3', source: 'bundled', builtIn: true, installedByDefault: true, tags: ['code'] },
  { id: 'lib-math', kind: 'library', name: 'Math engine', category: 'libraries', description: 'Symbolic evaluation, units and matrices. Off → built-in evaluator.', version: '1.0.0', size: 140000, license: 'Apache-2.0', source: 'bundled', builtIn: true, installedByDefault: true, tags: ['math'] },
  { id: 'lib-pos', kind: 'library', name: 'POS tagger', category: 'libraries', description: 'Part-of-speech tagging. Off → built-in lexicon tagger.', version: '1.0.0', size: 50000, license: 'MIT', source: 'bundled', builtIn: true, installedByDefault: true, tags: ['nlp'] },
  { id: 'lib-speech', kind: 'library', name: 'Speech', category: 'libraries', description: 'Dictation and read-aloud via the browser. Off → controls hidden.', version: '1.0.0', size: 0, license: 'native', source: 'bundled', builtIn: true, installedByDefault: true, tags: ['voice'] },
];

export const appCatalogEntry = (id: string) => APP_CATALOG.find(e => e.id === id) || null;
export const appCatalogByKind = (kind: AppPluginKind) => APP_CATALOG.filter(e => e.kind === kind);
