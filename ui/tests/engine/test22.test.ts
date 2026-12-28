// aira · tests/engine/test22.test.ts — Phase B: the palette system
//
// What Phase B promised, checked: a low-contrast palette is REFUSED with the failing
// pair named, export → import round-trips, the guard never blocks a shipped palette,
// and the two selections are genuinely independent.

import { describe, it } from 'vitest';
import { ok, assertClean } from '../helpers/ok.js';
import { ratio, luminance, parseHex, verdict, checkTheme } from '../../src/app/contrast.js';
import {
  themeArtefact, parseArtefact, sanitiseVars, saveCustomTheme, customThemes, customTheme,
  removeCustomTheme, newThemeDraft, BASE_DARK, BASE_LIGHT, THEME_FIELDS, CODE_THEMES,
  activeCodeThemeId, setCodeTheme,
} from '../../src/app/themes.js';
import { defaultState, setState } from '../../src/state.js';

const SOLARIZED = { '--bg': '#002b36', '--surface': '#073642', '--text': '#eee8d5', '--dim': '#93a1a1', '--faint': '#6b8484', '--accent': '#b58900', '--accent-text': '#e0b53c', '--border': '#12505f' };
const NORD = { '--bg': '#2e3440', '--surface': '#3b4252', '--text': '#eceff4', '--dim': '#d8dee9', '--faint': '#9aa5b5', '--accent': '#88c0d0', '--accent-text': '#8fbcbb', '--border': '#434c5e' };
const PAPER = { '--bg': '#faf7f0', '--surface': '#ffffff', '--text': '#2b2620', '--dim': '#6b6357', '--faint': '#968c7d', '--accent': '#8a5a2b', '--accent-text': '#7a4a1f', '--border': '#e3ddd0' };
const UNREADABLE = { '--bg': '#ffffff', '--surface': '#ffffff', '--text': '#dddddd', '--dim': '#e0e0e0', '--faint': '#eeeeee', '--accent': '#eeeeee', '--accent-text': '#ffffff', '--border': '#f8f8f8' };

describe('test22 (Phase B — themes)', () => {
  it('test22', async () => {
    setState(defaultState());

    /* ---- the arithmetic ---- */
    ok(Math.abs((ratio('#000000', '#ffffff') as number) - 21) < 0.01, 'black on white is 21:1');
    ok(ratio('#123456', '#123456') === 1, 'a colour against itself is 1:1');
    ok(ratio('#ffffff', '#000000') === ratio('#000000', '#ffffff'), 'the ratio is symmetric');
    ok((parseHex('#abc') as any)[0] === 170 && (parseHex('#abc') as any)[2] === 204, '#abc expands to #aabbcc');
    ok(parseHex('#abcde') === null, 'a five-digit hex is refused');
    ok(parseHex('rebeccapurple') === null, 'a non-hex colour is refused');
    ok(ratio('nonsense', '#fff') === null, 'an unreadable colour yields no ratio');
    ok(luminance('#ffffff') === 1 && Math.abs((luminance('#000000') as number)) < 1e-9, 'luminance spans 0..1');

    /* ---- the guard blocks the unreadable, and NAMES the pair ---- */
    const bad = verdict(UNREADABLE);
    ok(bad.level === 'fail' && !bad.ok, 'an unreadable palette fails');
    ok(bad.blocking.length > 0, 'the failure is a blocking one');
    ok(bad.blocking.every(b => typeof b.pair === 'string' && b.pair.length > 0), 'each blocking problem names its pair');
    ok(bad.blocking.some(b => /Body text on/.test(b.pair)), 'body text is the pair named');
    ok(bad.blocking.every(b => b.ratio < b.need), 'a blocked pair is below what it needs');

    /* ---- every SHIPPED palette passes or warns, never blocks ---- */
    for (const [name, p] of [['Solarized', SOLARIZED], ['Nord', NORD], ['Paper', PAPER], ['Midnight', BASE_DARK], ['Daylight', BASE_LIGHT]] as any[]) {
      const v = verdict(p);
      ok(v.level !== 'fail', 'shipped palette never blocks: ' + name, v.blocking.map(b => b.pair + '=' + b.ratio).join(','));
      ok(v.ok === true, 'shipped palette is saveable: ' + name);
    }
    ok(verdict(SOLARIZED).level === 'pass', 'Solarized is clean');
    /* the default dark border is deliberately subtle — a warning, never a block */
    ok(verdict(BASE_DARK).level === 'warn', 'the default dark palette warns only about its faint border');
    ok(verdict(BASE_DARK).warnings.every(w => /Border/.test(w.pair)), 'and that is the only thing it warns about');

    /* ---- untrusted input is filtered, not trusted ---- */
    const dirty = sanitiseVars({ '--bg': '#fff', '--evil': '#000', '--text': 'javascript:alert(1)', '--accent': '#7c5cff' });
    ok(dirty['--bg'] === '#fff' && dirty['--accent'] === '#7c5cff', 'valid colours survive');
    ok(!('--evil' in dirty), 'an unknown variable is dropped');
    ok(!('--text' in dirty), 'a non-colour value is dropped');
    ok(Object.keys(sanitiseVars(null)).length === 0, 'null yields nothing');
    ok(Object.keys(sanitiseVars('nope')).length === 0, 'a string yields nothing');
    ok(Object.keys(sanitiseVars({})).length === 0, 'an empty object yields nothing');

    /* ---- export → import round-trips ---- */
    const art = themeArtefact({ name: 'Evening', mode: 'dark', vars: SOLARIZED });
    const back = parseArtefact(art);
    ok(back.ok === true, 'a theme file reads back');
    ok(back.theme!.name === 'Evening', 'the name survives the round trip');
    ok(back.theme!.mode === 'dark', 'the mode survives');
    ok(back.theme!.vars['--bg'] === SOLARIZED['--bg'] && back.theme!.vars['--accent'] === SOLARIZED['--accent'], 'the colours survive');
    /* key ORDER is canonicalised on write, so compare by content, not by bytes */
    const canon = (o: any) => JSON.stringify(o, Object.keys(o).concat(Object.keys(o.vars || {})).sort());
    ok(canon(JSON.parse(themeArtefact(parseArtefact(art).theme as any))) === canon(JSON.parse(art)),
       'a second round trip carries the same content (keys are written in the canonical field order)');
    const rt = JSON.parse(themeArtefact(parseArtefact(art).theme as any));
    ok(Object.keys(rt.vars).length === Object.keys(SOLARIZED).length, 'and the same number of colours');
    ok(Object.keys(rt.vars).every(k => rt.vars[k] === (SOLARIZED as any)[k]), 'and every colour is unchanged');

    /* display preferences are NOT in the theme — exporting a palette must not carry them */
    ok(!/motion|data-motion|links|contrast-level/i.test(art), 'the file carries no display preference');
    ok(Object.keys(JSON.parse(art)).sort().join(',') === 'format,mode,name,vars,version', 'the file has exactly the theme keys');

    /* ---- bad files are refused ---- */
    ok(parseArtefact('not json').ok === false, 'non-JSON is refused');
    ok(parseArtefact('{"format":"something-else"}').ok === false, 'a foreign file is refused');
    ok(parseArtefact('{"format":"aira-theme","vars":{}}').ok === false, 'a theme with no colours is refused');
    const refused = parseArtefact(JSON.stringify({ format: 'aira-theme', version: 1, name: 'X', mode: 'dark', vars: UNREADABLE }));
    ok(refused.ok === false, 'an imported unreadable palette is refused');
    ok((refused.blocking || []).length > 0, 'and the refusal names the failing pair');

    /* ---- the store ---- */
    const before = customThemes().length;
    const refusedSave = saveCustomTheme({ id: '', name: 'Awful', mode: 'dark', vars: UNREADABLE, created: 0 });
    ok(refusedSave.ok === false && refusedSave.blocking.length > 0, 'the store refuses an unreadable palette');
    ok(customThemes().length === before, 'and stores nothing when it refuses');
    ok(saveCustomTheme({ id: '', name: '', mode: 'dark', vars: SOLARIZED, created: 0 }).ok === false, 'an unnamed theme is refused');

    const saved = saveCustomTheme({ id: '', name: 'Mine', mode: 'dark', vars: SOLARIZED, created: 0 });
    ok(saved.ok === true && !!saved.id, 'a good palette saves and gets an id');
    ok(customThemes().length === before + 1, 'it is in the store');
    const got = customTheme(saved.id as string);
    ok(!!got && got.name === 'Mine' && got.vars['--bg'] === SOLARIZED['--bg'], 'and reads back intact');

    /* editing keeps the id */
    const edited = saveCustomTheme({ id: saved.id as string, name: 'Mine, warmer', mode: 'dark', vars: PAPER, created: 0 });
    ok(edited.ok && edited.id === saved.id, 'an edit keeps the same id');
    ok(customTheme(saved.id as string)!.name === 'Mine, warmer', 'the edit took');
    ok(customThemes().length === before + 1, 'editing does not add a second theme');

    removeCustomTheme(saved.id as string);
    ok(customTheme(saved.id as string) === null, 'a theme can be removed');
    ok(customThemes().length === before, 'the store is back to where it started');

    /* ---- the two selections are independent ---- */
    ok(CODE_THEMES.length >= 2, 'there is more than one code palette');
    ok(CODE_THEMES.some(c => c.id === 'code-match'), 'one of them follows the interface');
    setCodeTheme('code-one-dark');
    ok(activeCodeThemeId() === 'code-one-dark', 'the code palette can be chosen');
    ok((defaultState() as any).settings.theme === 'system', 'the default interface theme is system');
    setCodeTheme('code-nonsense');
    ok(activeCodeThemeId() === 'code-match', 'an unknown code palette falls back to match');
    for (const c of CODE_THEMES) {
      if (!c.vars || !Object.keys(c.vars).length) continue;
      ok(!!c.vars['--code-bg'] && !!c.vars['--code-fg'], 'code palette ' + c.id + ' has a background and a foreground');
      ok((ratio(c.vars['--code-fg'], c.vars['--code-bg']) as number) >= 4.5, 'code palette ' + c.id + ' keeps text readable on its background');
    }

    /* ---- the field list is the whole palette, and matches the bases ---- */
    ok(THEME_FIELDS.length === 15, 'fifteen colours are editable');
    ok(THEME_FIELDS.every(f => !!BASE_DARK[f.key] && !!BASE_LIGHT[f.key]), 'every field exists in both bases');
    const draft = newThemeDraft('light');
    ok(draft.vars['--bg'] === BASE_LIGHT['--bg'], 'a light draft starts from the light base');
    ok(newThemeDraft('dark').vars['--bg'] === BASE_DARK['--bg'], 'a dark draft starts from the dark base');
    ok(newThemeDraft('light').vars !== BASE_LIGHT, 'a draft is a copy, not the base itself');

    assertClean('test22');
  });
});
