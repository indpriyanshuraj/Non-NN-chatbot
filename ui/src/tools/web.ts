// aira · src/tools/web.ts
// The keyless web tools. Each one calls net/fetch.ts (never fetch directly), so
// consent, budgets, caching and timeouts apply automatically, and each returns
// BOTH a short rendered answer (`output`) and the full extracted text (`raw`) so
// the retrieval layer can choose between a snippet and the whole payload.

import { esc } from '../lib/utils.js';
import { netGet } from '../net/fetch.js';
import { consentGiven } from '../ui/consent.js';
import { isFunctionAllowed } from '../plugins/tools/manager.js';

export type WebSource = { title: string; url: string };
export type WebResult = {
  name: string; input: string; output: string;
  raw?: string; sources?: WebSource[];
  meta?: any;
};

const q = encodeURIComponent;
const clean = (s: any) => String(s || '').replace(/\s+/g, ' ').trim();

/* ------------------------------------------------------------------ *
 * Wikipedia — search, then pull the intro extract of the top hit
 * ------------------------------------------------------------------ */
export async function lookupEncyclopedia(args: any): Promise<WebResult> {
  const term = clean(args.query || args.q);
  if (!term) throw new Error('what should I look up?');
  const search = await netGet(
    'https://en.wikipedia.org/w/api.php?action=query&list=search&srsearch=' + q(term) + '&srlimit=1&format=json&origin=*',
    { provider: 'wikipedia' });
  if (!search.ok) return netFailure('lookup_encyclopedia', term, search);
  const hit = search.data && search.data.query && search.data.query.search && search.data.query.search[0];
  if (!hit) return { name: 'lookup_encyclopedia', input: term, output: 'I could not find an encyclopaedia entry for **' + esc(term) + '**.' };

  const page = await netGet(
    'https://en.wikipedia.org/w/api.php?action=query&prop=extracts&exintro=1&explaintext=1&redirects=1&format=json&origin=*&titles=' + q(hit.title),
    { provider: 'wikipedia' });
  const pages = page.ok && page.data && page.data.query && page.data.query.pages;
  const first: any = pages ? Object.values(pages)[0] : null;
  const extract = first && first.extract ? clean(first.extract) : clean(String(hit.snippet || '').replace(/<[^>]+>/g, ''));
  const url = 'https://en.wikipedia.org/wiki/' + q(String(hit.title).replace(/ /g, '_'));

  return {
    name: 'lookup_encyclopedia', input: term,
    output: '**' + esc(hit.title) + '** — ' + esc(extract.slice(0, 700)) + (extract.length > 700 ? '…' : ''),
    raw: extract, sources: [{ title: hit.title, url }],
    meta: { ...search.meta, title: hit.title },
  };
}

/* ------------------------------------------------------------------ *
 * Wiktionary — REST first, MediaWiki action API as the fallback
 * ------------------------------------------------------------------ */
export async function lookupDictionary(args: any): Promise<WebResult> {
  const word = clean(args.word).toLowerCase();
  if (!word) throw new Error('which word?');
  const rest = await netGet('https://en.wiktionary.org/api/rest_v1/page/definition/' + q(word), { provider: 'wiktionary' });
  let lines: string[] = [];
  if (rest.ok && rest.data) {
    for (const lang of Object.keys(rest.data)) {
      for (const grp of (rest.data[lang] || [])) {
        const pos = clean(grp.partOfSpeech);
        for (const d of (grp.definitions || [])) lines.push('* *' + pos + '* — ' + clean(String(d.definition || '').replace(/<[^>]+>/g, '')));
      }
    }
  }
  if (!lines.length) {
    const fb = await netGet('https://en.wiktionary.org/w/api.php?action=query&prop=extracts&explaintext=1&titles=' + q(word) + '&format=json&origin=*', { provider: 'wiktionary' });
    if (fb.ok && fb.data && fb.data.query && fb.data.query.pages) {
      const first: any = Object.values(fb.data.query.pages)[0];
      if (first && first.extract) lines = clean(first.extract).split(/(?<=\.)\s+/).slice(0, 6).map(s => '* ' + s);
    }
    if (!lines.length) return netFailure('lookup_dictionary', word, fb);
  }
  return {
    name: 'lookup_dictionary', input: word,
    output: '**' + esc(word) + '**\n\n' + lines.slice(0, 8).join('\n'),
    raw: lines.join('\n'), sources: [{ title: word + ' — Wiktionary', url: 'https://en.wiktionary.org/wiki/' + q(word) }],
  };
}

/* ------------------------------------------------------------------ *
 * DuckDuckGo instant answers — best-effort, secondary by design
 * ------------------------------------------------------------------ */
export async function searchInstantAnswer(args: any): Promise<WebResult> {
  const term = clean(args.query || args.q);
  if (!term) throw new Error('what should I look up?');
  const r = await netGet('https://api.duckduckgo.com/?q=' + q(term) + '&format=json&no_html=1&skip_disambig=1', { provider: 'duckduckgo', ttlMs: 3600e3 });
  if (!r.ok) return netFailure('search_instant_answer', term, r);
  const d: any = r.data || {};
  const parts: string[] = [];
  if (d.AbstractText) parts.push(clean(d.AbstractText));
  if (d.Answer) parts.push('**' + clean(d.Answer) + '**');
  if (d.Definition) parts.push(clean(d.Definition));
  const rel = (d.RelatedTopics || []).slice(0, 5).map((t: any) => t.Text).filter(Boolean).map((t: string) => '* ' + clean(t));
  if (!parts.length && !rel.length) return { name: 'search_instant_answer', input: term, output: 'DuckDuckGo had no instant answer for **' + esc(term) + '**.' };
  return {
    name: 'search_instant_answer', input: term,
    output: parts.join('\n\n') + (rel.length ? '\n\n' + rel.join('\n') : ''),
    raw: parts.concat(rel).join('\n'),
    sources: d.AbstractURL ? [{ title: clean(d.AbstractSource || 'DuckDuckGo'), url: d.AbstractURL }] : [],
  };
}

/* ------------------------------------------------------------------ *
 * Weather — geocode the city, then read current conditions
 * ------------------------------------------------------------------ */
export async function getWeatherForecast(args: any): Promise<WebResult> {
  const city = clean(args.city);
  if (!city) throw new Error('which city?');
  const geo = await netGet('https://geocoding-api.open-meteo.com/v1/search?name=' + q(city) + '&count=1&language=en&format=json', { provider: 'geocoding' });
  if (!geo.ok) return netFailure('get_weather_forecast', city, geo);
  const place = geo.data && geo.data.results && geo.data.results[0];
  if (!place) return { name: 'get_weather_forecast', input: city, output: 'I could not find a place called **' + esc(city) + '**.' };

  const wx = await netGet('https://api.open-meteo.com/v1/forecast?latitude=' + place.latitude + '&longitude=' + place.longitude + '&current_weather=true', { provider: 'openmeteo' });
  if (!wx.ok) return netFailure('get_weather_forecast', city, wx);
  const cw = wx.data && wx.data.current_weather;
  if (!cw) return { name: 'get_weather_forecast', input: city, output: 'No current conditions came back for **' + esc(place.name) + '**.' };
  const label = clean(place.name) + (place.country ? ', ' + clean(place.country) : '');
  const text = '**' + label + '** — ' + cw.temperature + ' °C, wind ' + cw.windspeed + ' km/h, direction ' + cw.winddirection + '°, weather code ' + cw.weathercode + '. (observed ' + cw.time + ')';
  return {
    name: 'get_weather_forecast', input: city, output: text, raw: text,
    sources: [{ title: 'Open-Meteo', url: 'https://open-meteo.com/' }],
    meta: { place: label, lat: place.latitude, lon: place.longitude },
  };
}

/* ------------------------------------------------------------------ *
 * Solar times
 * ------------------------------------------------------------------ */
export async function calcSolarTimes(args: any): Promise<WebResult> {
  const lat = Number(args.latitude), lon = Number(args.longitude);
  if (!isFinite(lat) || !isFinite(lon)) throw new Error('latitude and longitude are required');
  const r = await netGet('https://api.sunrise-sunset.org/json?lat=' + lat + '&lng=' + lon + '&formatted=0', { provider: 'sunrise' });
  if (!r.ok) return netFailure('calc_solar_times', lat + ',' + lon, r);
  const d = r.data && r.data.results;
  if (!d) return { name: 'calc_solar_times', input: lat + ',' + lon, output: 'No solar data came back.' };
  const t = (iso: string) => { try { return new Date(iso).toISOString().slice(11, 16) + ' UTC'; } catch (e) { return iso; } };
  const text = 'Sunrise **' + t(d.sunrise) + '**, sunset **' + t(d.sunset) + '**, solar noon ' + t(d.solar_noon) + ', day length ' + Math.round(d.day_length / 3600) + 'h ' + Math.round((d.day_length % 3600) / 60) + 'm.';
  return { name: 'calc_solar_times', input: lat + ',' + lon, output: text, raw: text, sources: [{ title: 'Sunrise-Sunset', url: 'https://sunrise-sunset.org/' }] };
}

/* ------------------------------------------------------------------ *
 * Country facts (World Bank)
 * ------------------------------------------------------------------ */
export async function lookupGeopolitics(args: any): Promise<WebResult> {
  const want = clean(args.country).toLowerCase();
  if (!want) throw new Error('which country?');
  const r = await netGet('https://api.worldbank.org/v2/country?format=json&per_page=300', { provider: 'worldbank' });
  if (!r.ok) return netFailure('lookup_geopolitics', want, r);
  const rows: any[] = (r.data && r.data[1]) || [];
  const hit = rows.find(c => clean(c.name).toLowerCase() === want || clean(c.id).toLowerCase() === want || clean(c.iso2Code).toLowerCase() === want)
    || rows.find(c => clean(c.name).toLowerCase().includes(want));
  if (!hit) return { name: 'lookup_geopolitics', input: want, output: 'I could not find **' + esc(want) + '** in the World Bank country list.' };
  const text = '**' + clean(hit.name) + '** — capital **' + clean(hit.capitalCity || 'n/a') + '**, region ' + clean(hit.region && hit.region.value) +
    ', income group ' + clean(hit.incomeLevel && hit.incomeLevel.value) + ', ISO ' + clean(hit.id) + '/' + clean(hit.iso2Code) + '.';
  return { name: 'lookup_geopolitics', input: want, output: text, raw: text, sources: [{ title: 'World Bank', url: 'https://data.worldbank.org/country/' + clean(hit.iso2Code) }] };
}

/* ------------------------------------------------------------------ *
 * Currency
 * ------------------------------------------------------------------ */
export async function convertCurrency(args: any): Promise<WebResult> {
  const base = clean(args.base || 'USD').toUpperCase();
  const target = clean(args.target || 'INR').toUpperCase();
  const amount = Number(args.amount) || 1;
  const r = await netGet('https://open.er-api.com/v6/latest/' + q(base), { provider: 'exchangerate', ttlMs: 3600e3 });
  if (!r.ok) return netFailure('convert_currency', base + '->' + target, r);
  const rate = r.data && r.data.rates && r.data.rates[target];
  if (!rate) return { name: 'convert_currency', input: base + '->' + target, output: 'No rate for **' + esc(target) + '** against ' + esc(base) + '.' };
  const out = amount * rate;
  const text = '**' + amount + ' ' + base + ' = ' + out.toFixed(2) + ' ' + target + '** (1 ' + base + ' = ' + rate + ' ' + target + ')';
  return { name: 'convert_currency', input: base + '->' + target, output: text, raw: text, sources: [{ title: 'ExchangeRate-API', url: 'https://www.exchangerate-api.com/' }], meta: { rate, updated: r.data && r.data.time_last_update_utc } };
}

/* ------------------------------------------------------------------ *
 * Research (OpenAlex)
 * ------------------------------------------------------------------ */
export async function searchResearch(args: any): Promise<WebResult> {
  const term = clean(args.query || args.q);
  if (!term) throw new Error('what topic?');
  const r = await netGet('https://api.openalex.org/works?search=' + q(term) + '&per-page=3', { provider: 'openalex' });
  if (!r.ok) return netFailure('search_research', term, r);
  const works: any[] = (r.data && r.data.results) || [];
  if (!works.length) return { name: 'search_research', input: term, output: 'No papers found for **' + esc(term) + '**.' };
  const lines = works.map(w => '* **' + clean(w.title) + '** — ' + (w.publication_year || 'n/a') + ', cited ' + (w.cited_by_count || 0) + '×' + (w.doi ? ' · ' + w.doi : ''));
  return {
    name: 'search_research', input: term,
    output: 'Top papers for **' + esc(term) + '**:\n\n' + lines.join('\n'),
    raw: works.map(w => clean(w.title) + '. ' + (w.abstract_inverted_index ? '' : '')).join('\n'),
    sources: works.map(w => ({ title: clean(w.title), url: w.doi || w.id })),
  };
}

/* ------------------------------------------------------------------ *
 * Books (Open Library)
 * ------------------------------------------------------------------ */
export async function searchBooks(args: any): Promise<WebResult> {
  const term = clean(args.query || args.q);
  if (!term) throw new Error('which book?');
  const r = await netGet('https://openlibrary.org/search.json?q=' + q(term) + '&limit=3', { provider: 'openlibrary' });
  if (!r.ok) return netFailure('search_books', term, r);
  const docs: any[] = (r.data && r.data.docs) || [];
  if (!docs.length) return { name: 'search_books', input: term, output: 'No books found for **' + esc(term) + '**.' };
  const lines = docs.map(d => '* **' + clean(d.title) + '** — ' + clean((d.author_name || [])[0] || 'unknown author') + (d.first_publish_year ? ', first published ' + d.first_publish_year : ''));
  return {
    name: 'search_books', input: term,
    output: 'Books matching **' + esc(term) + '**:\n\n' + lines.join('\n'),
    raw: lines.join('\n'),
    sources: docs.map(d => ({ title: clean(d.title), url: 'https://openlibrary.org' + (d.key || '') })),
  };
}

/* ------------------------------------------------------------------ *
 * PyPI
 * ------------------------------------------------------------------ */
export async function lookupPythonPackage(args: any): Promise<WebResult> {
  const pkg = clean(args.package);
  if (!pkg) throw new Error('which package?');
  const r = await netGet('https://pypi.org/pypi/' + q(pkg) + '/json', { provider: 'pypi' });
  if (!r.ok) return netFailure('lookup_python_package', pkg, r);
  const info = r.data && r.data.info;
  if (!info) return { name: 'lookup_python_package', input: pkg, output: 'No metadata for **' + esc(pkg) + '**.' };
  const text = '**' + clean(info.name) + ' ' + clean(info.version) + '** — ' + clean(info.summary) + '\n\nLicense: ' + clean(info.license || 'n/a') + ' · Author: ' + clean(info.author || 'n/a') + ' · ' + clean(info.home_page || '');
  return { name: 'lookup_python_package', input: pkg, output: text, raw: text, sources: [{ title: pkg + ' on PyPI', url: 'https://pypi.org/project/' + q(pkg) + '/' }] };
}

/* ------------------------------------------------------------------ *
 * Text diff & patch — our own implementation, no third-party code
 * ------------------------------------------------------------------ */
function lcsDiff(a: string[], b: string[]) {
  const n = a.length, m = b.length;
  const dp: number[][] = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--)
    dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
  const out: { t: ' ' | '-' | '+'; line: string }[] = [];
  let i = 0, j = 0;
  while (i < n && j < m) {
    if (a[i] === b[j]) { out.push({ t: ' ', line: a[i] }); i++; j++; }
    else if (dp[i + 1][j] >= dp[i][j + 1]) { out.push({ t: '-', line: a[i] }); i++; }
    else { out.push({ t: '+', line: b[j] }); j++; }
  }
  while (i < n) out.push({ t: '-', line: a[i++] });
  while (j < m) out.push({ t: '+', line: b[j++] });
  return out;
}

export function textDiff(args: any): WebResult {
  const a = String(args.originalText != null ? args.originalText : '');
  const b = String(args.modifiedText != null ? args.modifiedText : '');
  const ops = lcsDiff(a.split('\n'), b.split('\n'));
  const added = ops.filter(o => o.t === '+').length, removed = ops.filter(o => o.t === '-').length;
  const body = ops.map(o => (o.t === ' ' ? '  ' : o.t + ' ') + o.line).join('\n');
  return {
    name: 'text_diff', input: added + ' added / ' + removed + ' removed',
    output: '**' + added + ' line(s) added, ' + removed + ' removed.**\n\n```diff\n' + body.slice(0, 4000) + '\n```',
    raw: body,
  };
}

export function textPatch(args: any): WebResult {
  const text = String(args.text != null ? args.text : '');
  const find = String(args.find != null ? args.find : '');
  const replace = String(args.replace != null ? args.replace : '');
  if (!find) throw new Error('what should I replace?');
  const all = args.all !== false;
  const count = text.split(find).length - 1;
  if (!count) return { name: 'text_patch', input: find, output: 'No occurrences of `' + esc(find) + '` were found.' };
  const out = all ? text.split(find).join(replace) : text.replace(find, replace);
  return { name: 'text_patch', input: find, output: 'Replaced **' + (all ? count : 1) + '** occurrence(s).\n\n```\n' + out.slice(0, 3000) + '\n```', raw: out };
}

/* ------------------------------------------------------------------ */
function netFailure(name: string, input: string, r: any): WebResult {
  const code = r && r.meta && r.meta.code;
  const why = code === 'no-consent' ? 'Web lookups are switched off.'
    : code === 'offline' ? 'This device looks offline.'
      : code === 'rate-limited' ? 'That service asked us to slow down — try again shortly.'
        : code === 'timeout' ? 'The request timed out.'
          : 'The lookup did not complete.';
  return { name, input, output: why, meta: r && r.meta, sources: [] };
}

/* ------------------------------------------------------------------ *
 * The engine hook: only ever runs when the user has ALREADY consented.
 * The first-time prompt is triggered by the explicit /web command or the
 * marketplace test button, never silently from a normal question.
 * ------------------------------------------------------------------ */
export const WEB_TOOL_FOR = [
  { re: /\b(weather|temperature|forecast|how hot|how cold|raining)\b/i, tool: 'get_weather_forecast' },
  { re: /\b(sunrise|sunset|twilight|daylight|day length)\b/i, tool: 'calc_solar_times' },
  { re: /\b(define|definition of|meaning of|etymology)\b/i, tool: 'lookup_dictionary' },
  { re: /\b(currency|exchange rate|convert .* (usd|eur|inr|gbp|jpy))\b/i, tool: 'convert_currency' },
  { re: /\b(capital of|population of|which country|iso code)\b/i, tool: 'lookup_geopolitics' },
  { re: /\b(papers?|research|citation|doi)\b/i, tool: 'search_research' },
  { re: /\b(book|novel|author|isbn)\b/i, tool: 'search_books' },
  { re: /\b(python package|pypi|pip install)\b/i, tool: 'lookup_python_package' },
];

export const looksFactual = (text: string) =>
  /^(who|what|when|where|which|how many|how much|is|are|was|were|did|does|tell me about)\b/i.test(String(text).trim()) ||
  /\b(weather|sunrise|capital of|define|meaning of|exchange rate)\b/i.test(text);

/* Returns a tool result, or null when the web path should not be used. */
export async function tryWebLookup(text: string): Promise<WebResult | null> {
  if (!consentGiven()) return null;                  // never prompt from here
  if (!looksFactual(text)) return null;
  for (const m of WEB_TOOL_FOR) {
    if (!m.re.test(text)) continue;
    if (!isFunctionAllowed(m.tool)) continue;
    try {
      const r = await runWebTool(m.tool, { query: text, q: text, city: text, word: text, country: text, package: text, base: 'USD', target: 'INR' });
      if (r) return r;
    } catch (e) { }
  }
  if (!isFunctionAllowed('lookup_encyclopedia')) return null;
  try { return await lookupEncyclopedia({ query: text.replace(/^(who|what|when|where|which)\s+(is|was|are|were)\s+/i, '').replace(/[?.!]$/, '') }); }
  catch (e) { return null; }
}

/* Dispatch by tool name — used by the engine hook and the marketplace tester. */
export async function runWebTool(name: string, args: any): Promise<WebResult | null> {
  switch (name) {
    case 'lookup_encyclopedia': return lookupEncyclopedia(args);
    case 'lookup_dictionary': return lookupDictionary(args);
    case 'search_instant_answer': return searchInstantAnswer(args);
    case 'get_weather_forecast': return getWeatherForecast(args);
    case 'calc_solar_times': return calcSolarTimes(args);
    case 'lookup_geopolitics': return lookupGeopolitics(args);
    case 'convert_currency': return convertCurrency(args);
    case 'search_research': return searchResearch(args);
    case 'search_books': return searchBooks(args);
    case 'lookup_python_package': return lookupPythonPackage(args);
    case 'text_diff': return textDiff(args);
    case 'text_patch': return textPatch(args);
    default: return null;
  }
}
