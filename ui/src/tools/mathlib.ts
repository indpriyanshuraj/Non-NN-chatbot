// aira · src/tools/mathlib.ts
// (auto-split from the single-file build; edit freely)

/* ---------- safe math evaluator (tokenizer + shunting-yard) ---------- */
export const MATHFN = {
  sqrt: Math.sqrt, cbrt: Math.cbrt, abs: Math.abs, ln: Math.log, log: x => Math.log10(x),
  sin: Math.sin, cos: Math.cos, tan: Math.tan, asin: Math.asin, acos: Math.acos, atan: Math.atan,
  exp: Math.exp, round: Math.round, floor: Math.floor, ceil: Math.ceil, sign: Math.sign,
  min: Math.min, max: Math.max, pow: Math.pow, atan2: Math.atan2, hypot: Math.hypot,
};
export const MATHARITY = { min: 2, max: 2, pow: 2, atan2: 2, hypot: 2 };
export const MATHCONST = { pi: Math.PI, e: Math.E, tau: 2 * Math.PI };

export function mathTokens(expr) {
  const toks = []; let i = 0;
  while (i < expr.length) {
    const c = expr[i];
    if (/\s/.test(c)) { i++; continue; }
    let m;
    if (m = /^([0-9]*\.?[0-9]+(?:[eE][+-]?[0-9]+)?)/.exec(expr.slice(i))) { toks.push({ t: 'n', v: parseFloat(m[1]) }); i += m[1].length; continue; }
    if (m = /^([A-Za-z_][A-Za-z_0-9]*)/.exec(expr.slice(i))) { toks.push({ t: 'id', v: m[1] }); i += m[1].length; continue; }
    if ('+-*/%^(),'.includes(c)) { toks.push({ t: 'o', v: c }); i++; continue; }
    throw new Error('unexpected character: "' + c + '"');
  }
  return toks;
}

export function evalMath(expr) {
  const toks = mathTokens(expr);
  if (!toks.length) throw new Error('empty expression');
  const PREC = { 'u-': 4, '^': 3, '*': 2, '/': 2, '%': 2, '+': 1, '-': 1 };
  const RIGHT = new Set(['^', 'u-']);
  const out = [], st = [];
  let prev = null;
  const isVal = p => p && (p.t === 'n' || p._const || (p.t === 'o' && p.v === ')'));
  for (const tk of toks) {
    if (tk.t === 'n') { out.push(tk.v); prev = tk; continue; }
    if (tk.t === 'id') {
      const n = tk.v.toLowerCase();
      if (n in MATHCONST) { tk._const = true; if (isVal(prev)) st.push({ o: '*' }); out.push(MATHCONST[n]); }
      else if (n in MATHFN) { tk._fn = true; st.push({ f: n }); }
      else throw new Error('unknown name: ' + tk.v);
      prev = tk; continue;
    }
    const v = tk.v;
    if (v === ',') {
      while (st.length && !(st[st.length - 1].o === '(')) out.push(st.pop());
      continue;
    }
    if (v === '(') { if (isVal(prev)) st.push({ o: '*' }); st.push({ o: '(' }); prev = tk; continue; }
    if (v === ')') {
      while (st.length && st[st.length - 1].o !== '(') out.push(st.pop());
      if (!st.length) throw new Error('mismatched ")"');
      st.pop();
      if (st.length && st[st.length - 1].f) out.push(st.pop());
      prev = tk; continue;
    }
    let op = v;
    if ((v === '-' || v === '+') && !isVal(prev)) {
      if (v === '+') { prev = tk; continue; }
      op = 'u-';
    }
    while (st.length) {
      const top = st[st.length - 1];
      if (top.o && top.o !== '(' && (PREC[top.o] > PREC[op] || (PREC[top.o] === PREC[op] && !RIGHT.has(op)))) out.push(st.pop());
      else break;
    }
    st.push({ o: op });
    prev = tk;
  }
  while (st.length) { const s = st.pop(); if (s.o === '(') throw new Error('mismatched "("'); out.push(s); }
  const vs = [];
  for (const it of out) {
    if (typeof it === 'number') { vs.push(it); continue; }
    if (it.f) {
      const a = MATHARITY[it.f] || 1, args = vs.splice(vs.length - a, a);
      if (args.length < a) throw new Error('missing arguments for ' + it.f);
      vs.push(MATHFN[it.f](...args)); continue;
    }
    if (it.o === 'u-') { const a = vs.pop(); if (a === undefined) throw new Error('bad expression'); vs.push(-a); continue; }
    const b = vs.pop(), a = vs.pop();
    if (a === undefined || b === undefined) throw new Error('bad expression');
    vs.push(it.o === '+' ? a + b : it.o === '-' ? a - b : it.o === '*' ? a * b : it.o === '/' ? a / b : it.o === '%' ? a % b : Math.pow(a, b));
  }
  if (vs.length !== 1 || typeof vs[0] !== 'number' || isNaN(vs[0])) throw new Error('bad expression');
  return vs[0];
}
export const fmtNum = x => !isFinite(x) ? String(x) : String(parseFloat(x.toPrecision(12)));

