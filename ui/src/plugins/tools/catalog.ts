// aira · src/plugins/tools/catalog.ts
// The catalog. Entries are plain data so the marketplace can be filtered,
// searched and rendered without loading any plugin code. `bundled` entries ship
// with the app; `remote` entries are fetched (SRI-checked) on install — the
// mechanism exists and is tested, the shipped catalog only contains bundled ones.

import type { ToolPluginManifest } from './types.js';

export const CATEGORIES: { id: string; name: string; blurb: string }[] = [
  { id: 'core', name: 'Core', blurb: 'Always available — the built-in tools' },
  { id: 'web', name: 'Web & knowledge', blurb: 'Keyless public APIs, fetched live' },
  { id: 'search', name: 'Search & reference', blurb: 'Look things up in indexes' },
  { id: 'data', name: 'Data & facts', blurb: 'Structured datasets and conversions' },
  { id: 'math', name: 'Maths', blurb: 'Calculation, algebra, units' },
  { id: 'coding', name: 'Coding', blurb: 'Diffs, patches, source utilities' },
  { id: 'docs', name: 'Documents', blurb: 'PDF, Word, spreadsheets — needs a capable model' },
  { id: 'media', name: 'Media', blurb: 'Images, audio, video metadata' },
  { id: 'encryption', name: 'Encryption', blurb: 'Hashing, ciphers, key derivation' },
  { id: 'compression', name: 'Compression', blurb: 'Archives and codecs' },
  { id: 'accessibility', name: 'Accessibility', blurb: 'Reading, speech, contrast' },
  { id: 'experimental', name: 'Experimental', blurb: 'Unstable or in progress' },
];

export const CATALOG: ToolPluginManifest[] = [
  {
    id: 'web-knowledge', name: 'Encyclopaedia & dictionary', category: 'web',
    description: 'Look up definitions, etymologies and encyclopaedic summaries from Wikipedia and Wiktionary.',
    version: '1.0.0', size: 4200, license: 'CC BY-SA (data)',
    source: 'bundled', installedByDefault: true, capabilities: ['net.web'], requiresOnline: true,
    provides: [
      { id: 'web.encyclopedia', label: 'Search Wikipedia', tool: 'lookup_encyclopedia' },
      { id: 'web.dictionary', label: 'Define a word', tool: 'lookup_dictionary' },
      { id: 'web.instant', label: 'Quick answers & disambiguation', tool: 'search_instant_answer' },
    ],
    tags: ['wikipedia', 'wiktionary', 'definitions', 'facts'],
  },
  {
    id: 'web-environment', name: 'Weather & daylight', category: 'web',
    description: 'Live temperature, wind and weather codes for a city, plus sunrise, sunset and twilight times.',
    version: '1.0.0', size: 3100, license: 'CC BY 4.0 (data)',
    source: 'bundled', installedByDefault: true, capabilities: ['net.web'], requiresOnline: true,
    provides: [
      { id: 'web.weather', label: 'Current weather', tool: 'get_weather_forecast' },
      { id: 'web.solar', label: 'Sunrise & sunset', tool: 'calc_solar_times' },
    ],
    tags: ['weather', 'temperature', 'sun', 'daylight'],
  },
  {
    id: 'web-facts', name: 'Countries, currency & packages', category: 'data',
    description: 'Country capitals and populations, live exchange rates, and Python package metadata.',
    version: '1.0.0', size: 3600, license: 'Mixed open data',
    source: 'bundled', installedByDefault: false, capabilities: ['net.web'], requiresOnline: true,
    provides: [
      { id: 'web.geopolitics', label: 'Country facts', tool: 'lookup_geopolitics' },
      { id: 'web.currency', label: 'Currency conversion', tool: 'convert_currency' },
      { id: 'web.pypi', label: 'Python package info', tool: 'lookup_python_package' },
    ],
    tags: ['countries', 'capital', 'forex', 'pypi', 'python'],
  },
  {
    id: 'web-reference', name: 'Papers & books', category: 'search',
    description: 'Academic works with citation counts and DOI links, and bibliographic records from Open Library.',
    version: '1.0.0', size: 3400, license: 'Mixed open data',
    source: 'bundled', installedByDefault: false, capabilities: ['net.web'], requiresOnline: true,
    provides: [
      { id: 'web.research', label: 'Search papers', tool: 'search_research' },
      { id: 'web.books', label: 'Search books', tool: 'search_books' },
    ],
    tags: ['papers', 'doi', 'books', 'isbn', 'citations'],
  },
  {
    id: 'text-diff', name: 'Text diff & patch', category: 'coding',
    description: 'Line-by-line unified diffs and atomic find-and-replace. Implemented here, no third-party code.',
    version: '1.0.0', size: 1900, license: 'MIT',
    source: 'bundled', installedByDefault: false, capabilities: [],
    provides: [
      { id: 'code.diff', label: 'Diff two texts', tool: 'text_diff' },
      { id: 'code.patch', label: 'Apply a find & replace', tool: 'text_patch' },
    ],
    tags: ['diff', 'patch', 'compare'],
  },
];

export const catalogEntry = (id: string) => CATALOG.find(e => e.id === id) || null;

export function catalogList(opts: { q?: string; category?: string; installed?: Record<string, boolean> } = {}) {
  const q = (opts.q || '').trim().toLowerCase();
  const items = CATALOG.filter(e => {
    if (opts.category && e.category !== opts.category) return false;
    if (!q) return true;
    return (e.id + ' ' + e.name + ' ' + e.description + ' ' + (e.tags || []).join(' ')).toLowerCase().includes(q);
  });
  const counts: Record<string, number> = {};
  for (const e of CATALOG) counts[e.category] = (counts[e.category] || 0) + 1;
  return { items, counts, categories: CATEGORIES };
}

/* Remote catalogs: an index of catalog URLs so a third party can publish one
   without a rebuild. Fetched through the same network layer as everything else. */
export async function fetchRemoteIndex(url: string): Promise<string[]> {
  try {
    const res = await fetch(url, { credentials: 'omit', referrerPolicy: 'no-referrer' });
    if (!res.ok) return [];
    const j = await res.json();
    return Array.isArray(j && j.catalogs) ? j.catalogs : [];
  } catch (e) { return []; }
}
