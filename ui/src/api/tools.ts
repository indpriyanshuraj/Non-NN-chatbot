// aira · src/api/tools.ts
// The tool registry — one declarative list that describes every capability the
// app exposes. The `/` composer popup, the Help panel and the command palette
// all read from here (via tools.list), so they can never drift apart.
//
// Each tool declares: what it does, its parameters, the runtime capabilities it
// needs, and how far it is "unlocked". Availability is computed at call time —
// a tool whose capabilities are missing is listed but marked unavailable, which
// is how the app degrades cleanly instead of failing.

import { pluginCapabilities } from '../plugins/registry.js';
import { isOnline, netEnabled } from '../net/fetch.js';

export type ToolParam = {
  name: string;
  type: 'string' | 'number' | 'boolean' | 'file[]';
  required?: boolean;
  description?: string;
  default?: any;
  enum?: string[];
};

export type ToolCategory = 'app' | 'math' | 'crypto' | 'files' | 'text' | 'engine' | 'memory' | 'voice' | 'web' | 'data' | 'search' | 'coding';

export type ToolDef = {
  name: string;
  title: string;
  description: string;
  category: ToolCategory;
  params: ToolParam[];
  capabilities: string[];      // runtime caps required (see app.capabilities)
  unlockLevel: 0 | 1 | 2;      // 0 = always on, 1 = standard, 2 = advanced
  tags: string[];
  command?: string;            // the slash command that runs it, if any
  example?: string;
};

export const TOOLS: ToolDef[] = [
  /* ---------- app ---------- */
  {
    name: 'help', title: 'Help', category: 'app', command: '/help',
    description: 'List every local tool and how to use the app',
    params: [], capabilities: [], unlockLevel: 0, tags: ['meta'],
  },

  /* ---------- math ---------- */
  {
    name: 'math', title: 'Calculator', category: 'math', command: '/math',
    description: 'Evaluate an expression — supports ^, sqrt, trig, constants',
    params: [{ name: 'expr', type: 'string', required: true, description: 'the expression to evaluate' }],
    capabilities: ['engine.math'], unlockLevel: 0, tags: ['math', 'calc'],
    example: '/math 2^10 + sqrt(144) * pi',
  },
  {
    name: 'calc', title: 'Calculator (alias)', category: 'math', command: '/calc',
    description: 'Alias of /math',
    params: [{ name: 'expr', type: 'string', required: true }],
    capabilities: ['engine.math'], unlockLevel: 0, tags: ['math', 'alias'],
  },
  {
    name: 'word-problem', title: 'Word-problem solver', category: 'math',
    description: 'Solve arithmetic written as prose ("7 books and 4 more") with a semantic representation and cross-validation',
    params: [{ name: 'text', type: 'string', required: true }],
    capabilities: [], unlockLevel: 0, tags: ['math', 'nlu', 'engine'],
    example: 'I have 7 books and buy 4 more — how many in total?',
  },

  /* ---------- crypto ---------- */
  {
    name: 'sha256', title: 'SHA-256', category: 'crypto', command: '/sha256',
    description: 'SHA-256 digest of some text',
    params: [{ name: 'text', type: 'string', required: true }],
    capabilities: ['crypto.subtle'], unlockLevel: 0, tags: ['hash', 'crypto'],
  },
  {
    name: 'sha1', title: 'SHA-1', category: 'crypto', command: '/sha1',
    description: 'SHA-1 digest of some text',
    params: [{ name: 'text', type: 'string', required: true }],
    capabilities: ['crypto.subtle'], unlockLevel: 1, tags: ['hash', 'crypto'],
  },
  {
    name: 'sha384', title: 'SHA-384', category: 'crypto', command: '/sha384',
    description: 'SHA-384 digest of some text',
    params: [{ name: 'text', type: 'string', required: true }],
    capabilities: ['crypto.subtle'], unlockLevel: 1, tags: ['hash', 'crypto'],
  },
  {
    name: 'sha512', title: 'SHA-512', category: 'crypto', command: '/sha512',
    description: 'SHA-512 digest of some text',
    params: [{ name: 'text', type: 'string', required: true }],
    capabilities: ['crypto.subtle'], unlockLevel: 1, tags: ['hash', 'crypto'],
  },
  {
    name: 'hash', title: 'Hash (choose algorithm)', category: 'crypto', command: '/hash',
    description: 'Hash text with a named SHA algorithm',
    params: [
      { name: 'algo', type: 'string', required: false, enum: ['SHA-1', 'SHA-256', 'SHA-384', 'SHA-512'], default: 'SHA-256' },
      { name: 'text', type: 'string', required: true },
    ],
    capabilities: ['crypto.subtle'], unlockLevel: 1, tags: ['hash', 'crypto'],
  },
  {
    name: 'totp', title: 'TOTP code', category: 'crypto', command: '/totp',
    description: 'RFC-6238 one-time code from a base32 secret',
    params: [
      { name: 'secret', type: 'string', required: true },
      { name: 'digits', type: 'number', required: false, default: 6 },
      { name: 'period', type: 'number', required: false, default: 30 },
    ],
    capabilities: ['crypto.subtle'], unlockLevel: 1, tags: ['crypto', '2fa'],
  },
  {
    name: 'aes', title: 'AES-256-GCM', category: 'crypto', command: '/aes',
    description: 'Encrypt or decrypt text (PBKDF2-SHA256 ×150k)',
    params: [
      { name: 'mode', type: 'string', required: true, enum: ['enc', 'dec'] },
      { name: 'key', type: 'string', required: true },
      { name: 'text', type: 'string', required: true },
    ],
    capabilities: ['crypto.subtle'], unlockLevel: 2, tags: ['crypto', 'encrypt'],
  },

  /* ---------- files ---------- */
  {
    name: 'zip', title: 'Create archive', category: 'files', command: '/zip',
    description: 'Archive the files attached to the same message',
    params: [{ name: 'name', type: 'string', required: false, default: 'archive.zip' }],
    capabilities: [], unlockLevel: 1, tags: ['files', 'zip'],
  },
  {
    name: 'unzip', title: 'Extract archive', category: 'files', command: '/unzip',
    description: 'Extract the .zip attached to the message',
    params: [], capabilities: [], unlockLevel: 1, tags: ['files', 'zip'],
  },
  {
    name: 'csv-stats', title: 'CSV statistics', category: 'files',
    description: 'Summarise an uploaded CSV — columns, types, ranges',
    params: [{ name: 'file', type: 'string', required: false, description: 'file name, or omit for the newest' }],
    capabilities: [], unlockLevel: 0, tags: ['files', 'data'],
  },
  {
    name: 'summarize', title: 'Summarise a file', category: 'files',
    description: 'Condense an uploaded document into key points',
    params: [{ name: 'file', type: 'string', required: false }],
    capabilities: [], unlockLevel: 0, tags: ['files', 'text'],
  },
  {
    name: 'reference', title: 'Reference a message', category: 'files',
    description: 'Pull a previous message into the current question with @»',
    params: [{ name: 'xid', type: 'string', required: true }],
    capabilities: [], unlockLevel: 0, tags: ['chat', 'context'],
  },

  /* ---------- text / engine ---------- */
  {
    name: 'find-replace', title: 'Find & replace', category: 'text',
    description: 'Rewrite text with a find/replace instruction',
    params: [
      { name: 'find', type: 'string', required: true },
      { name: 'replace', type: 'string', required: false, default: '' },
      { name: 'text', type: 'string', required: true },
    ],
    capabilities: [], unlockLevel: 0, tags: ['text'],
  },
  {
    name: 'text-transform', title: 'Text transforms', category: 'text',
    description: 'upper / lower / title / reverse / slug / count',
    params: [
      { name: 'op', type: 'string', required: true, enum: ['upper', 'lower', 'title', 'reverse', 'slug', 'count'] },
      { name: 'text', type: 'string', required: true },
    ],
    capabilities: [], unlockLevel: 0, tags: ['text'],
  },
  {
    name: 'grammar', title: 'Grammar & POS', category: 'text',
    description: 'Parts of speech, pronouns, sentence structure',
    params: [{ name: 'text', type: 'string', required: true }],
    capabilities: [], unlockLevel: 0, tags: ['text', 'nlu'],
  },
  {
    name: 'sentiment', title: 'Sentiment', category: 'text',
    description: 'Rough positive / negative / neutral read on text',
    params: [{ name: 'text', type: 'string', required: true }],
    capabilities: [], unlockLevel: 0, tags: ['text', 'nlu'],
  },
  {
    name: 'chemistry', title: 'Chemistry', category: 'engine',
    description: 'Molar mass, element lookup, teachable elements',
    params: [{ name: 'query', type: 'string', required: true }],
    capabilities: [], unlockLevel: 0, tags: ['science'],
  },
  {
    name: 'convert', title: 'Unit conversion', category: 'engine',
    description: 'Length, mass, temperature, volume, speed and more',
    params: [{ name: 'query', type: 'string', required: true }],
    capabilities: [], unlockLevel: 0, tags: ['units'],
  },
  {
    name: 'yes-no', title: 'Yes/no with evidence', category: 'engine',
    description: 'Answer a yes/no question and show the evidence it used',
    params: [{ name: 'question', type: 'string', required: true }],
    capabilities: [], unlockLevel: 0, tags: ['nlu'],
  },

  /* ---------- voice (available only when the speech plugin is ready) ---------- */
  {
    name: 'speech-to-text', title: 'Dictate', category: 'voice',
    description: 'Transcribe your voice into the composer using the browser speech API',
    params: [], capabilities: ['speech.stt'], unlockLevel: 1, tags: ['voice', 'input'],
  },
  {
    name: 'text-to-speech', title: 'Read aloud', category: 'voice',
    description: 'Speak an answer back using the browser speech synthesis',
    params: [{ name: 'text', type: 'string', required: true }],
    capabilities: ['speech.tts'], unlockLevel: 1, tags: ['voice', 'output'],
  },

  /* ---------- web (installed from the tool-plugin catalog) ---------- */
  {
    name: 'lookup_encyclopedia', title: 'Encyclopaedia lookup', category: 'web',
    description: 'Search Wikipedia and summarise the top entry',
    params: [{ name: 'query', type: 'string', required: true, description: 'topic to look up' }],
    capabilities: ['net.web'], unlockLevel: 0, tags: ['web', 'wikipedia', 'facts'],
  },
  {
    name: 'lookup_dictionary', title: 'Dictionary', category: 'web',
    description: 'Definitions, parts of speech and etymology from Wiktionary',
    params: [{ name: 'word', type: 'string', required: true }],
    capabilities: ['net.web'], unlockLevel: 0, tags: ['web', 'dictionary', 'definitions'],
  },
  {
    name: 'search_instant_answer', title: 'Instant answer', category: 'web',
    description: 'Zero-click snippets and disambiguation from DuckDuckGo',
    params: [{ name: 'query', type: 'string', required: true }],
    capabilities: ['net.web'], unlockLevel: 1, tags: ['web', 'duckduckgo'],
  },
  {
    name: 'get_weather_forecast', title: 'Weather', category: 'web',
    description: 'Current temperature, wind and conditions for a city',
    params: [{ name: 'city', type: 'string', required: true }],
    capabilities: ['net.web'], unlockLevel: 0, tags: ['web', 'weather'],
  },
  {
    name: 'calc_solar_times', title: 'Sunrise & sunset', category: 'web',
    description: 'Sunrise, sunset, solar noon and day length for coordinates',
    params: [{ name: 'latitude', type: 'number', required: true }, { name: 'longitude', type: 'number', required: true }],
    capabilities: ['net.web'], unlockLevel: 1, tags: ['web', 'solar'],
  },
  {
    name: 'lookup_geopolitics', title: 'Country facts', category: 'data',
    description: 'Capital, region and income group for a country',
    params: [{ name: 'country', type: 'string', required: true }],
    capabilities: ['net.web'], unlockLevel: 1, tags: ['web', 'countries'],
  },
  {
    name: 'convert_currency', title: 'Currency conversion', category: 'data',
    description: 'Live exchange rates between fiat currencies',
    params: [
      { name: 'base', type: 'string', required: true, default: 'USD' },
      { name: 'target', type: 'string', required: true, default: 'INR' },
      { name: 'amount', type: 'number', required: false, default: 1 },
    ],
    capabilities: ['net.web'], unlockLevel: 1, tags: ['web', 'currency', 'forex'],
  },
  {
    name: 'lookup_python_package', title: 'PyPI package', category: 'data',
    description: 'Version, summary, license and author for a Python package',
    params: [{ name: 'package', type: 'string', required: true }],
    capabilities: ['net.web'], unlockLevel: 1, tags: ['web', 'python', 'pypi'],
  },
  {
    name: 'search_research', title: 'Research papers', category: 'search',
    description: 'Academic works with citation counts and DOI links',
    params: [{ name: 'query', type: 'string', required: true }],
    capabilities: ['net.web'], unlockLevel: 1, tags: ['web', 'papers', 'openalex'],
  },
  {
    name: 'search_books', title: 'Books', category: 'search',
    description: 'Bibliographic records from Open Library',
    params: [{ name: 'query', type: 'string', required: true }],
    capabilities: ['net.web'], unlockLevel: 1, tags: ['web', 'books', 'isbn'],
  },

  {
    name: 'web-lookup', title: 'Ask the web', category: 'web', command: '/web',
    description: 'Look something up online (asks for consent the first time)',
    params: [{ name: 'query', type: 'string', required: true }],
    capabilities: ['net.web'], unlockLevel: 0, tags: ['web', 'search'],
    example: '/web capital of Peru',
  },

  /* ---------- coding (our own implementation, no third-party code) ---------- */
  {
    name: 'text_diff', title: 'Diff two texts', category: 'coding',
    description: 'Line-by-line unified diff between two revisions',
    params: [
      { name: 'originalText', type: 'string', required: true },
      { name: 'modifiedText', type: 'string', required: true },
    ],
    capabilities: [], unlockLevel: 1, tags: ['diff', 'compare', 'code'],
  },
  {
    name: 'text_patch', title: 'Find & replace', category: 'coding',
    description: 'Atomic search-and-replace without rewriting the whole text',
    params: [
      { name: 'text', type: 'string', required: true },
      { name: 'find', type: 'string', required: true },
      { name: 'replace', type: 'string', required: false, default: '' },
    ],
    capabilities: [], unlockLevel: 1, tags: ['patch', 'replace', 'code'],
  },

  /* ---------- memory ---------- */
  {
    name: 'learn', title: 'Teach a fact', category: 'memory',
    description: 'Store a fact ("learn: X is Y") or an element, verified by you',
    params: [{ name: 'fact', type: 'string', required: true }],
    capabilities: [], unlockLevel: 0, tags: ['memory', 'learning'],
  },
  {
    name: 'remember', title: 'Remember for this chat', category: 'memory',
    description: 'Save a note the engine recalls inside the conversation',
    params: [{ name: 'note', type: 'string', required: true }],
    capabilities: [], unlockLevel: 0, tags: ['memory'],
  },
];

/* ---------- querying ---------- */
export type ToolPage = {
  items: (ToolDef & { available: boolean; missing: string[] })[];
  total: number; page: number; pageSize: number; hasMore: boolean;
  categories: ToolCategory[];
};

export function listTools(opts: {
  q?: string; category?: string; tag?: string;
  page?: number; pageSize?: number; maxUnlockLevel?: number;
  capabilities?: Record<string, boolean>;
} = {}): ToolPage {
  const page = Math.max(1, opts.page || 1);
  const pageSize = Math.min(100, Math.max(1, opts.pageSize || 50));
  const maxLvl = opts.maxUnlockLevel == null ? 2 : opts.maxUnlockLevel;
  const caps = opts.capabilities || {};
  const q = (opts.q || '').trim().toLowerCase();

  const filtered = TOOLS.filter(t => {
    if (t.unlockLevel > maxLvl) return false;
    if (opts.category && t.category !== opts.category) return false;
    if (opts.tag && !t.tags.includes(opts.tag)) return false;
    if (!q) return true;
    return (t.name + ' ' + t.title + ' ' + t.description + ' ' + (t.command || '') + ' ' + t.tags.join(' ')).toLowerCase().includes(q);
  });

  const start = (page - 1) * pageSize;
  const slice = filtered.slice(start, start + pageSize).map(t => {
    const missing = t.capabilities.filter(c => caps[c] === false);
    return { ...t, available: missing.length === 0, missing };
  });

  return {
    items: slice, total: filtered.length, page, pageSize,
    hasMore: start + slice.length < filtered.length,
    categories: [...new Set(TOOLS.map(t => t.category))],
  };
}

export const getTool = (name: string) => TOOLS.find(t => t.name === name) || null;

/* ---------- runtime capability probe ---------- */
export function detectCapabilities(): Record<string, boolean> {
  const pluginCaps = pluginCapabilities();
  const nav: any = typeof navigator !== 'undefined' ? navigator : {};
  const w: any = typeof window !== 'undefined' ? window : {};
  return {
    'crypto.subtle': !!(w.crypto && w.crypto.subtle),
    'CompressionStream': typeof w.CompressionStream !== 'undefined',
    'indexeddb': typeof w.indexedDB !== 'undefined',
    'serviceworker': 'serviceWorker' in nav,
    'broadcastchannel': typeof w.BroadcastChannel !== 'undefined',
    'webauthn': !!(w.PublicKeyCredential),
    'speech.recognition': !!(w.SpeechRecognition || w.webkitSpeechRecognition),
    'speech.synthesis': !!(w.speechSynthesis),
    'clipboard': !!(nav.clipboard && nav.clipboard.writeText),
    'engine.math': true,
    'engine.pos': true,
    // web tools are only usable with consent AND a connection
    'net.web': netEnabled() && isOnline(),
    ...pluginCaps,
  };
}
