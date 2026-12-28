// aira · src/net/providers.ts
// One record per upstream provider. Adding a provider is additive; every tool
// goes through net/fetch.ts, so budgets, TTLs and cooldowns are enforced in one
// place and no tool ever calls fetch() itself.

export type Provider = {
  id: string;
  name: string;
  host: string;
  ttlMs: number;        // how long a successful response may be reused
  perMinute: number;    // token bucket
  perHour: number;
  cors: 'simple' | 'jsonp';   // jsonp providers are injected as <script>
  note?: string;
};

export const PROVIDERS: Record<string, Provider> = {
  wikipedia:   { id: 'wikipedia',   name: 'Wikipedia',      host: 'en.wikipedia.org',      ttlMs: 24 * 3600e3, perMinute: 30, perHour: 300, cors: 'simple' },
  wiktionary:  { id: 'wiktionary',  name: 'Wiktionary',     host: 'en.wiktionary.org',     ttlMs: 24 * 3600e3, perMinute: 30, perHour: 300, cors: 'simple' },
  duckduckgo:  { id: 'duckduckgo',  name: 'DuckDuckGo',     host: 'api.duckduckgo.com',    ttlMs: 3600e3,      perMinute: 12, perHour: 120, cors: 'jsonp', note: 'answers as javascript; JSONP only' },
  openmeteo:   { id: 'openmeteo',   name: 'Open-Meteo',     host: 'api.open-meteo.com',    ttlMs: 10 * 60e3,   perMinute: 20, perHour: 200, cors: 'simple' },
  geocoding:   { id: 'geocoding',   name: 'Open-Meteo geocoder', host: 'geocoding-api.open-meteo.com', ttlMs: 7 * 24 * 3600e3, perMinute: 20, perHour: 200, cors: 'simple' },
  worldbank:   { id: 'worldbank',   name: 'World Bank',     host: 'api.worldbank.org',     ttlMs: 7 * 24 * 3600e3, perMinute: 20, perHour: 200, cors: 'simple' },
  exchangerate:{ id: 'exchangerate',name: 'ExchangeRate-API', host: 'open.er-api.com',     ttlMs: 3600e3,      perMinute: 12, perHour: 120, cors: 'simple' },
  openalex:    { id: 'openalex',    name: 'OpenAlex',       host: 'api.openalex.org',      ttlMs: 24 * 3600e3, perMinute: 20, perHour: 200, cors: 'simple' },
  openlibrary: { id: 'openlibrary', name: 'Open Library',   host: 'openlibrary.org',       ttlMs: 24 * 3600e3, perMinute: 20, perHour: 200, cors: 'simple' },
  sunrise:     { id: 'sunrise',     name: 'Sunrise-Sunset', host: 'api.sunrise-sunset.org',ttlMs: 6 * 3600e3,  perMinute: 20, perHour: 200, cors: 'simple' },
  pypi:        { id: 'pypi',        name: 'PyPI',           host: 'pypi.org',              ttlMs: 24 * 3600e3, perMinute: 20, perHour: 200, cors: 'simple' },
};

export const providerOf = (id: string) => PROVIDERS[id] || null;
export const providerList = () => Object.values(PROVIDERS);
