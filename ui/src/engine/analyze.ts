// aira · src/engine/analyze.ts
// (auto-split from the single-file build; edit freely)

import { save, state } from '../state.js';
import { SKILLS, SKILL_BY_NAME } from './skills.js';
import { $, I, el, esc, pick } from '../lib/utils.js';
import { totp } from '../tools/crypto.js';
import { MATHCONST, MATHFN, evalMath, fmtNum, mathTokens } from '../tools/mathlib.js';
import { pluginGlobal } from '../plugins/registry.js';
import { send } from '../ui/composer.js';

/* ============================================================
   AIRA BRAIN v3 — zero-training, probabilistic rule engine
   Pipeline: tokens -> regex + naive-Bayes(example dataset) + fuzzy
   -> probability distribution over intents -> skill runs.
   Optional CDN libs used when present (fallbacks built-in):
   - mathjs  (expressions, units, matrices)
   - compromise (POS tagging)
   No neural networks, no training. Learnable via localStorage.
   ============================================================ */

export const BOT_DEFAULTS = { patternW: 1, retrievalW: 1, verbosity: 2, creativity: 2, emoji: 1, hedge: 0.4, steps: true, deepPos: false };

export const EMOJI_RE = /[\u{1F300}-\u{1FAFF}\u{2190}-\u{21FF}\u{2600}-\u{27BF}\u{FE0F}\u{2B00}-\u{2BFF}]/gu;

export const STOPWORDS = new Set(('a an the is are was were be been being am of in on at to for with by from as that this these those there here what which who whom whose ' +
  'when where why how do does did done doing have has had having will would shall should can could may might must ought not no nor so if then than and or but ' +
  'about into over under again further once i you he she it we they me him her us them my your his its our their mine yours hers ours theirs because while ' +
  'very just also too much many please tell say said says the this that').split(/\s+/));

export const LEX = {
  PRON: new Set('i me my myself we us our ours ourselves you your yours yourself yourselves he him his himself she her hers herself it its itself they them their theirs themselves what who whom whose which that these those this one ones someone anyone everyone nobody somebody anybody everybody'.split(' ')),
  DET: new Set('a an the each every some any no another such both few several most own same all half certain'.split(' ')),
  PREP: new Set('in on at by for with about against between into through during before after above below to from up down out off over under again across along amid among around behind beneath beside beyond inside near outside past since till toward upon within without'.split(' ')),
  CONJ: new Set('and but or nor so yet because although though whereas however therefore thus besides moreover meanwhile otherwise instead furthermore consequently'.split(' ')),
  AUX: new Set('is am are was were be been being do does did doing done have has had having will would shall should can could may might must ought need dare'.split(' ')),
  QWORD: new Set('what who whom whose which when where why how'.split(' ')),
  ADV: new Set('very just now then here there always never sometimes often rarely usually again also only soon still too well badly far near almost already quite rather really perhaps maybe indeed hence thus therefore however nevertheless anyway anywhere everywhere somewhere'.split(' ')),
  VERB: new Set('go goes going went gone come comes came make makes made take takes took taken get gets got give gives gave see sees saw seen look looks looked find finds found know knows knew think thinks say says said tell tells told ask asks work works worked seem seems feel feels try tried leave left call called keep kept let begin began start started show showed hear heard play played run ran move moved like liked live lived believe held bring brought happen happened write wrote provide sat stood lost paid meet met include continues set learn learned change changed lead led understand understood watch watched follow followed stop stopped create created speak spoke read allow allowed add added spend grew open opened walk walked win won teach taught offer offered remember considered appear appeared buy bought serve served die died send sent build built stay stayed fall fell cut reach reached remain remains suggest suggested raise raised pass passed sell sold require required decide decided pull pulled eat ate sleep slept drink drank love loved hate hated win wins'.split(' ')),
  NOUN: new Set('time year people way day man thing woman life child world school state family student group country problem hand part place case week company system program question work government number night point home water room mother area money story fact month lot right study book eye job word business issue side kind head house service friend father power hour game line end member law car city name team minute idea body information parent face level office door health person art war history party result morning reason research girl guide moment air teacher force education foot boy age policy process music market sense nation plan college interest death experience effect class control care field development role effort rate heart drug show leader light voice wife police mind price decision son view relationship town road arm difference value building action model season society tax director position player record paper space ground form event matter center couple site project activity star table need court oil situation cost industry figure street image phone data picture practice piece land product doctor wall patient worker news test movie north south east west love support technology step baby computer type attention film tree source truth performance radio recognition chemical reaction metal element acid base salt energy heat temperature pressure volume mass density liquid solid gas solution compound mixture atom molecule electron proton neutron element symbol'.split(' ')),
  ADJ: new Set('good new first last long great little own other old right big high different small large next early young important public bad same able sure common strong weak happy sad angry fast slow hot cold warm easy hard difficult simple complex clear main major minor local social national whole free full empty open closed close deep late special recent similar exact proper safe dangerous quick bright dark loud quiet rich poor thick thin heavy sweet sour bitter fresh raw pure red blue green black white brown yellow orange purple pink gray grey golden silver chemical physical natural artificial regular irregular equal entire various certain sure true false real fake'.split(' ')),
};

export const POS_FULL = { NOUN: 'noun', PROPN: 'proper noun', PRON: 'pronoun', VERB: 'verb', AUX: 'auxiliary verb', ADJ: 'adjective', ADV: 'adverb', DET: 'determiner/article', PREP: 'preposition', CONJ: 'conjunction', NUM: 'number', PART: 'particle', INTJ: 'interjection' };

export function tokenizeWords(s) {
  return (String(s).match(/[A-Za-z][A-Za-z'’]*(?:-[A-Za-z]+)*|\d+(?:\.\d+)?/g) || []);
}

export function stripPunct(s) { return String(s).replace(/[^\w\s'-]/g, ' ').replace(/\s+/g, ' ').trim(); }

export function stemLite(w) {
  if (w.length > 4 && w.endsWith('ies')) return w.slice(0, -3) + 'y';
  if (w.length > 3 && w.endsWith('s') && !w.endsWith('ss')) return w.slice(0, -1);
  if (w.length > 5 && w.endsWith('ing')) return w.slice(0, -3);
  if (w.length > 4 && w.endsWith('ed')) return w.slice(0, -2);
  return w;
}

/* ---------- POS: compromise (CDN) with built-in fallback ---------- */
export function tagWords(words, deep) {
  const n = words.length;
  const tags = new Array(n);
  for (let i = 0; i < n; i++) {
    const w = words[i], lw = w.toLowerCase(), lws = stemLite(lw);
    let t = null;
    if (LEX.QWORD.has(lw)) t = 'PRON';
    else if (LEX.PRON.has(lw)) t = 'PRON';
    else if (LEX.AUX.has(lw)) t = 'AUX';
    else if (LEX.DET.has(lw)) t = 'DET';
    else if (LEX.PREP.has(lw)) t = 'PREP';
    else if (LEX.CONJ.has(lw)) t = 'CONJ';
    else if (LEX.ADV.has(lw)) t = 'ADV';
    else if (LEX.VERB.has(lw)) t = 'VERB';
    else if (LEX.VERB.has(lws)) t = 'VERB';
    else if (LEX.NOUN.has(lw) || LEX.NOUN.has(lws)) t = 'NOUN';
    else if (LEX.ADJ.has(lw)) t = 'ADJ';
    else if (/^\d+(\.\d+)?$/.test(w)) t = 'NUM';
    else if (/ly$/.test(lw) && lw.length > 4) t = 'ADV';
    else if (/(ful|ous|ive|able|ible|ish|less|esque|ical|istic)$/.test(lw) && lw.length > 5) t = 'ADJ';
    else if (/(tion|sion|ment|ness|ity|ship|hood|ance|ence|ism|ist|dom|ery|age|ology|ity)$/.test(lw) && lw.length > 5) t = 'NOUN';
    else if (/(ate|ify|ize|ise|fy|ish)$/.test(lw) && lw.length > 5 && !/[aeiou]{3}/.test(lw)) t = 'VERB';
    else if (/ing$/.test(lw) && lw.length > 5) t = 'VERB';
    else if (/ed$/.test(lw) && lw.length > 4) t = 'VERB';
    else if (/^[A-Z]/.test(w)) t = 'PROPN';
    else t = 'NOUN';
    tags[i] = t;
  }
  for (let i = 0; i < n; i++) {
    const lw = words[i].toLowerCase(), lws = stemLite(lw);
    if (tags[i] === 'NOUN' && lw !== lws && LEX.VERB.has(lws)) tags[i] = 'VERB';
    if (tags[i] === 'VERB' && LEX.NOUN.has(lw)) tags[i] = 'NOUN';
  }
  if (deep) {
    for (let i = 0; i < n; i++) {
      const prev = tags[i - 1], next = tags[i + 1];
      if (tags[i] === 'NOUN' && (next === 'NOUN' || next === 'PROPN') && (prev === 'DET' || prev === 'ADJ')) {
        if (!LEX.NOUN.has(words[i].toLowerCase()) && words[i].length <= 6) tags[i] = 'ADJ';
      }
      if (tags[i] === 'NOUN' && prev === 'NOUN' && (next === 'VERB' || next === 'AUX')) tags[i] = 'ADJ';
      if (tags[i] === 'VERB' && (prev === 'DET' || prev === 'ADJ') && next !== 'ADV') tags[i] = 'NOUN';
      if (tags[i] === 'ADJ' && (next === 'NOUN' || next === 'PROPN') === false && (prev === 'VERB' || prev === 'AUX')) tags[i] = 'NOUN';
    }
  }
  return tags;
}

/* compromise integration: same tag names, better accuracy, graceful fallback */
export function posTag(text, deep) {
  const nlp = pluginGlobal('pos');
  if (nlp) {
    try {
      const sentences = nlp(String(text)).json();
      const words = [], tags = [];
      for (const sen of sentences) {
        for (const t of (sen.terms || [])) {
          const raw = String(t.text || '').replace(/[^\w'-]/g, '');
          if (!raw) continue;
          words.push(raw);
      const tg = t.tags || [];
          let tag = 'NOUN';
          if (tg.includes('#Pronoun') || tg.includes('#QuestionWord')) tag = 'PRON';
          else if (tg.includes('#ProperNoun')) tag = 'PROPN';
          else if (tg.includes('#Copula')) tag = 'AUX';
          else if (tg.includes('#Verb')) tag = 'VERB';
          else if (tg.includes('#Adjective')) tag = 'ADJ';
          else if (tg.includes('#Adverb')) tag = 'ADV';
          else if (tg.includes('#Preposition')) tag = 'PREP';
          else if (tg.includes('#Conjunction')) tag = 'CONJ';
          else if (tg.includes('#Determiner') || tg.includes('#Article')) tag = 'DET';
          else if (tg.includes('#Value') || tg.includes('#Cardinal')) tag = 'NUM';
          else if (tg.includes('#Noun')) tag = 'NOUN';
          else if (tg.includes('#Uncertainty') || tg.includes('#Negative')) tag = 'ADV';
          tags.push(tag);
        }
      }
      if (words.length) return { words, tags, src: 'compromise' };
    } catch (e) { /* fall through */ }
  }
  const words = tokenizeWords(text);
  return { words, tags: tagWords(words, deep), src: 'builtin' };
}

export function findSubject(words, tags) {
  for (let i = 0; i < tags.length; i++) {
    if (tags[i] === 'VERB' || tags[i] === 'AUX') break;
    if (tags[i] === 'NOUN' || tags[i] === 'PROPN' || tags[i] === 'PRON') return words[i];
  }
  const first = tags.findIndex(t => t === 'NOUN' || t === 'PROPN' || t === 'PRON');
  return first >= 0 ? words[first] : null;
}
export function findVerb(words, tags) {
  const i = tags.findIndex(t => t === 'VERB' || t === 'AUX');
  return i >= 0 ? words[i] : null;
}
export function findObject(words, tags) {
  const vi = tags.findIndex(t => t === 'VERB' || t === 'AUX');
  for (let i = (vi >= 0 ? vi + 1 : 0); i < tags.length; i++) {
    if (tags[i] === 'NOUN' || tags[i] === 'PROPN') return words[i];
  }
  return null;
}

export function analyze(raw) {
  const t = String(raw || '').trim();
  const words = tokenizeWords(t);
  const tags = tagWords(words, false);
  const quoted = (t.match(/["“'‘]([^"”'’]{3,400})["”'’]/) || [])[1] || null;
  const numbers = (t.match(/-?\d+(?:\.\d+)?/g) || []).map(Number);
  const qm = /^ *(what|who|whom|whose|when|where|why|how|which|is|are|do|does|did|can|could|will|would|should|may|might|must|tell|name)\b/i.exec(t);
  const qword = qm ? qm[1].toLowerCase() : null;
  const seen = new Set();
  const keywords = [];
  for (const w of words) {
    const lw = w.toLowerCase();
    if (STOPWORDS.has(lw) || lw.length < 3 || /^\d/.test(lw)) continue;
    if (!seen.has(lw)) { seen.add(lw); keywords.push(lw); }
  }
  const capWords = words.filter((w, i) => i > 0 && /^[A-Z]/.test(w));
  return { raw: t, words, tags, quoted, numbers, qword, keywords, capWords };
}

/* ---------- fuzzy ---------- */
export function lev(a, b) {
  a = a || ''; b = b || '';
  const m = a.length, n = b.length;
  if (!m) return n; if (!n) return m;
  let prev = Array.from({ length: n + 1 }, (_, i) => i);
  for (let i = 1; i <= m; i++) {
    const cur = [i];
    for (let j = 1; j <= n; j++)
      cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
    prev = cur;
  }
  return prev[n];
}
export const levSim = (a, b) => 1 - lev(a, b) / Math.max(a.length, b.length, 1);

/* ---------- sentence split ---------- */
export function splitSentences(text) {
  const protectedText = String(text).replace(/(\d)\.(\d)/g, '$1\u0001$2');
  return (protectedText.match(/[^.!?\n]+[.!?]*/g) || [])
    .map(x => x.replace(/\u0001/g, '.').replace(/\s+/g, ' ').trim())
    .filter(x => x.length > 1);
}

/* ---------- CSV ---------- */
export function parseCSV(text) {
  const rows = [];
  let row = [], cur = '', q = false;
  const s = String(text);
  for (let i = 0; i < s.length; i++) {
    const c = s[i];
    if (q) {
      if (c === '"') { if (s[i + 1] === '"') { cur += '"'; i++; } else q = false; }
      else cur += c;
    } else if (c === '"') q = true;
    else if (c === ',') { row.push(cur); cur = ''; }
    else if (c === '\n' || c === '\r') {
      if (c === '\r' && s[i + 1] === '\n') i++;
      row.push(cur); cur = '';
      if (row.some(x => x !== '')) rows.push(row);
      row = [];
    } else cur += c;
  }
  row.push(cur);
  if (row.some(x => x !== '')) rows.push(row);
  return rows;
}

export function csvProfile(text) {
  const rows = parseCSV(text);
  if (!rows.length) return null;
  const headers = rows[0].map((h, i) => (h || ('col' + (i + 1))).trim());
  const data = rows.slice(1).filter(r => r.some(x => x !== ''));
  const cols = headers.map((name, ci) => {
    const vals = data.map(r => r[ci]);
    const nums = vals.map(v => parseFloat(String(v).replace(/[$,%\s]/g, ''))).filter(v => !isNaN(v));
    return { name, numeric: nums.length >= Math.max(1, vals.length * 0.8), values: nums, count: vals.length };
  });
  return { headers, rows: data, cols, rowCount: data.length };
}

/* ---------- TF-IDF index over knowledge docs ---------- */
export let IDX = { sig: '', sents: [], N: 0, df: new Map(), docs: [] };

export function tfMapOf(text) {
  const m = new Map();
  for (const w of tokenizeWords(text)) {
    const lw = w.toLowerCase();
    if (STOPWORDS.has(lw) || lw.length < 3 || /^\d/.test(lw)) continue;
    m.set(lw, (m.get(lw) || 0) + 1);
  }
  return m;
}

export function setDocs(docs) {
  const sig = (docs || []).map(d => d.id + ':' + d.name + ':' + (d.text || '').length).join('|');
  if (sig === IDX.sig) return;
  const sents = [];
  for (const d of docs || []) {
    if (d.type === 'csv') {
      const prof = csvProfile(d.text);
      if (prof) {
        sents.push({ d, text: 'CSV ' + d.name + ': ' + prof.headers.join(', '), tf: tfMapOf('CSV table ' + prof.headers.join(' ')) });
        prof.rows.slice(0, 2000).forEach((r, ri) => {
          const text = prof.headers.map((h, i) => h + ' is ' + (r[i] || 'unknown')).join('; ');
          sents.push({ d, text, tf: tfMapOf(text), csvRow: ri + 2 });
        });
      }
    } else {
      for (const s of splitSentences(d.text).slice(0, 2500)) {
        if (s.split(/\s+/).length >= 3) sents.push({ d, text: s, tf: tfMapOf(s) });
      }
    }
  }
  const df = new Map();
  for (const s of sents) for (const t of s.tf.keys()) df.set(t, (df.get(t) || 0) + 1);
  const N = Math.max(1, sents.length);
  for (const s of sents) {
    let mod = 0; s.w = new Map();
    for (const [t, f] of s.tf) {
      const idf = Math.log(1 + N / (df.get(t) || 1));
      const v = (1 + Math.log(f)) * idf;
      s.w.set(t, v); mod += v * v;
    }
    s.mod = Math.sqrt(mod) || 1;
  }
  IDX = { sig, sents, N, df, docs: docs || [] };
}

export function searchIndex(q, k, docIds?) {
  const qtf = tfMapOf(q);
  if (!qtf.size || !IDX.sents.length) return [];
  let qmod = 0; const qw = new Map();
  for (const [t, f] of qtf) {
    const idf = Math.log(1 + IDX.N / (IDX.df.get(t) || 1));
    const v = (1 + Math.log(f)) * idf;
    qw.set(t, v); qmod += v * v;
  }
  qmod = Math.sqrt(qmod) || 1;
  const scored = IDX.sents.filter(s => !docIds || docIds.includes(s.d.id)).map(s => {
    let dot = 0;
    for (const [t, v] of qw) { const sv = s.w.get(t); if (sv) dot += v * sv; }
    return { s, sim: dot / (qmod * s.mod) };
  });
  scored.sort((a, b) => b.sim - a.sim);
  return scored.slice(0, k || 3);
}

export function resolveDocsRef(a, ctx) {
  const docs = ((ctx.docs && ctx.docs.length) ? ctx.docs : (IDX.docs || [])).slice();
  if (!docs.length) return { docs: [], label: null };
  const t = a.raw.toLowerCase();
  const stem = n => n.toLowerCase().replace(/\.[a-z0-9]+$/, '');
  const byName = docs.filter(d => t.includes(d.name.toLowerCase()) || (stem(d.name).length > 2 && t.includes(stem(d.name))));
  if (byName.length && byName.length < docs.length) return { docs: byName, label: byName.map(d => d.name).join(', ') };
  if (byName.length === 1) return { docs: byName, label: byName[0].name };
  const ordM = t.match(/\b(first|second|third|1st|2nd|3rd|last|latest|previous|older)\s+(?:file|one|document|csv|upload)\b/);
  if (ordM) {
    const key = ordM[1];
    let d;
    if (key === 'last' || key === 'latest') d = docs[docs.length - 1];
    else if (key === 'first' || key === '1st') d = docs[0];
    else if (key === 'second' || key === '2nd') d = docs[1];
    else if (key === 'third' || key === '3rd') d = docs[2];
    else if (key === 'previous' || key === 'older') d = docs[Math.max(0, docs.length - 2)];
    if (d) return { docs: [d], label: d.name + ' (the ' + key + ' file)' };
  }
  const typeM = t.match(/\b(csv|spreadsheet|json|text|txt|markdown|md)\s+(?:file|document|one)\b/) || t.match(/\bthe\s+(csv|spreadsheet|json|text)\b/);
  if (typeM) {
    const wantCsv = ['csv', 'spreadsheet'].includes(typeM[1].toLowerCase());
    const byType = docs.filter(d => (d.type === 'csv') === wantCsv);
    if (byType.length && byType.length < docs.length) return { docs: byType, label: byType.map(d => d.name).join(', ') };
  }
  const aboutM = t.match(/\b(?:file|document|one)\s+(?:about|with|containing|called|named)\s+["']?([\w .-]+)/);
  if (aboutM) {
    const kw = aboutM[1].trim().toLowerCase();
    const hit = docs.filter(d => d.name.toLowerCase().includes(kw) || (kw.length > 3 && d.text.toLowerCase().includes(kw)));
    if (hit.length) return { docs: hit, label: hit.map(d => d.name).join(', ') };
  }
  return { docs, label: null };
}

export function docStats() {
  const names = [...new Set(IDX.sents.map(s => s.d.name))];
  return { docs: names.length, sentences: IDX.sents.length };
}

/* ---------- learned knowledge (teachable, localStorage) ---------- */
export const Learned = { facts: [], elements: [] };
export function saveLearned() {
  try { localStorage.setItem('aira-learned', JSON.stringify({ facts: Learned.facts, elements: Learned.elements })); } catch (e) { }
}
export function loadLearned() {
  try {
    const d = JSON.parse(localStorage.getItem('aira-learned') || '{}');
    if (d && Array.isArray(d.facts)) Learned.facts = d.facts;
    if (d && Array.isArray(d.elements)) {
      Learned.elements = d.elements;
      for (const e of d.elements) addElementToTables([e.sym, e.name, e.num, e.mass]);
    }
  } catch (e) { }
}
export function learnedFactLookup(key) {
  const k = String(key || '').toLowerCase().replace(/[?.!]/g, '').trim();
  if (!k) return null;
  let best = null;
  for (const f of Learned.facts) {
    const t = f.term.toLowerCase();
    if (t === k) return { fact: f, exact: true };
    if (t.includes(k) || k.includes(t)) best = best || { fact: f, exact: false };
  }
  return best;
}

/* ---------- built-in fact base (small, curated) ---------- */
export const FACTS = {
  'water': 'Water is **H₂O** — two hydrogen atoms bonded to one oxygen. At sea level it boils at **100 °C** and freezes at **0 °C**.',
  'speed of light': 'Light travels at exactly **299,792,458 m/s** (≈3×10⁸ m/s) in vacuum — nothing observed goes faster.',
  'gravity': 'Standard Earth gravity is **9.80665 m/s²** — the acceleration of free fall near the surface.',
  'pi': 'π ≈ **3.14159265358979**… the ratio of a circle’s circumference to its diameter.',
  'human bones': 'An adult human has **206 bones**; babies are born with around 270 which fuse over time.',
  'continents': 'There are **7 continents**: Africa, Antarctica, Asia, Australia, Europe, North America and South America.',
  'planets': 'Our solar system has **8 planets** — Mercury, Venus, Earth, Mars, Jupiter, Saturn, Uranus, Neptune (Pluto was reclassified as a dwarf planet in 2006).',
  'oceans': 'There are **5 named oceans**: Pacific, Atlantic, Indian, Southern and Arctic. The Pacific is the largest.',
  'speed of sound': 'Sound travels at about **343 m/s** in air at 20 °C (1,235 km/h).',
  'avogadro': 'Avogadro’s number is **6.02214076×10²³ mol⁻¹** — particles in one mole of a substance.',
  'absolute zero': 'Absolute zero is **−273.15 °C** (0 K) — the theoretical lowest possible temperature.',
  'light year': 'A light-year is the distance light covers in one year: about **9.4607×10¹² km**.',
  'dna': 'DNA (deoxyribonucleic acid) is the double-helix molecule that stores genetic instructions in living organisms.',
  'photosynthesis': 'Photosynthesis is how plants convert **CO₂ + H₂O + light → glucose + O₂** — chlorophyll captures the light.',
  'sun': 'The Sun is a G-type main-sequence star about **149.6 million km** away (1 AU), ~4.6 billion years old.',
  'moon': 'The Moon is Earth’s only natural satellite, about **384,400 km** away — it takes ~27.3 days to orbit us.',
  'mount everest': 'Mount Everest is the tallest mountain above sea level at **8,848.86 m**.',
  'newton laws': 'Newton’s three laws: (1) inertia — objects keep their motion unless forced, (2) **F = ma**, (3) every action has an equal and opposite reaction.',
  'boiling point of water': 'Water boils at **100 °C (212 °F)** at standard sea-level pressure; lower at altitude.',
  'melting point of ice': 'Ice melts at **0 °C (32 °F)** at standard pressure.',
  'h2o': 'H₂O is **water** — 2 hydrogens, 1 oxygen.',
  'formula of water': 'The formula of water is **H₂O**.',
  'chemical formula of water': 'The formula of water is **H₂O**.',
  'largest planet': 'Jupiter is the largest planet — over 11× Earth’s diameter.',
  'smallest planet': 'Mercury is the smallest planet in our solar system.',
  'hottest planet': 'Venus is the hottest planet (~465 °C surface) due to its runaway greenhouse effect.',
  'red planet': 'Mars is the “red planet” — iron oxide dust gives it the colour.',
  'programming': 'Programming is writing instructions a computer can execute. I myself am about ~1,500 lines of regex — it happens.',
  'regex': 'A regex (regular expression) is a pattern language for matching text — my entire brain, basically.',
  'india': 'India is a country in South Asia with **28 states and 8 union territories**, capital New Delhi, and 22 scheduled languages.',
  'internet': 'The internet is a global network of networks speaking TCP/IP; the web (HTTP) is one service on top of it.',
  'days in a week': 'There are **7 days** in a week.',
  'hours in a day': 'There are **24 hours** in a day.',
  'minutes in an hour': 'There are **60 minutes** in an hour.',
  'seconds in a minute': 'There are **60 seconds** in a minute.',
  'months in a year': 'There are **12 months** in a year.',
  'weeks in a year': 'A year has **52 weeks** (52.14 to be precise — hence leap years).',
  'days in a year': 'A common year has **365 days**; a leap year has **366** (Earth’s orbit ≈365.2422 days).',
  'teeth': 'Adults have **32 teeth** (including wisdom teeth); children have 20 baby teeth.',
  'great wall of china': 'The Great Wall of China is ~**21,196 km** long, built over ~2,000 years.',
  'eiffel tower': 'The Eiffel Tower is **330 m** tall (with antennas), built 1887–1889 in Paris.',
  'taj mahal': 'The Taj Mahal in Agra, India was built 1632–1653 by Mughal emperor Shah Jahan in memory of Mumtaz Mahal.',
  'common salt': 'Common table salt is **NaCl** — sodium chloride.',
  'table salt': 'Common table salt is **NaCl** — sodium chloride.',
  'acid': 'An acid is a substance that donates H⁺ ions (Arrhenius/Lowry-Bronsted); strong acids like HCl dissociate fully.',
  'base': 'A base is a substance that accepts H⁺ ions / donates OH⁻; bases neutralize acids to form salt + water.',
  'ph scale': 'The pH scale runs **0–14**: 7 is neutral, below 7 acidic, above 7 basic. pH = −log₁₀[H⁺].',
  'atom': 'An atom has a nucleus of protons (+) and neutrons (0), orbited by electrons (−). Proton count = atomic number = identity.',
  'mole': 'A mole is **6.02214076×10²³ particles** — the SI unit for amount of substance.',
};
export function factLookup(key) {
  const k = String(key || '').toLowerCase().replace(/[^\w\s]/g, ' ').replace(/\s+/g, ' ').trim()
    .replace(/^(the|a|an|is|of|what|who) /, '');
  const learned = learnedFactLookup(k);
  if (learned && learned.exact) return { text: learned.fact.def, conf: 0.9, source: 'you taught me' };
  if (FACTS[k]) return { text: FACTS[k], conf: 0.85 };
  for (const fk of Object.keys(FACTS)) {
    if (fk.length > 3 && (k.includes(fk) || fk.includes(k) && k.length > 3)) return { text: FACTS[fk], conf: 0.7 };
  }
  if (learned) return { text: learned.fact.def, conf: 0.6, source: 'you taught me' };
  return null;
}

/* ---------- element SEED (32) — deliberately small, teach the rest ---------- */
export const ELEMENTS = [
  ["H","Hydrogen",1,1.008],["He","Helium",2,4.0026],["Li","Lithium",3,6.94],["Be","Beryllium",4,9.0122],
  ["B","Boron",5,10.81],["C","Carbon",6,12.011],["N","Nitrogen",7,14.007],["O","Oxygen",8,15.999],
  ["F","Fluorine",9,18.998],["Ne","Neon",10,20.180],["Na","Sodium",11,22.990],["Mg","Magnesium",12,24.305],
  ["Al","Aluminium",13,26.982],["Si","Silicon",14,28.085],["P","Phosphorus",15,30.974],["S","Sulfur",16,32.06],
  ["Cl","Chlorine",17,35.45],["Ar","Argon",18,39.948],["K","Potassium",19,39.098],["Ca","Calcium",20,40.078],
  ["Fe","Iron",26,55.845],["Ni","Nickel",28,58.693],["Cu","Copper",29,63.546],["Zn","Zinc",30,65.38],
  ["Ag","Silver",47,107.87],["Sn","Tin",50,118.71],["Pt","Platinum",78,195.08],["Au","Gold",79,196.97],
  ["Hg","Mercury",80,200.59],["Pb","Lead",82,207.2],["W","Tungsten",74,183.84],["U","Uranium",92,238.03],
];
export const EL_BY_SYM = {};
export const EL_BY_NAME = {};
export const EL_BY_NUM = {};
export function addElementToTables(e) {
  EL_BY_SYM[e[0]] = e; EL_BY_NAME[e[1].toLowerCase()] = e; EL_BY_NUM[e[2]] = e;
}
ELEMENTS.forEach(addElementToTables);
export const SEED_ELEMENTS = ELEMENTS.slice();
export const EL_CATEGORY_SETS = {
  'alkali metal': new Set([3, 11, 19, 37, 55, 87]),
  'alkaline earth metal': new Set([4, 12, 20, 38, 56, 88]),
  'transition metal': new Set([21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48, 72, 73, 74, 75, 76, 77, 78, 79, 80, 104, 105, 106, 107, 108, 109, 110, 111, 112]),
  'metalloid': new Set([5, 14, 32, 33, 51, 52]),
  'halogen': new Set([9, 17, 35, 53, 85, 117]),
  'noble gas': new Set([2, 10, 18, 36, 54, 86, 118]),
  'nonmetal': new Set([1, 6, 7, 8, 15, 16, 34]),
  'lanthanide': new Set(rangeArr(57, 71)),
  'actinide': new Set(rangeArr(89, 103)),
  'post-transition metal': new Set([13, 31, 49, 50, 81, 82, 83, 84, 113, 114, 115, 116]),
};
export function rangeArr(a, b) { const r = []; for (let i = a; i <= b; i++) r.push(i); return r; }
export function elCategory(n) {
  for (const [cat, set] of Object.entries(EL_CATEGORY_SETS)) if (set.has(n)) return cat;
  return 'unknown';
}
export function findElement(word) {
  const lw = String(word).toLowerCase().replace(/[^a-z]/g, '');
  if (EL_BY_NAME[lw]) return EL_BY_NAME[lw];
  if (/^[a-z]{1,2}$/.test(lw)) {
    const cand = ELEMENTS.find(e => e[0].toLowerCase() === lw);
    if (cand) return cand;
  }
  return null;
}
export function learnElement(name, sym, num, mass) {
  sym = sym.charAt(0).toUpperCase() + sym.slice(1).toLowerCase();
  if (EL_BY_SYM[sym]) { const old = EL_BY_SYM[sym]; ELEMENTS.splice(ELEMENTS.indexOf(old), 1); }
  const e = [sym, name.charAt(0).toUpperCase() + name.slice(1), num, mass];
  addElementToTables(e);
  if (!Learned.elements.some(x => x.sym === sym)) Learned.elements.push({ sym, name, num, mass });
  saveLearned();
  return e;
}
export function unknownElementHint(name) {
  return '⚗️ I haven’t learned an element called “' + esc(name) + '” yet — my starter kit has ' + ELEMENTS.length +
    ' common elements. **Teach me:** `learn element: ' + esc(name.toLowerCase()) + ' Xy 74 183.84` (name, symbol, atomic number, mass) and I’ll know it forever.';
}
export function parseFormula(f) {
  let s = String(f).replace(/\s+/g, '');
  let mult = 1;
  const lm = s.match(/^(\d+(?:\.\d+)?)(?=[A-Z(])/);
  if (lm) { mult = parseFloat(lm[1]); s = s.slice(lm[0].length); }
  const stack = [{}];
  let i = 0;
  const re = /([A-Z][a-z]?)(\d*(?:\.\d+)?)|(\()|(\)|\])(\d*)|(\[)/;
  while (i < s.length) {
    const m = re.exec(s.slice(i));
    if (!m || m.index !== 0) return null;
    if (m[1]) {
      const el = EL_BY_SYM[m[1]];
      if (!el) return null;
      const n = m[2] ? parseFloat(m[2]) : 1;
      const top = stack[stack.length - 1];
      top[m[1]] = (top[m[1]] || 0) + n;
      i += m[0].length;
    } else if (m[3] || m[6]) {
      stack.push({});
      i += m[0].length;
    } else {
      const g = m[5] ? parseFloat(m[5] || '1') : 1;
      const grp = stack.pop();
      if (!stack.length) return null;
      const top = stack[stack.length - 1];
      for (const k in grp) top[k] = (top[k] || 0) + grp[k] * g;
      i += m[0].length;
    }
  }
  if (stack.length !== 1) return null;
  const counts = stack[0];
  if (!Object.keys(counts).length) return null;
  let mass = 0;
  for (const k in counts) mass += EL_BY_SYM[k][3] * counts[k];
  return { counts, mass: mass * mult, unknown: Object.keys(counts).filter(k => !EL_BY_SYM[k]) };
}

/* ---------- math (built-in steps; mathjs for power when CDN loaded) ---------- */
export function mathEvalSafe(expr) {
  const math = pluginGlobal('math');
  if (math) {
    try {
      const v = math.evaluate(String(expr));
      if (typeof v === 'number') return v;
      if (v && typeof v === 'object' && v.constructor && v.constructor.name === 'Unit') return null; // unit expr — let convert skill handle
      if (typeof v === 'boolean') return v ? 1 : 0;
      if (v && typeof v === 'object' && (v.entries || Array.isArray(v))) return null;
      return typeof v === 'number' ? v : null;
    } catch (e) { /* fall through */ }
  }
  try { return evalMath(expr); } catch (e) { return null; }
}
export function opSym(op) { return { '+': '+', '-': '−', '*': '×', '/': '÷', '%': 'mod', '^': '^' }[op] || op; }
export const dispTok = t => t.t === 'n' ? fmtNum(t.v) : (t.f || t.v);

export function prepInfix(arr) {
  const out = [];
  for (const t of arr) {
    const prev = out[out.length - 1];
    const prevVal = prev && (prev.t === 'n' || (prev.t === 'o' && prev.v === ')'));
    const curVal = (t.t === 'o' && t.v === '(') || t.t === 'id';
    if (prevVal && curVal) out.push({ t: 'o', v: '*' });
    if (t.t === 'id') {
      const n = t.v.toLowerCase();
      if (n in MATHCONST) out.push({ t: 'n', v: MATHCONST[n] });
      else out.push({ f: n });
    } else out.push(t);
  }
  return out;
}

export function flatReduce(arr, record) {
  const a = arr.slice();
  const steps = [];
  let guard = 0;
  while (a.length > 1) {
    if (++guard > 200) throw new Error('expression too deep');
    const fi = a.findIndex((t, i) => t.f && a[i + 1] && a[i + 1].t === 'n');
    if (fi >= 0 && (a[fi + 2] === undefined || !(a[fi + 2].t === 'o' && a[fi + 2].v === ','))) {
      const f = a[fi].f, val = MATHFN[f](a[fi + 1].v);
      if (record) steps.push(f + '(' + fmtNum(a[fi + 1].v) + ') = ' + fmtNum(val));
      a.splice(fi, 2, { t: 'n', v: val });
      continue;
    }
    const fi2 = a.findIndex((t, i) => t.f && a[i + 1] && a[i + 1].t === 'n' && a[i + 2] && a[i + 2].t === 'o' && a[i + 2].v === ',' && a[i + 3] && a[i + 3].t === 'n');
    if (fi2 >= 0) {
      const f = a[fi2].f, val = MATHFN[f](a[fi2 + 1].v, a[fi2 + 3].v);
      if (record) steps.push(f + '(' + fmtNum(a[fi2 + 1].v) + ', ' + fmtNum(a[fi2 + 3].v) + ') = ' + fmtNum(val));
      a.splice(fi2, 4, { t: 'n', v: val });
      continue;
    }
    const ui = a.findIndex(t => t.t === 'o' && t.v === 'u-');
    if (ui >= 0) {
      if (!a[ui + 1] || a[ui + 1].t !== 'n') throw new Error('bad expression');
      a.splice(ui, 2, { t: 'n', v: -a[ui + 1].v });
      continue;
    }
    let pick = -1, pc = 0;
    for (let i = 0; i < a.length; i++) {
      const t = a[i];
      if (t.t !== 'o') continue;
      const p = { '^': 3, '*': 2, '/': 2, '%': 2, '+': 1, '-': 1 }[t.v];
      if (p && p > pc) { pc = p; pick = i; }
      else if (p && p === pc && t.v === '^') { pick = i; }
    }
    if (pick < 1 || !a[pick + 1] || a[pick + 1].t !== 'n' || a[pick - 1].t !== 'n') throw new Error('bad expression');
    const x = a[pick - 1].v, y = a[pick + 1].v, op = a[pick].v;
    const val = op === '^' ? Math.pow(x, y) : op === '*' ? x * y : op === '/' ? x / y : op === '%' ? x % y : op === '+' ? x + y : x - y;
    if (record && pc > 0) steps.push(fmtNum(x) + ' ' + opSym(op) + ' ' + fmtNum(y) + ' = **' + fmtNum(val) + '**');
    a.splice(pick - 1, 3, { t: 'n', v: val });
  }
  if (a.length !== 1 || a[0].t !== 'n') throw new Error('bad expression');
  return { value: a[0].v, steps };
}

export function mathSteps(expr) {
  let arr = prepInfix(mathTokens(expr));
  const bracketSteps = [];
  let guard = 0;
  while (true) {
    const close = arr.findIndex(t => t.t === 'o' && t.v === ')');
    if (close < 0) break;
    if (++guard > 50) throw new Error('too complex');
    let open = -1;
    for (let i = close - 1; i >= 0; i--) if (arr[i].t === 'o' && arr[i].v === '(') { open = i; break; }
    if (open < 0) throw new Error('mismatched (');
    const sub = arr.slice(open + 1, close);
    const inner = flatReduce(sub, false);
    bracketSteps.push('( ' + sub.map(dispTok).join(' ') + ' ) → **' + fmtNum(inner.value) + '**');
    arr.splice(open, close - open + 1, { t: 'n', v: inner.value });
  }
  if (arr.some(t => t.t === 'o' && (t.v === '(' || t.v === ')'))) throw new Error('mismatched paren');
  const final = flatReduce(arr, true);
  return { value: final.value, bracketSteps, opSteps: final.steps };
}

export function parseLinearSide(s) {
  s = String(s).replace(/\s+/g, '').replace(/−/g, '-').replace(/\*/g, '');
  if (!s) return null;
  if (!/^[-+0-9x.()]+$/i.test(s)) return null;
  if (/[()]/.test(s)) return null;
  const terms = s.match(/[+-]?[^+-]+/g);
  if (!terms) return null;
  let a = 0, b = 0;
  for (const t of terms) {
    const m = t.match(/^([+-]?\d*\.?\d*)(x)?$/i);
    if (!m) return null;
    const coefStr = m[1];
    if (m[2]) {
      let c = coefStr === '' || coefStr === '+' ? 1 : coefStr === '-' ? -1 : parseFloat(coefStr);
      if (isNaN(c)) return null;
      a += c;
    } else {
      const v = parseFloat(coefStr);
      if (isNaN(v)) return null;
      b += v;
    }
  }
  return { a, b };
}
export function solveLinear(eq) {
  const parts = eq.split('=');
  if (parts.length !== 2) return null;
  const L = parseLinearSide(parts[0]), R = parseLinearSide(parts[1]);
  if (!L || !R) return null;
  const a = L.a - R.a, b = R.b - L.b;
  if (Math.abs(a) < 1e-12) return { infinite: Math.abs(b) < 1e-12, a, b };
  return { x: b / a, a, b };
}

/* ---------- unit conversion (mathjs first, table fallback) ---------- */
export const UNIT_DEFS = [
  ['length', 'm', { m: 1, meter: 1, meters: 1, metre: 1, metres: 1, km: 1000, kilometer: 1000, kilometers: 1000, kilometre: 1000, kilometres: 1000, cm: 0.01, centimeter: 0.01, centimeters: 0.01, mm: 0.001, millimeter: 0.001, millimeters: 0.001, um: 1e-6, micron: 1e-6, nm: 1e-9, nanometer: 1e-9, mi: 1609.344, mile: 1609.344, miles: 1609.344, yd: 0.9144, yard: 0.9144, yards: 0.9144, ft: 0.3048, foot: 0.3048, feet: 0.3048, in: 0.0254, inch: 0.0254, inches: 0.0254, nmi: 1852 }],
  ['mass', 'kg', { kg: 1, kilogram: 1, kilograms: 1, kilo: 1, kilos: 1, g: 0.001, gram: 0.001, grams: 0.001, mg: 1e-6, milligram: 1e-6, milligrams: 1e-6, t: 1000, tonne: 1000, tonnes: 1000, ton: 907.18474, tons: 907.18474, lb: 0.45359237, lbs: 0.45359237, pound: 0.45359237, pounds: 0.45359237, oz: 0.028349523, ounce: 0.028349523, ounces: 0.028349523, stone: 6.35029318 }],
  ['volume', 'l', { l: 1, liter: 1, liters: 1, litre: 1, litres: 1, ml: 0.001, milliliter: 0.001, milliliters: 0.001, gal: 3.785411784, gallon: 3.785411784, gallons: 3.785411784, qt: 0.946352946, quart: 0.946352946, quarts: 0.946352946, pt: 0.473176473, pint: 0.473176473, pints: 0.473176473, cup: 0.24, cups: 0.24, floz: 0.0295735296, m3: 1000 }],
  ['time', 's', { s: 1, sec: 1, secs: 1, second: 1, seconds: 1, ms: 0.001, millisecond: 0.001, milliseconds: 0.001, min: 60, mins: 60, minute: 60, minutes: 60, h: 3600, hr: 3600, hrs: 3600, hour: 3600, hours: 3600, day: 86400, days: 86400, week: 604800, weeks: 604800, month: 2629800, months: 2629800, year: 31557600, years: 31557600 }],
  ['data', 'MB', { b: 1 / 1048576, byte: 1 / 1048576, bytes: 1 / 1048576, kb: 1 / 1024, kilobyte: 1 / 1024, kilobytes: 1 / 1024, mb: 1, megabyte: 1, megabytes: 1, gb: 1024, gigabyte: 1024, gigabytes: 1024, tb: 1048576, terabyte: 1048576, terabytes: 1048576 }],
];
export const UNIT_MAP = {};
for (const [cat, , table] of UNIT_DEFS) for (const k in table) UNIT_MAP[k] = { cat, f: table[k] };

export function tryConvert(v, from, to) {
  from = String(from || '').toLowerCase().replace(/[^a-z]/g, '');
  to = String(to || '').toLowerCase().replace(/[^a-z]/g, '');
  const tf = { c: 'c', celsius: 'c', centigrade: 'c', f: 'f', fahrenheit: 'f', k: 'k', kelvin: 'k' }[from];
  const tt = { c: 'c', celsius: 'c', centigrade: 'c', f: 'f', fahrenheit: 'f', k: 'k', kelvin: 'k' }[to];
  if (tf && tt && tf !== tt) {
    let c = tf === 'c' ? v : tf === 'f' ? (v - 32) * 5 / 9 : v - 273.15;
    const out = tt === 'c' ? c : tt === 'f' ? c * 9 / 5 + 32 : c + 273.15;
    return { val: out, cat: 'temperature', from, to, note: 'temperature scale conversion' };
  }
  const uf = UNIT_MAP[from], ut = UNIT_MAP[to];
  if (!uf || !ut || uf.cat !== ut.cat) return null;
  return { val: v * uf.f / ut.f, cat: uf.cat, from, to, note: null };
}
export function tryConvertMJS(v, from, to) {
  const math = pluginGlobal('math');
  if (!math) return null;
  try {
    const r = math.evaluate(String(v) + ' ' + from + ' to ' + to);
    if (r && typeof r === 'object' && r.units) return r.toString();
  } catch (e) { }
  try {
    const u = math.unit(v, from).to(to);
    return math.format(u, { precision: 8 });
  } catch (e) { }
  return null;
}

/* ---------- sentiment ---------- */
export const POS_WORDS = new Set('good great awesome amazing excellent love like happy best wonderful fantastic brilliant nice beautiful perfect enjoy fun cool super glad proud calm safe win winning helpful generous kind delight joy smile laugh exciting epic legendary smooth solid recommend'.split(' '));
export const NEG_WORDS = new Set('bad worst hate angry sad terrible awful horrible poor broken fail failing pain hurt afraid scared ugly boring stress stressful anxious worried mad annoyed disappointing useless waste garbage crash slow late rude unfair'.split(' '));
export function sentimentOf(text) {
  let p = 0, n = 0;
  for (const w of tokenizeWords(text)) {
    if (POS_WORDS.has(w.toLowerCase())) p++;
    if (NEG_WORDS.has(w.toLowerCase())) n++;
  }
  const score = (p - n) / Math.max(1, p + n);
  return { pos: p, neg: n, score, label: score > 0.35 ? 'positive' : score < -0.35 ? 'negative' : 'neutral' };
}

/* ---------- response helpers ---------- */
export const fmtList = arr => arr.length <= 1 ? (arr[0] || '') : arr.slice(0, -1).join(', ') + ' and ' + arr[arr.length - 1];

export function trimVerb(md, v) {
  if (v !== 1) return md;
  const cut = md.split('\n\n---\n')[0];
  let lines = cut.split('\n').filter(l => !/^- 💡|^\*extra|^\*To get/.test(l));
  if (lines.length > 10) lines = lines.slice(0, 10);
  return lines.join('\n');
}

export function finish(md, conf, intent, P) {
  if (P.emoji === 0) md = md.replace(EMOJI_RE, '').replace(/ +/g, ' ');
  else if (P.emoji === 2) md = '✨ *' + intent + ' engine*' + '\n\n' + md;
  if (conf < P.hedge) md = '> 🤔 *Heads-up: my routing confidence here is only ' + Math.round(conf * 100) + '% — treat this as a best-effort pattern answer, not a verified fact.*\n\n' + md;
  md = trimVerb(md, P.verbosity);
  return { md, conf: Math.max(0.05, Math.min(0.97, conf)), intent };
}

export function targetText(a, afterWords) {
  if (a.quoted) return a.quoted;
  let t = a.raw;
  for (const w of afterWords || []) {
    const idx = t.toLowerCase().indexOf(' ' + w.toLowerCase() + ' ');
    if (idx >= 0) { t = t.slice(idx + w.length + 1); break; }
  }
  t = t.replace(/^[:"'\s]+/, '').replace(/[?.!]+$/, '');
  return t.trim();
}
export function factKey(raw) {
  return String(raw).replace(/^(?:how many|how much|what(?:'s| is| are)|which|who|when|where|name)\s*(?:is|are|was|were|does|do|did|the)?\s*/i, '').replace(/[?.!]*$/, '').trim();
}

/* ============================================================
   EXAMPLE DATASET (few-shot lookup) + naive Bayes + fuzzy NN
   ============================================================ */
export const EXAMPLES = [
  ['what is 15% of 80', 'percent'], ['15 percent of 200', 'percent'], ['25% off 1499', 'percent'],
  ['20 is what percent of 80', 'percent'], ['percentage increase from 50 to 75', 'percent'],
  ['what is 12 times 4', 'math'], ['calculate 2^10', 'math'], ['2 + 3 * 4', 'math'], ['sqrt of 144', 'math'],
  ['square root of 169', 'math'], ['compute 5 + 5', 'math'], ['evaluate 10 / 2', 'math'],
  ['solve 2x + 5 = 15', 'equation'], ['find x in 3x - 7 = 11', 'equation'], ['solve for x 4x = 20', 'equation'],
  ['convert 5 km to miles', 'convert'], ['30 c to f', 'convert'], ['how many meters in 5 km', 'convert'],
  ['convert 100 f to c', 'convert'], ['2 kg in pounds', 'convert'], ['convert 2 hours to minutes', 'convert'],
  ['find the nouns in the cat sat on the mat', 'grammar'], ['identify the pronouns in she loves him', 'grammar'],
  ['list the verbs in the sentence', 'grammar'], ['what part of speech is quickly', 'grammar'],
  ['tag the sentence the dog barked', 'grammar'], ['is fox a noun', 'grammar'], ['find the adjectives', 'grammar'],
  ['what is the subject of the cat ate fish', 'grammar-qa'], ['what is the object of the sentence', 'grammar-qa'],
  ['what is the main verb of the sentence', 'grammar-qa'],
  ['how many words in the cat sat', 'count'], ['how many r in strawberry', 'count'],
  ['how many vowels in beautiful', 'count'], ['count the letters in hello world', 'count'],
  ['is racecar a palindrome', 'palindrome'], ['check palindrome for level', 'palindrome'],
  ['are listen and silent anagrams', 'anagram'],
  ['what time is it', 'time'], ['current time', 'time'], ['what is the date today', 'date'], ['what day is it', 'date'],
  ['hello', 'greeting'], ['hi there', 'greeting'], ['hey', 'greeting'], ['good morning', 'greeting'], ['namaste', 'greeting'],
  ['thanks', 'thanks'], ['thank you', 'thanks'],
  ['who are you', 'identity'], ['what are you', 'identity'], ['are you a bot', 'identity'], ['who made you', 'identity'],
  ['what can you do', 'capabilities'], ['help me', 'capabilities'], ['what are your skills', 'capabilities'],
  ['molar mass of h2so4', 'chem-molar'], ['molecular weight of glucose', 'chem-molar'], ['formula weight of ca oh 2', 'chem-molar'],
  ['atomic number of gold', 'chem-element'], ['symbol for potassium', 'chem-element'],
  ['how many neutrons does carbon have', 'chem-element'], ['is gold a metal', 'chem-element'],
  ['is argon a noble gas', 'chem-element'], ['what elements are in h2so4', 'chem-element'],
  ['element with 26 protons', 'chem-element'],
  ['analyze the sentiment of i love this', 'sentiment'], ['sentiment of this is terrible', 'sentiment'],
  ['how positive is this text', 'sentiment'], ['tone of the message', 'sentiment'],
  ['summarize the file', 'summarize'], ['tldr', 'summarize'], ['key points of the document', 'summarize'],
  ['average of the temperature column', 'csv-stats'], ['mean of price', 'csv-stats'], ['max of age', 'csv-stats'],
  ['how many rows', 'csv-stats'], ['minimum of score', 'csv-stats'], ['sum of sales', 'csv-stats'],
  ['sha256 of hello', 'tool-hash'], ['hash of test123', 'tool-hash'], ['sha1 digest of abc', 'tool-hash'],
  ['encrypt hello with key hunter2', 'tool-aes'], ['decrypt this with password abc', 'tool-aes'],
  ['totp for jBSWY3DPEHPK3PXP', 'tool-totp'], ['generate a one time password code', 'tool-totp'],
  ['zip these files', 'tool-zip'], ['archive the attachments', 'tool-zip'], ['compress the files', 'tool-zip'],
  ['what does the file say about sodium', 'file-qa'], ['according to the document what is melting point', 'file-qa'],
  ['what is in the dataset about iron', 'file-qa'],
  ['what is love', 'define'], ['define gravity', 'define'], ['meaning of photosynthesis', 'define'],
  ['what is a prime number', 'define'], ['tell me about dna', 'define'],
  ['difference between acids and bases', 'compare'], ['compare cat and dog', 'compare'], ['x vs y', 'compare'],
  ['do you like coffee', 'opinion'], ['what is your favorite color', 'opinion'], ['your thoughts on ai', 'opinion'],
  ['why is the sky blue', 'whyhow'], ['how does photosynthesis work', 'whyhow'], ['why do cats purr', 'whyhow'],
  ['how does a computer work', 'whyhow'],
  ['name 3 planets', 'listgen'], ['list some animals', 'listgen'], ['give me 5 examples', 'listgen'],
  ['how many continents are there', 'facts'], ['how many days in a week', 'facts'], ['speed of light', 'facts'],
  ['learn prime number is only divisible by 1 and itself', 'learn'], ['remember that my name is raj', 'learn'],
  ['teach me that nacl is table salt', 'learn'], ['remember this fact', 'learn'],
  ['what is my name', 'memory'], ['do you remember my favorite color', 'memory'], ['what did i say about the deadline', 'memory'],
  ['do you know me', 'memory'],
  ['replace all cat with dog', 'findreplace'], ['find and replace foo with bar', 'findreplace'],
  ['replace the word acid with base in the text', 'findreplace'],
  ['make this a file', 'filegen'], ['convert this to csv', 'filegen'], ['save the result as a txt file', 'filegen'],
  ['download this as json', 'filegen'], ['export the output as markdown', 'filegen'],
  ['uppercase this text', 'textops'], ['make it lowercase', 'textops'], ['reverse the text', 'textops'],
  ['sort the lines', 'textops'], ['remove duplicate lines', 'textops'], ['capitalize the sentence', 'textops'],
  ['is sodium a metal in the file', 'yesno'], ['does the document mention gold', 'yesno'],
  ['is the number 7 prime', 'yesno'], ['did i say my name is raj', 'yesno'], ['is the value above 50', 'yesno'],
  ['hash this using sha512', 'tool-hash'], ['md5 of hello', 'tool-hash'], ['checksum for my file text', 'tool-hash'],
  ['encrypt "secret message" with password abc123', 'tool-aes'], ['using hunter2 as the key encrypt hi there', 'tool-aes'],
  ['decrypt this ENC1 payload with key xyz', 'tool-aes'], ['the password is swordfish encrypt hello', 'tool-aes'],
  ['8 digit totp for JBSWY3DPEHPK3PXP', 'tool-totp'], ['one time code every 60 seconds for JBSWY3DPEHPK3PXP', 'tool-totp'],
  ['zip the attachments and call it backup.zip', 'tool-zip'], ['make an archive of just the notes file', 'tool-zip'],
  ['what files do you have', 'files-list'], ['list my uploads', 'files-list'], ['what did i upload', 'files-list'],
  ['what does the second file say', 'file-qa'], ['what does elements.csv say about iron', 'file-qa'],
  ['average of price in the csv', 'csv-stats'], ['summarize the csv', 'summarize'], ['summarize the last file', 'summarize'],
];
export let EXIDX = null;
export function buildExamples() {
  const byIntent = {}; const vocab = new Set();
  for (const [t, i] of EXAMPLES) {
    const d = (byIntent[i] = byIntent[i] || { docs: 0, tf: {}, n: 0 });
    d.docs++;
    for (const w of tokenizeWords(t).map(x => x.toLowerCase()).filter(w => !STOPWORDS.has(w) && w.length > 1)) {
      d.tf[w] = (d.tf[w] || 0) + 1;
      d.n++; vocab.add(w);
    }
  }
  EXIDX = { byIntent, V: vocab.size, total: EXAMPLES.length };
}
export function contentTokens(text) {
  return tokenizeWords(text).map(x => x.toLowerCase()).filter(w => !STOPWORDS.has(w) && w.length > 1);
}
export function bayesScores(tokens) {
  if (!EXIDX) buildExamples();
  const out = {};
  for (const [intent, d] of Object.entries(EXIDX.byIntent)) {
    let s = Math.log(d.docs / EXIDX.total);
    for (const w of tokens) {
      const c = d.tf[w] || 0;
      if (c > 0) s += Math.log((c + 1) / (d.n + EXIDX.V));
    }
    out[intent] = s;
  }
  return out;
}
export function nearestExamples(text, k) {
  if (!EXIDX) buildExamples();
  const qt = new Set(contentTokens(text));
  const scored = EXAMPLES.map(([t, i]) => {
    const et = new Set(contentTokens(t));
    let inter = 0; for (const w of qt) if (et.has(w)) inter++;
    const jac = inter / (qt.size + et.size - inter || 1);
    const lev = levSim(text.toLowerCase(), t.toLowerCase());
    return { t, i, sim: 0.6 * jac + 0.4 * lev };
  });
  scored.sort((x, y) => y.sim - x.sim);
  return scored.slice(0, k || 3);
}
export function contextBoosts(ctx) {
  const b = {};
  const FILE_INTENTS = ['file-qa', 'csv-stats', 'summarize', 'yesno', 'textops', 'findreplace'];
  const nd = (ctx.newDocs || []).length, hd = (ctx.docs || []).length;
  if (nd) { b['file-qa'] = 0.34; b['csv-stats'] = 0.28; b['summarize'] = 0.22; b['yesno'] = 0.18; b['textops'] = 0.15; b['findreplace'] = 0.15; }
  else if (hd) { b['file-qa'] = 0.1; b['csv-stats'] = 0.08; b['summarize'] = 0.05; }
  return b;
}
export function boostNote(ctx) {
  const nd = (ctx.newDocs || []).length, hd = (ctx.docs || []).length;
  if (nd) return 'file uploaded — analysis intents boosted';
  if (hd) return hd + ' file(s) in knowledge base — file questions boosted';
  return null;
}
export function allQuotes(t) {
  const out = []; const re = /["\u201c'\u2018]([^"\u201d'\u2019]{1,600})["\u201d'\u2019]/g;
  let m; while ((m = re.exec(String(t)))) out.push(m[1]);
  return out;
}
export function routeIntent(a, ctx, P) {
  const tokens = a.keywords;
  const bs = bayesScores(tokens);
  const nn = nearestExamples(a.raw, 3);
  const bestEx = {};
  nn.forEach(x => { bestEx[x.i] = Math.max(bestEx[x.i] || 0, x.sim); });
  const cands = {};
  for (const s of SKILLS) {
    let r = 0;
    try { r = s.match(a, ctx) || 0; } catch (e) { }
    if (r > 0) cands[s.name] = { regex: Math.min(1, r * P.patternW), skill: s };
  }
  const maxB = Math.max(...Object.values(bs), -Infinity);
  let sumB = 0; const bnorm = {};
  for (const [i, v] of Object.entries(bs)) { bnorm[i] = Math.exp(v - maxB); sumB += bnorm[i]; }
  for (const i of Object.keys(bnorm)) bnorm[i] = sumB ? bnorm[i] / sumB : 0;
  for (const [i] of Object.entries(bestEx)) if (!cands[i]) cands[i] = { regex: 0, skill: SKILL_BY_NAME[i] };
  const ranked = Object.entries(cands).map(([i, c]) => ({
    intent: i, score: 0.55 * c.regex + 0.3 * (bnorm[i] || 0) + 0.15 * (bestEx[i] || 0),
    skill: c.skill, regex: c.regex, bayes: bnorm[i] || 0, ex: bestEx[i] || 0,
  }));
  const boosts = contextBoosts(ctx);
  for (const r of ranked) { r.boost = boosts[r.intent] || 0; r.score = Math.min(0.97, r.score + r.boost); }
  ranked.sort((x, y) => y.score - x.score);
  const sum = ranked.reduce((s2, r) => s2 + r.score, 0) || 1;
  ranked.forEach(r => r.p = r.score / sum);
  return { ranked, matched: nn[0] || null, tokens, shape: a.qword ? 'question-' + a.qword : 'statement', boostNote: boostNote(ctx) };
}

/* ---------- compound / conditional splitting ---------- */
export function splitCompound(text) {
  const parts = text.split(/\s+(?:and then|then|after that|next,?|following that)\s+/i);
  if (parts.length < 2) return null;
  const cleaned = parts.map(p => p.replace(/^[,.\s]+/, '').trim()).filter(p => p.split(/\s+/).length >= 1);
  if (cleaned.length < 2) return null;
  return cleaned.slice(0, 5);
}
export function splitIf(text) {
  const m = text.match(/^if\s+(.{3,200}?)\s+then\s+(.{3,300})$/i);
  return m ? [m[1], m[2]] : null;
}

/* ---------- unique "not capable" generator ---------- */
export const INCAP_OPENERS = [
  'my regex net came back empty for {T} —',
  'this is where my patterns hit their ceiling:',
  'I spun every rule I have at {T} and nothing caught:',
  'honest answer from a regex-brain:',
  'I have to wave a little white flag on {T}:',
  '{T} walks straight past all my pattern matchers —',
  'my token table has no hooks for {T}:',
];
export const INCAP_BODIES = [
  'it needs reasoning I can’t fake from word shapes alone',
  'the relationships it depends on aren’t in anything you’ve taught me or uploaded',
  'I can see the shape of the question but not the machinery behind it',
  'my grammar rules parse it fine — the *world knowledge* is what’s missing',
  'it’s the kind of thing that needs either a dataset or a definition I don’t hold',
  'no example in my lookup set resembles it closely enough to act on',
];
export const INCAP_CLOSERS = [
  'teach me in one line — `learn: {T} is …` — and I’ll use it from then on',
  'upload a text or CSV file about it, then ask again — I quote sources',
  'try giving me numbers, a quoted sentence, or a formula — those I can grind deterministically',
  'or split it into smaller questions; my skills are narrow but honest',
  'if you rephrase it closer to something I know, my odds improve a lot',
];
export function incapacityReply(a, ctx, P) {
  const topic = a.keywords.slice(0, 2).join(' ') || 'this';
  const taught = Learned.facts.length;
  const pickFrom = (arr, n) => arr[Math.floor(Math.random() * (P.creativity >= 2 ? arr.length : Math.min(n, arr.length)))];
  let md = '🤷 ' + pickFrom(INCAP_OPENERS, 2).replace(/\{T\}/g, '**' + esc(topic) + '**') + ' ' +
    pickFrom(INCAP_BODIES, 2) + '.\n\n';
  md += '**What I can do about it:**\n- ' + pickFrom(INCAP_CLOSERS, 2).replace(/\{T\}/g, topic) + '\n';
  if (taught > 0 && Math.random() < 0.6) md += '\n*You’ve taught me ' + taught + ' thing' + (taught === 1 ? '' : 's') + ' so far — one more wouldn’t hurt.* 😄';
  return finish(md, 0.08, 'not-capable', P);
}

/* ---------- fallback reasoning (mid confidence) ---------- */
export function fallbackAnswer(a, ctx, P) {
  const kw = a.keywords.slice(0, 4);
  const nouns = a.words.filter((w, i) => ['NOUN', 'PROPN'].includes(a.tags[i])).slice(0, 5);
  const topic = kw.slice(0, 2).join(' ') || a.raw.slice(0, 40);
  const hits = IDX.sents.length ? searchIndex(a.raw, 2) : [];
  let md = '🧠 **Let me reason about “' + esc(a.raw.slice(0, 70)) + '” out loud:**\n\n';
  let conf = 0.15;
  md += '**1. What you seem to be asking**\n' +
    (a.qword ? '- It’s a *' + a.qword + '*-question — ' + ({ what: 'you want a definition or description', who: 'you want a person or entity', when: 'you want a time', where: 'you want a place', why: 'you want a reason', how: 'you want a method' }[a.qword] || 'you want information') + '.\n' : '- It reads as a statement or open question.\n') +
    (nouns.length ? '- Key nouns I detected: ' + nouns.map(n => '**' + n + '**').join(', ') + ' — so the topic is probably **' + nouns[0].toLowerCase() + '**.\n' : '');
  if (hits.length && hits[0].sim > 0.1) {
    md += '\n**2. Closest match in what I’ve read** (*' + hits[0].s.d.name + '*):\n> ' + hits[0].s.text.slice(0, 300) + '\n';
    conf += Math.min(0.3, hits[0].sim);
  } else {
    md += '\n**2. Nothing in my sources** — my fact base and ' + (IDX.sents.length ? 'your ' + docStats().docs + ' file(s)' : 'your (empty) knowledge base') + ' don’t cover this yet.\n';
  }
  md += '\n**3. My pattern-based best guess**\n' +
    (kw[0] && kw[1]
      ? '- From common co-occurrence patterns, **' + kw[0] + '** and **' + kw[1] + '** tend to be related — most questions shaped like yours are about how one affects the other.'
      : '- Best guess: **' + esc(kw[0] || topic) + '** is the central concept here, and you likely want its ' + (a.qword || 'basic') + ' details.') + '\n' +
    '- If I had to bet with my regex gut: the answer involves ' + (kw[2] ? '*' + kw[2] + '*' : 'the context you’re working in') + ' more than it first appears.\n';
  md += '\n💡 **How to get a solid answer:** teach me (`learn: ' + esc(kw[0] || 'term') + ' is …`), upload a .txt/.md/.csv file on this topic and re-ask, or give me numbers / formulas / quoted sentences — that’s where my deterministic skills shine.';
  return finish(md, conf, 'best-effort', P);
}

