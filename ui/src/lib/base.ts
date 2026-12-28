// aira · src/lib/base.ts
// One place that knows where the app is mounted, so a subpath deployment
// (https://user.github.io/repo/) works without touching anything else.
// __TV_BASE__ is replaced at build time ('' for a root deploy).

export const BASE: string = (() => {
  try { return (typeof __TV_BASE__ !== 'undefined' && __TV_BASE__) ? String(__TV_BASE__).replace(/\/+$/, '') : ''; }
  catch (e) { return ''; }
})();

/** Turn a root-relative path into one that respects the deployment base. */
export const asset = (p: string) => BASE + '/' + String(p).replace(/^\/+/, '');
/** Strip the base back off, for matching entries in the integrity manifest. */
export const unasset = (p: string) => {
  const s = String(p).split('?')[0].split('#')[0];
  return BASE && s.startsWith(BASE) ? s.slice(BASE.length) : s;
};
