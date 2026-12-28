// aira · src/engine/wordmath.ts
// (auto-split from the single-file build; edit freely)

import { $, I } from '../lib/utils.js';

/* ============================================================
   WORD PROBLEMS — natural-language arithmetic (semantic repr)
   ============================================================ */
/* ============================================================================
   WordMath — heuristic natural-language arithmetic word-problem solver.
   Pure JavaScript (ES2020): no DOM, no async, no neural nets, no deps.
   Defines exactly ONE global: `WordMath`, exposing `WordMath.trySolve(text)`.

   Pipeline: gates (reject non-word-problems) -> tokenise -> extract quantities
   (digits or English number words, with nearest following noun as entity)
   -> infer ONE operation from keyword/pattern rules -> answer or clarify.
   ============================================================================ */
export const WordMath = (function () {
  'use strict';

  /* ------------------------------------------------------------------ *
   * 1. Number vocabulary                                                *
   * ------------------------------------------------------------------ */
  const UNITS = {
    zero: 0, one: 1, two: 2, three: 3, four: 4, five: 5, six: 6, seven: 7,
    eight: 8, nine: 9, ten: 10, eleven: 11, twelve: 12, thirteen: 13,
    fourteen: 14, fifteen: 15, sixteen: 16, seventeen: 17, eighteen: 18,
    nineteen: 19, twenty: 20
  };
  const TENS = {
    thirty: 30, forty: 40, fifty: 50, sixty: 60, seventy: 70, eighty: 80,
    ninety: 90
  };
  // Multiplier words carry their own operand, e.g. "triple 7" = 3 * 7.
  const MULTIPLIERS = {
    twice: 2, double: 2, doubled: 2, triple: 3, tripled: 3, thrice: 3,
    quadruple: 4, half: 0.5
  };

  // Words never adopted as the counted entity of a quantity ("4 more" -> no entity).
  const NON_ENTITY = new Set((
    'the,a,an,and,or,of,in,on,at,for,to,from,with,by,is,are,was,were,be,been,' +
    'being,have,has,had,do,does,did,what,which,who,whom,when,where,why,how,' +
    'many,much,more,less,fewer,greater,bigger,larger,smaller,higher,lower,' +
    'than,then,now,there,here,this,that,these,those,it,its,they,them,i,you,' +
    'we,he,she,me,my,your,our,their,each,per,every,another,additional,added,' +
    'add,adds,total,totals,altogether,combined,combine,combines,all,' +
    'initially,initial,first,second,next,last,left,remaining,remain,remains,' +
    'gave,give,given,lost,spend,spent,shared,share,shares,split,divided,' +
    'divide,divides,among,between,equally,group,groups,times,twice,double,' +
    'triple,percent,change,paid,pay,bought,buy,buys,contains,contain,if,get,' +
    'got,find,some,still,only,just,also,so,his,her,into,out,off,start,' +
    'starts,make,makes,cost,costs,apiece,much,many,dozens'
  ).split(','));

  // Measurement units signal a unit-conversion request -> let another engine do it.
  const UNIT_RE = /\b(km|kms|kilometers?|kilometres?|cm|mm|meters?|metres?|miles?|kgs?|kilograms?|grams?|gms?|pounds?|lbs?|ounces?|liters?|litres?|gallons?|feet|foot|inches|inch|yards?|celsius|fahrenheit|mph|kmh|acres?|hectares?)\b/;

  function isNumWord(t) {
    return UNITS[t] !== undefined || TENS[t] !== undefined ||
      t === 'hundred' || t === 'thousand' || t === 'dozen';
  }

  /* ------------------------------------------------------------------ *
   * 2. Number parsing (digits or English words)                         *
   * ------------------------------------------------------------------ */
  // Read one number starting at toks[i]; returns {value, len, percent} or null.
  function readNumber(toks, i) {
    // Plain digits, optionally with a trailing % ("15%", "15 percent").
    const m = /^(\d+(?:\.\d+)?)(%?)$/.exec(toks[i]);
    if (m) {
      let percent = m[2] === '%';
      let len = 1;
      if (!percent && (toks[i + 1] === 'percent' || toks[i + 1] === '%')) {
        percent = true;
        len = 2;
      }
      return { value: parseFloat(m[1]), len: len, percent: percent };
    }
    // English number words: "twenty-five", "two thousand five hundred",
    // "a dozen", "one hundred and twenty" (the "and" only after a scale word).
    let total = 0, cur = 0, any = false, j = i;
    while (j < toks.length) {
      const t = toks[j];
      if (t === 'dozen') { cur = (cur || 1) * 12; any = true; j++; continue; }
      if ((t === 'a' || t === 'an') && toks[j + 1] === 'dozen') { j++; continue; }
      if (UNITS[t] !== undefined) { cur += UNITS[t]; any = true; j++; continue; }
      if (TENS[t] !== undefined) { cur += TENS[t]; any = true; j++; continue; }
      if (t === 'hundred') { cur = (cur || 1) * 100; any = true; j++; continue; }
      if (t === 'thousand') { total += (cur || 1) * 1000; cur = 0; any = true; j++; continue; }
      if (t === 'and' && cur > 0 && cur % 100 === 0 && isNumWord(toks[j + 1] || '')) { j++; continue; }
      break;
    }
    if (!any) return null;
    let len = j - i;
    let percent = false;
    if (toks[j] === 'percent') { percent = true; len++; }
    return { value: total + cur, len: len, percent: percent };
  }

  // Attach the nearest following noun-ish word as the entity ("12 apples").
  function findEntity(toks, from) {
    for (let k = from; k < Math.min(from + 4, toks.length); k++) {
      const t = toks[k];
      if (/^[a-z]{2,}$/.test(t) && !NON_ENTITY.has(t)) return t;
    }
    return null;
  }

  function extractQuantities(toks) {
    const qs = [];
    for (let i = 0; i < toks.length;) {
      const t = toks[i];
      const looksNumeric =
        /^\d+(\.\d+)?%?$/.test(t) || isNumWord(t) ||
        ((t === 'a' || t === 'an') && toks[i + 1] === 'dozen');
      if (looksNumeric) {
        const r = readNumber(toks, i);
        if (r && r.len > 0) {
          qs.push({
            value: r.value, idx: i, percent: !!r.percent,
            entity: findEntity(toks, i + r.len)
          });
          i += r.len;
          continue;
        }
      }
      i++;
    }
    return qs;
  }

  /* ------------------------------------------------------------------ *
   * 3. Small helpers                                                    *
   * ------------------------------------------------------------------ */
  function r6(x) { const v = Math.round(x * 1e6) / 1e6; return Object.is(v, -0) ? 0 : v; }
  function fmt(n) { return Number.isInteger(n) ? String(n) : String(r6(n)); }
  function qstr(q) { return fmt(q.value) + (q.entity ? ' ' + q.entity : ''); }
  function firstAfter(qs, idx) { for (const q of qs) if (q.idx > idx) return q; return null; }
  function lastBefore(qs, idx) { let r = null; for (const q of qs) if (q.idx < idx) r = q; return r; }

  function answered(op, quantities, unknown, value, interp, calc) {
    return {
      outcome: 'answered',
      repr: {
        intent: 'arithmetic',
        operation: op,
        quantities: quantities.map(function (q) {
          return { value: q.value, unit: null, entity: q.entity || null };
        }),
        unknown: unknown
      },
      value: value,
      md: '**Interpretation:** ' + interp + '\n**Calculation:** ' + calc +
           '\n**Result:** **' + fmt(value) + '**'
    };
  }

  /* ------------------------------------------------------------------ *
   * 4. Main entry point                                                 *
   * ------------------------------------------------------------------ */
  function trySolve(text) {
    if (typeof text !== 'string') return null;
    const lower = text.trim().toLowerCase();
    if (!lower) return null;

    /* Gates: hand symbolic expressions, conversions and plain chat elsewhere. */
    if (/[+*/^=()×÷]/.test(lower)) return null;         // "what is 2+3", "12 * (3+4)"
    if (/\d\s*-\s*\d/.test(lower)) return null;         // "7 - 4" as symbols
    if (/\bconvert\b/.test(lower)) return null;         // "convert 5 km to miles"
    if (UNIT_RE.test(lower)) return null;               // measurement units

    /* Tokenise. */
    const toks = lower
      .replace(/(\d),(\d{3})\b/g, '$1$2')               // thousands separators
      .replace(/['’]/g, '')
      .replace(/\.(?!\d)/g, '')                         // sentence periods
      .replace(/-/g, ' ')                               // "twenty-five"
      .replace(/,/g, ' ')
      .replace(/[^a-z0-9%. ]/g, ' ')
      .split(/\s+/)
      .filter(Boolean);

    const qs = extractQuantities(toks);
    if (qs.length === 0) return null;                   // "hello there", "why is the sky blue"

    /* -- single-operand imperative -> ask one focused clarifying question -- */
    if (qs.length === 1) {
      const imp = /^(add|subtract|multiply|divide)\b/.exec(lower);
      if (imp) {
        const v = fmt(qs[0].value);
        const questions = {
          add: 'Add ' + v + ' to what number?',
          subtract: 'Subtract ' + v + ' from what number?',
          multiply: 'Multiply ' + v + ' by what number?',
          divide: 'Divide ' + v + ' by what number?'
        };
        return { outcome: 'clarification_required', clarify: questions[imp[1]] };
      }
    }

    /* -- percent: "what percent is 12 of 48" -> 12 / 48 * 100 -- */
    if (/\bwhat percent/.test(lower) && qs.length >= 2) {
      const a = qs[0], b = qs[1];
      const v = r6(a.value / b.value * 100);
      return answered('division', [a, b], 'quotient', v,
        qstr(a) + ' is what percent of ' + qstr(b) + '.',
        fmt(a.value) + ' / ' + fmt(b.value) + ' * 100 = ' + fmt(v));
    }

    /* -- percent: "15% of 80" -> 15 / 100 * 80 -- */
    const pq = qs.find(function (q) { return q.percent; });
    if (pq) {
      const other = qs.find(function (q) { return q !== pq; });
      if (other && /\bof\b/.test(lower)) {
        const v = r6(pq.value / 100 * other.value);
        return answered('multiplication', [pq, other], 'result', v,
          'Finding ' + fmt(pq.value) + '% of ' + qstr(other) + '.',
          fmt(pq.value) + ' / 100 * ' + fmt(other.value) + ' = ' + fmt(v));
      }
    }

    /* -- multi-step: shopping change ("3 pens at 12 each, paid with 50") -- */
    if (/\bchange\b/.test(lower) && qs.length >= 3 &&
        /\b(each|per|apiece|cost|costs)\b/.test(lower)) {
      let paidTok = -1;
      for (const w of ['paid', 'pay', 'paying', 'tendered']) {
        const k = toks.indexOf(w);
        if (k !== -1) { paidTok = k; break; }
      }
      let paid = paidTok !== -1 ? firstAfter(qs, paidTok) : null;
      if (!paid) paid = qs[qs.length - 1];
      const rest = qs.filter(function (q) { return q !== paid; });
      if (rest.length >= 2) {
        const cost = r6(rest[0].value * rest[1].value);
        const v = r6(paid.value - cost);
        return answered('subtraction', qs, 'result', v,
          qstr(rest[0]) + ' at ' + fmt(rest[1].value) + ' each, paid with ' +
            qstr(paid) + ' — finding the change.',
          fmt(rest[0].value) + ' * ' + fmt(rest[1].value) + ' = ' + fmt(cost) +
            '; ' + fmt(paid.value) + ' - ' + fmt(cost) + ' = ' + fmt(v));
      }
    }

    /* -- comparison: "difference between X and Y" -- */
    if (/\bdifference\b/.test(lower) && /\bbetween\b/.test(lower) && qs.length >= 2) {
      const a = qs[0], b = qs[1];
      const v = r6(a.value - b.value);
      return answered('comparison', [a, b], 'difference', v,
        'Finding the difference between ' + qstr(a) + ' and ' + qstr(b) + '.',
        fmt(a.value) + ' - ' + fmt(b.value) + ' = ' + fmt(v));
    }

    /* -- comparison with "than": "7 fewer than 12", "how many more is 12 than 7" -- */
    const thanIdx = toks.indexOf('than');
    if (thanIdx !== -1) {
      const cmp = /\b(more|greater|bigger|larger|higher|less|fewer|smaller|lower)\b/.exec(lower);
      if (cmp) {
        const a = lastBefore(qs, thanIdx);   // quantity before "than"
        const b = firstAfter(qs, thanIdx);   // quantity after "than"
        if (a && b) {
          if (/(less|fewer|smaller|lower)/.test(cmp[1])) {
            // "7 fewer than 12" -> 12 - 7
            const v = r6(b.value - a.value);
            return answered('comparison', [a, b], 'difference', v,
              fmt(a.value) + ' fewer than ' + qstr(b) + ' — finding the difference.',
              fmt(b.value) + ' - ' + fmt(a.value) + ' = ' + fmt(v));
          }
          if (/\bhow\b|\bwhat\b/.test(lower)) {
            // "how many more is 12 than 7" -> 12 - 7
            const v = r6(a.value - b.value);
            return answered('comparison', [a, b], 'difference', v,
              'How much greater is ' + qstr(a) + ' than ' + qstr(b) + '.',
              fmt(a.value) + ' - ' + fmt(b.value) + ' = ' + fmt(v));
          }
          // "7 more than 12" -> 12 + 7
          const v = r6(a.value + b.value);
          return answered('addition', [a, b], 'total', v,
            fmt(a.value) + ' more than ' + qstr(b) + ' — finding the total.',
            fmt(a.value) + ' + ' + fmt(b.value) + ' = ' + fmt(v));
        }
      }
    }

    /* -- "take/subtract X from Y" -> Y - X -- */
    const verbIdx = toks.findIndex(function (t) {
      return /^(take|takes|took|subtract|subtracts)$/.test(t);
    });
    if (verbIdx !== -1 && toks.indexOf('from') > verbIdx) {
      const fromIdx = toks.indexOf('from');
      const sub = qs.find(function (q) { return q.idx > verbIdx && q.idx < fromIdx; });
      const from = qs.find(function (q) { return q.idx > fromIdx; });
      if (sub && from) {
        const v = r6(from.value - sub.value);
        return answered('subtraction', [from, sub], 'difference', v,
          'Taking ' + qstr(sub) + ' from ' + qstr(from) + '.',
          fmt(from.value) + ' - ' + fmt(sub.value) + ' = ' + fmt(v));
      }
    }
    if (toks.indexOf('minus') !== -1 && qs.length >= 2) {
      const v = r6(qs[0].value - qs[1].value);
      return answered('subtraction', [qs[0], qs[1]], 'difference', v,
        'Finding the difference of ' + qstr(qs[0]) + ' and ' + qstr(qs[1]) + '.',
        fmt(qs[0].value) + ' - ' + fmt(qs[1].value) + ' = ' + fmt(v));
    }

    /* -- loss / removal: "had 12, gave away 5", "lost 3, remaining?" -- */
    const LOSS_RE = /\b(lost|lose|loses|gave|give|given|spent|spend|spends|used|use|ate|eaten|sold|sell|sells|removed|remove|broke|break)\b/;
    if (LOSS_RE.test(lower) && qs.length >= 2 &&
        !/\b(share|shared|split|divide|divided|distribute)\b/.test(lower)) {
      const big = qs[0].value >= qs[1].value ? qs[0] : qs[1];   // original amount
      const rest = qs.filter(function (q) { return q !== big; });
      const taken = rest.reduce(function (s, q) { return s + q.value; }, 0);
      const v = r6(big.value - taken);
      return answered('subtraction', [big].concat(rest), 'remaining', v,
        'Starting with ' + qstr(big) + ' and taking away ' +
          rest.map(qstr).join(', ') + ' — how many remain?',
        fmt(big.value) + ' - ' + (rest.length > 1
          ? '(' + rest.map(function (q) { return fmt(q.value); }).join(' + ') + ')'
          : fmt(rest[0].value)) + ' = ' + fmt(v));
    }

    /* -- "how many groups of X in Y" -> Y / X -- */
    if (/\bgroups?\b/.test(lower) && toks.indexOf('of') !== -1 && qs.length >= 2) {
      const ofIdx = toks.indexOf('of');
      const qg = firstAfter(qs, ofIdx);
      const qtotal = qs.find(function (q) { return q !== qg; });
      if (qg && qtotal) {
        const v = r6(qtotal.value / qg.value);
        return answered('division', [qtotal, qg], 'quotient', v,
          'How many groups of ' + qstr(qg) + ' fit into ' + qstr(qtotal) + '.',
          fmt(qtotal.value) + ' / ' + fmt(qg.value) + ' = ' + fmt(v));
      }
    }

    /* -- division verbs: shared/split/divided among|between|by -- */
    if (/\b(share|shares|shared|sharing|split|splits|splitting|divide|divides|divided|dividing|distribute|distributed)\b/.test(lower) &&
        qs.length >= 2) {
      const v = r6(qs[0].value / qs[1].value);
      return answered('division', [qs[0], qs[1]], 'quotient', v,
        'Splitting ' + qstr(qs[0]) + ' equally among ' + qstr(qs[1]) + '.',
        fmt(qs[0].value) + ' / ' + fmt(qs[1].value) + ' = ' + fmt(v));
    }

    /* -- multiplication -- */
    for (const w in MULTIPLIERS) {
      if (toks.indexOf(w) !== -1 && qs.length >= 1) {
        const k = MULTIPLIERS[w];
        const v = r6(k * qs[0].value);
        return answered('multiplication', [qs[0]], 'product', v,
          'Multiplying ' + qstr(qs[0]) + ' by ' + fmt(k) + '.',
          fmt(k) + ' * ' + fmt(qs[0].value) + ' = ' + fmt(v));
      }
    }
    if (toks.indexOf('times') !== -1 && qs.length >= 2) {
      const v = r6(qs[0].value * qs[1].value);
      return answered('multiplication', [qs[0], qs[1]], 'product', v,
        'Finding the product of ' + qstr(qs[0]) + ' and ' + qstr(qs[1]) + '.',
        fmt(qs[0].value) + ' * ' + fmt(qs[1].value) + ' = ' + fmt(v));
    }
    if (/\bmultiply\b/.test(lower) && qs.length >= 2) {
      const v = r6(qs[0].value * qs[1].value);
      return answered('multiplication', [qs[0], qs[1]], 'product', v,
        'Multiplying ' + qstr(qs[0]) + ' by ' + qstr(qs[1]) + '.',
        fmt(qs[0].value) + ' * ' + fmt(qs[1].value) + ' = ' + fmt(v));
    }
    if (/\b(each|per|apiece)\b/.test(lower) && qs.length >= 2) {
      const v = r6(qs[0].value * qs[1].value);
      return answered('multiplication', [qs[0], qs[1]], 'product', v,
        qstr(qs[0]) + ' at ' + fmt(qs[1].value) + ' each — finding the total.',
        fmt(qs[0].value) + ' * ' + fmt(qs[1].value) + ' = ' + fmt(v));
    }

    /* -- addition cues: more/additional/another/combine/altogether/total -- */
    if (/\b(add|adds|added|adding|more|additional|another|plus|combine|combined|combines|altogether|total|sum|sums)\b/.test(lower) &&
        qs.length >= 2) {
      const sum = qs.reduce(function (s, q) { return s + q.value; }, 0);
      const v = r6(sum);
      return answered('addition', qs, 'total', v,
        'Combining ' + qs.map(qstr).join(', ') + ' to find the total.',
        qs.map(function (q) { return fmt(q.value); }).join(' + ') + ' = ' + fmt(v));
    }

    /* No rule matched -> not recognisable as a word problem. */
    return null;
  }

  return { trySolve: trySolve };
})();

/* -------------------------------------------------------------------- *
 * Self-test (Node only; the typeof guard keeps browsers safe).          *
 * -------------------------------------------------------------------- */
if (false) { // self-test stripped for the embedded copy
  // [text, expected] where expected = number | null | 'clarify'; optional 3rd = operation
  const CASES = [
    // Addition family (all must equal 11)
    ['I have 7 books and buy 4 more. How many are there now?', 11, 'addition'],
    ['There were seven books initially. Four additional books were added.', 11, 'addition'],
    ['Start with seven books and add another four.', 11, 'addition'],
    ['What do I get if I combine 7 and 4?', 11, 'addition'],
    ['A box contains 7 books and another box contains 4. Find the total.', 11, 'addition'],
    ['What do I get if I combine seven and four?', 11, 'addition'],
    // Subtraction / orientation
    ['Take 4 from 7', 3, 'subtraction'],
    ['subtract 3 from 10', 7, 'subtraction'],
    ['7 fewer than 12', 5, 'comparison'],
    ['12 is how much greater than 7?', 5, 'comparison'],
    ['How many more is 12 than 7', 5, 'comparison'],
    ['I had 10 apples and lost 3. How many remaining?', 7, 'subtraction'],
    ['I had 12 apples and gave away 5', 7, 'subtraction'],
    ['the difference between 12 and 5', 7, 'comparison'],
    // Multiplication
    ['5 boxes with 12 apples each', 60, 'multiplication'],
    ['12 apples per box, 5 boxes', 60, 'multiplication'],
    ['triple 7', 21, 'multiplication'],
    ['twice 15', 30, 'multiplication'],
    ['7 times 6', 42, 'multiplication'],
    ['multiply 3 by 4', 12, 'multiplication'],
    // Division
    ['20 shared equally between 4', 5, 'division'],
    ['split 20 among 4', 5, 'division'],
    ['48 divided among 6 kids', 8, 'division'],
    ['how many groups of 4 in 20', 5, 'division'],
    ['How many groups of four are in twenty?', 5, 'division'],
    // Percent
    ['15% of 80', 12, 'multiplication'],
    ['what is 15% of 80', 12, 'multiplication'],
    ['what percent is 12 of 48', 25, 'division'],
    // Multi-step
    ['I bought 3 pens at 12 each and paid with 50, how much change?', 14, 'subtraction'],
    // Clarification
    ['Add 5', 'clarify'],
    // Robustness extras
    ['I have a dozen eggs and buy 6 more, how many now?', 18, 'addition'],
    ['twenty-five apples and 10 more', 35, 'addition'],
    // Non-word-problems -> null
    ['hello there', null],
    ['convert 5 km to miles', null],
    ['what is 2+3', null],
    ['12 * (3+4)', null],
    ['why is the sky blue', null],
    ['tell me a joke', null],
    ['I have 7 books', null]
  ];

  let pass = 0, fail = 0;
  for (const [text, want, op] of CASES) {
    const r = WordMath.trySolve(text);
    let ok;
    if (want === 'clarify') {
      ok = !!r && r.outcome === 'clarification_required' &&
           typeof r.clarify === 'string' && r.clarify.length > 0;
    } else if (want === null) {
      ok = r === null;
    } else {
      ok = !!r && r.outcome === 'answered' &&
           typeof r.value === 'number' && Math.abs(r.value - want) < 1e-9 &&
           (!op || (r.repr && r.repr.operation === op)) &&
           typeof r.md === 'string' && r.md.indexOf('**Result:**') !== -1 &&
           Array.isArray(r.repr.quantities);
    }
    if (ok) { pass++; } else {
      fail++;
      console.log('FAIL: ' + text);
      console.log('  expected ' + JSON.stringify(want) + ', got ' + JSON.stringify(r));
    }
  }
  console.log(pass + ' passed, ' + fail + ' failed');
  if (fail > 0) process.exit(1);
}


