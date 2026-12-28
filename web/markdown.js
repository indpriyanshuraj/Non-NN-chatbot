// XSS-safe markdown renderer built strictly via DOM nodes (zero innerHTML).
// Supports: headings, paragraphs, blockquotes, lists, tables, underline,
// inline & block LaTeX math, native SVG Mermaid diagrams (flowchart & sequenceDiagram),
// and offline code syntax highlighting.

const SAFE_URL_PROTOCOLS = new Set(["http:", "https:"]);
const SVG_NS = "http://www.w3.org/2000/svg";

const LATEX_SYMBOLS = {
  alpha: "α", beta: "β", gamma: "γ", delta: "δ", epsilon: "ε", zeta: "ζ",
  eta: "η", theta: "θ", iota: "ι", kappa: "κ", lambda: "λ", mu: "μ",
  nu: "ν", xi: "ξ", pi: "π", rho: "ρ", sigma: "σ", tau: "τ",
  upsilon: "υ", phi: "φ", chi: "χ", psi: "ψ", omega: "ω",
  Alpha: "Α", Beta: "Β", Gamma: "Γ", Delta: "Δ", Theta: "Θ", Lambda: "Λ",
  Pi: "Π", Sigma: "Σ", Phi: "Φ", Psi: "Ψ", Omega: "Ω",
  times: "×", div: "÷", pm: "±", mp: "∓", cdot: "·", ast: "∗",
  leq: "≤", le: "≤", geq: "≥", ge: "≥", neq: "≠", ne: "≠", approx: "≈",
  equiv: "≡", propto: "∝", sim: "∼", infty: "∞", partial: "∂", nabla: "∇",
  sum: "∑", prod: "∏", int: "∫", forall: "∀", exists: "∃", in: "∈",
  notin: "∉", subset: "⊂", subseteq: "⊆", cup: "∪", cap: "∩",
  rightarrow: "→", to: "→", leftarrow: "←", Rightarrow: "⇒", Leftarrow: "⇐",
  leftrightarrow: "↔", Leftrightarrow: "⇔", ldots: "…", cdots: "⋯",
  degree: "°", deg: "°", therefore: "∴", because: "∵",
};

function readBracedGroup(src, start) {
  if (src[start] !== "{") {
    return { text: src[start] || "", end: Math.min(src.length, start + 1) };
  }
  let depth = 0;
  for (let i = start; i < src.length; i++) {
    if (src[i] === "{") depth++;
    else if (src[i] === "}") {
      depth--;
      if (depth === 0) return { text: src.slice(start + 1, i), end: i + 1 };
    }
  }
  return { text: src.slice(start + 1), end: src.length };
}

function renderLatexInto(parent, expr) {
  let i = 0;
  while (i < expr.length) {
    const ch = expr[i];
    if (ch === "^" || ch === "_") {
      const grp = readBracedGroup(expr, i + 1);
      const tag = document.createElement(ch === "^" ? "sup" : "sub");
      renderLatexInto(tag, grp.text);
      parent.appendChild(tag);
      i = grp.end;
      continue;
    }
    if (ch === "\\") {
      const cmdMatch = /^\\([A-Za-z]+|[{}$%_,; ])/.exec(expr.slice(i));
      if (!cmdMatch) {
        parent.appendChild(document.createTextNode(ch));
        i++;
        continue;
      }
      const cmd = cmdMatch[1];
      let nextIdx = i + cmdMatch[0].length;
      if (cmd === "frac" || cmd === "dfrac") {
        while (expr[nextIdx] === " ") nextIdx++;
        const num = readBracedGroup(expr, nextIdx);
        nextIdx = num.end;
        while (expr[nextIdx] === " ") nextIdx++;
        const den = readBracedGroup(expr, nextIdx);
        const frac = document.createElement("span");
        frac.className = "math-frac";
        const nSpan = document.createElement("span");
        nSpan.className = "math-num";
        renderLatexInto(nSpan, num.text);
        const dSpan = document.createElement("span");
        dSpan.className = "math-den";
        renderLatexInto(dSpan, den.text);
        frac.appendChild(nSpan);
        frac.appendChild(dSpan);
        parent.appendChild(frac);
        i = den.end;
        continue;
      }
      if (cmd === "sqrt") {
        while (expr[nextIdx] === " ") nextIdx++;
        const grp = readBracedGroup(expr, nextIdx);
        const wrap = document.createElement("span");
        wrap.className = "math-sqrt";
        const rad = document.createElement("span");
        rad.className = "math-rad";
        rad.textContent = "√";
        const body = document.createElement("span");
        body.className = "math-radicand";
        renderLatexInto(body, grp.text);
        wrap.appendChild(rad);
        wrap.appendChild(body);
        parent.appendChild(wrap);
        i = grp.end;
        continue;
      }
      if (cmd === "text" || cmd === "mathrm") {
        while (expr[nextIdx] === " ") nextIdx++;
        const grp = readBracedGroup(expr, nextIdx);
        const span = document.createElement("span");
        span.className = "math-text";
        span.textContent = grp.text;
        parent.appendChild(span);
        i = grp.end;
        continue;
      }
      if (cmd === "left" || cmd === "right") {
        i = nextIdx;
        continue;
      }
      if (LATEX_SYMBOLS[cmd]) {
        parent.appendChild(document.createTextNode(LATEX_SYMBOLS[cmd]));
      } else if ("{}$%_".includes(cmd)) {
        parent.appendChild(document.createTextNode(cmd));
      } else if (",; ".includes(cmd)) {
        parent.appendChild(document.createTextNode(" "));
      } else {
        parent.appendChild(document.createTextNode(cmd));
      }
      i = nextIdx;
      continue;
    }
    if (ch === "{" || ch === "}") {
      i++;
      continue;
    }
    parent.appendChild(document.createTextNode(ch));
    i++;
  }
}

function makeMathNode(expr, display = false) {
  const el = document.createElement(display ? "div" : "span");
  el.className = display ? "math-block" : "math-inline";
  el.setAttribute("aria-label", expr.trim());
  renderLatexInto(el, expr.trim());
  return el;
}

function svgEl(tag, attrs = {}) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    el.setAttribute(k, String(v));
  }
  return el;
}

function parseNodeToken(raw) {
  const s = raw.trim();
  let m;
  if ((m = /^([A-Za-z0-9_]+)\s*\(\[([^\]]+)\]\)$/.exec(s))) return { id: m[1], label: m[2].trim(), shape: "pill" };
  if ((m = /^([A-Za-z0-9_]+)\s*\[([^\]]+)\]$/.exec(s))) return { id: m[1], label: m[2].trim(), shape: "rect" };
  if ((m = /^([A-Za-z0-9_]+)\s*\(([^)]+)\)$/.exec(s))) return { id: m[1], label: m[2].trim(), shape: "round" };
  if ((m = /^([A-Za-z0-9_]+)\s*\{([^}]+)\}$/.exec(s))) return { id: m[1], label: m[2].trim(), shape: "diamond" };
  const clean = s.replace(/^["']|["']$/g, "");
  return { id: clean, label: clean, shape: "rect" };
}

function renderMermaidFlowchart(src) {
  const lines = src.split("\n").map((l) => l.trim()).filter((l) => l && !l.startsWith("%%"));
  const header = lines[0] || "";
  const dirMatch = /^(?:flowchart|graph)\s+(TD|TB|LR|RL|BT)/i.exec(header);
  if (!dirMatch) return null;
  const isLR = /^LR|RL$/i.test(dirMatch[1]);
  const nodes = new Map();
  const edges = [];
  const edgeRe = /^(.+?)\s*(-->|\-\.\->|==>)\s*(?:\|([^|]+)\|\s*)?(.+)$/;

  for (let i = 1; i < lines.length; i++) {
    const em = edgeRe.exec(lines[i]);
    if (em) {
      const a = parseNodeToken(em[1]);
      const b = parseNodeToken(em[4]);
      if (!nodes.has(a.id)) nodes.set(a.id, a);
      if (!nodes.has(b.id)) nodes.set(b.id, b);
      edges.push({ from: a.id, to: b.id, style: em[2], label: (em[3] || "").trim() });
    } else if (/^[A-Za-z0-9_]+[\[\(\{]/.test(lines[i])) {
      const n = parseNodeToken(lines[i]);
      if (!nodes.has(n.id)) nodes.set(n.id, n);
    }
  }
  if (nodes.size === 0) return null;

  // Assign topological layers via BFS.
  const ids = [...nodes.keys()];
  const indeg = new Map(ids.map((id) => [id, 0]));
  const adj = new Map(ids.map((id) => [id, []]));
  for (const e of edges) {
    adj.get(e.from)?.push(e.to);
    indeg.set(e.to, (indeg.get(e.to) || 0) + 1);
  }
  const layer = new Map();
  const q = ids.filter((id) => (indeg.get(id) || 0) === 0);
  for (const id of q) layer.set(id, 0);
  let qi = 0;
  while (qi < q.length) {
    const u = q[qi++];
    for (const v of adj.get(u) || []) {
      const nextL = Math.min(ids.length, (layer.get(u) || 0) + 1);
      if (!layer.has(v) || (layer.get(v) < nextL && nextL < ids.length)) {
        layer.set(v, nextL);
        q.push(v);
      }
    }
  }
  for (const id of ids) if (!layer.has(id)) layer.set(id, 0);

  const buckets = new Map();
  for (const id of ids) {
    const l = layer.get(id);
    if (!buckets.has(l)) buckets.set(l, []);
    buckets.get(l).push(id);
  }
  const maxLayer = Math.max(...buckets.keys());
  const boxW = 148;
  const boxH = 44;
  const gapX = 56;
  const gapY = 58;
  const pad = 24;
  const maxInLayer = Math.max(...[...buckets.values()].map((b) => b.length));

  const pos = new Map();
  for (const [l, list] of buckets.entries()) {
    list.forEach((id, idx) => {
      const offset = (maxInLayer - list.length) / 2;
      if (isLR) {
        pos.set(id, { x: pad + l * (boxW + gapX), y: pad + (idx + offset) * (boxH + gapY) });
      } else {
        pos.set(id, { x: pad + (idx + offset) * (boxW + gapX), y: pad + l * (boxH + gapY) });
      }
    });
  }

  const width = pad * 2 + (isLR ? (maxLayer + 1) * boxW + maxLayer * gapX : maxInLayer * boxW + (maxInLayer - 1) * gapX);
  const height = pad * 2 + (isLR ? maxInLayer * boxH + (maxInLayer - 1) * gapY : (maxLayer + 1) * boxH + maxLayer * gapY);

  const svg = svgEl("svg", {
    viewBox: `0 0 ${Math.max(220, width)} ${Math.max(100, height)}`,
    class: "mermaid-svg",
    role: "img",
    "aria-label": "Mermaid flowchart diagram",
  });
  const defs = svgEl("defs");
  const marker = svgEl("marker", { id: "mm-arrow", viewBox: "0 0 10 10", refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: "auto-start-reverse" });
  marker.appendChild(svgEl("path", { d: "M 0 0 L 10 5 L 0 10 z", class: "mm-arrow-head" }));
  defs.appendChild(marker);
  svg.appendChild(defs);

  for (const e of edges) {
    const p1 = pos.get(e.from);
    const p2 = pos.get(e.to);
    if (!p1 || !p2) continue;
    const x1 = isLR ? p1.x + boxW : p1.x + boxW / 2;
    const y1 = isLR ? p1.y + boxH / 2 : p1.y + boxH;
    const x2 = isLR ? p2.x : p2.x + boxW / 2;
    const y2 = isLR ? p2.y + boxH / 2 : p2.y;
    const lineAttrs = { x1, y1, x2, y2, class: "mm-edge", "marker-end": "url(#mm-arrow)" };
    if (e.style === "-.->") lineAttrs["stroke-dasharray"] = "5 4";
    if (e.style === "==>") lineAttrs["stroke-width"] = "2.6";
    svg.appendChild(svgEl("line", lineAttrs));
    if (e.label) {
      const lbl = svgEl("text", { x: (x1 + x2) / 2, y: (y1 + y2) / 2 - 6, "text-anchor": "middle", class: "mm-edge-label" });
      lbl.textContent = e.label.slice(0, 26);
      svg.appendChild(lbl);
    }
  }

  for (const [id, n] of nodes.entries()) {
    const p = pos.get(id);
    if (!p) continue;
    if (n.shape === "diamond") {
      const cx = p.x + boxW / 2;
      const cy = p.y + boxH / 2;
      svg.appendChild(svgEl("polygon", {
        points: `${cx},${p.y - 6} ${p.x + boxW + 6},${cy} ${cx},${p.y + boxH + 6} ${p.x - 6},${cy}`,
        class: "mm-node mm-diamond",
      }));
    } else {
      const rx = n.shape === "pill" ? 22 : n.shape === "round" ? 12 : 6;
      svg.appendChild(svgEl("rect", { x: p.x, y: p.y, width: boxW, height: boxH, rx, class: "mm-node" }));
    }
    const txt = svgEl("text", { x: p.x + boxW / 2, y: p.y + boxH / 2 + 5, "text-anchor": "middle", class: "mm-node-label" });
    txt.textContent = n.label.length > 22 ? n.label.slice(0, 20) + "…" : n.label;
    svg.appendChild(txt);
  }
  return svg;
}

function renderMermaidSequence(src) {
  const lines = src.split("\n").map((l) => l.trim()).filter((l) => l && !l.startsWith("%%"));
  if (!/^sequenceDiagram$/i.test(lines[0] || "")) return null;
  const participants = [];
  const messages = [];
  const ensure = (name) => {
    const clean = name.trim();
    if (clean && !participants.includes(clean)) participants.push(clean);
  };
  for (let i = 1; i < lines.length; i++) {
    const pm = /^participant\s+(.+)$/i.exec(lines[i]);
    if (pm) { ensure(pm[1]); continue; }
    const mm = /^(.+?)\s*(->>|-->>|->|-->)\s*(.+?)\s*:\s*(.*)$/.exec(lines[i]);
    if (mm) {
      ensure(mm[1]);
      ensure(mm[3]);
      messages.push({ from: mm[1].trim(), to: mm[3].trim(), arrow: mm[2], text: mm[4].trim() });
    }
  }
  if (!participants.length) return null;
  const colW = 148;
  const rowH = 42;
  const topY = 58;
  const width = Math.max(280, participants.length * colW + 40);
  const height = topY + Math.max(2, messages.length) * rowH + 44;
  const svg = svgEl("svg", { viewBox: `0 0 ${width} ${height}`, class: "mermaid-svg", role: "img", "aria-label": "Mermaid sequence diagram" });
  const defs = svgEl("defs");
  const marker = svgEl("marker", { id: "mm-seq-arrow", viewBox: "0 0 10 10", refX: 9, refY: 5, markerWidth: 7, markerHeight: 7, orient: "auto-start-reverse" });
  marker.appendChild(svgEl("path", { d: "M 0 0 L 10 5 L 0 10 z", class: "mm-arrow-head" }));
  defs.appendChild(marker);
  svg.appendChild(defs);

  const cx = (name) => 20 + colW / 2 + participants.indexOf(name) * colW;
  for (const p of participants) {
    const x = cx(p);
    svg.appendChild(svgEl("rect", { x: x - 52, y: 14, width: 104, height: 32, rx: 6, class: "mm-node" }));
    const t = svgEl("text", { x, y: 35, "text-anchor": "middle", class: "mm-node-label" });
    t.textContent = p.slice(0, 14);
    svg.appendChild(t);
    svg.appendChild(svgEl("line", { x1: x, y1: 46, x2: x, y2: height - 18, class: "mm-lifeline" }));
  }
  messages.forEach((m, idx) => {
    const y = topY + 20 + idx * rowH;
    const x1 = cx(m.from);
    const x2 = cx(m.to);
    const attrs = { x1, y1: y, x2, y2: y, class: "mm-edge", "marker-end": "url(#mm-seq-arrow)" };
    if (m.arrow.startsWith("--")) attrs["stroke-dasharray"] = "5 4";
    svg.appendChild(svgEl("line", attrs));
    const t = svgEl("text", { x: (x1 + x2) / 2, y: y - 7, "text-anchor": "middle", class: "mm-edge-label" });
    t.textContent = m.text.slice(0, 32);
    svg.appendChild(t);
  });
  return svg;
}

function makeMermaidBlock(src) {
  const wrap = document.createElement("div");
  wrap.className = "mermaid-block";
  const head = document.createElement("div");
  head.className = "code-header";
  head.textContent = "Mermaid diagram";
  wrap.appendChild(head);
  const svg = renderMermaidFlowchart(src) || renderMermaidSequence(src);
  if (svg) {
    wrap.appendChild(svg);
  } else {
    const pre = document.createElement("pre");
    const code = document.createElement("code");
    code.textContent = src;
    pre.appendChild(code);
    wrap.appendChild(pre);
  }
  return wrap;
}

const SYNTAX_KEYWORDS = new Set([
  "def", "class", "return", "import", "from", "as", "if", "elif", "else", "for", "while",
  "break", "continue", "try", "except", "finally", "with", "yield", "lambda", "async", "await",
  "pass", "raise", "and", "or", "not", "in", "is", "True", "False", "None",
  "const", "let", "var", "function", "export", "default", "new", "typeof", "throw", "catch",
  "true", "false", "null", "undefined", "SELECT", "FROM", "WHERE", "INSERT", "INTO", "VALUES",
  "UPDATE", "SET", "DELETE", "CREATE", "TABLE", "JOIN", "ORDER", "BY", "LIMIT", "GROUP",
  "select", "from", "where", "insert", "update", "delete", "create", "table", "echo", "fi", "then",
]);

function highlightCodeInto(codeEl, text, lang) {
  const l = (lang || "").toLowerCase();
  if (l === "json") {
    const tokRe = /("(?:\\.|[^"\\])*"\s*:|"(?:\\.|[^"\\])*"|\b(?:true|false|null)\b|-?\d+(?:\.\d+)?)/g;
    let last = 0;
    let m;
    while ((m = tokRe.exec(text)) !== null) {
      if (m.index > last) codeEl.appendChild(document.createTextNode(text.slice(last, m.index)));
      const span = document.createElement("span");
      const t = m[0];
      if (t.endsWith(":")) span.className = "tok-key";
      else if (t.startsWith('"')) span.className = "tok-str";
      else if (/^(true|false|null)$/.test(t)) span.className = "tok-kw";
      else span.className = "tok-num";
      span.textContent = t;
      codeEl.appendChild(span);
      last = tokRe.lastIndex;
    }
    if (last < text.length) codeEl.appendChild(document.createTextNode(text.slice(last)));
    return;
  }

  const tokRe = /(#[^\n]*|\/\/[^\n]*|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`|\b\d+(?:\.\d+)?\b|\b[A-Za-z_][A-Za-z0-9_]*\b)/g;
  let last = 0;
  let m;
  while ((m = tokRe.exec(text)) !== null) {
    if (m.index > last) codeEl.appendChild(document.createTextNode(text.slice(last, m.index)));
    const t = m[0];
    let cls = "";
    if (t.startsWith("#") && l !== "css") cls = "tok-com";
    else if (t.startsWith("//")) cls = "tok-com";
    else if (t.startsWith('"') || t.startsWith("'") || t.startsWith("`")) cls = "tok-str";
    else if (/^\d/.test(t)) cls = "tok-num";
    else if (SYNTAX_KEYWORDS.has(t)) cls = "tok-kw";
    if (cls) {
      const span = document.createElement("span");
      span.className = cls;
      span.textContent = t;
      codeEl.appendChild(span);
    } else {
      codeEl.appendChild(document.createTextNode(t));
    }
    last = tokRe.lastIndex;
  }
  if (last < text.length) codeEl.appendChild(document.createTextNode(text.slice(last)));
}

function makeCodeBlock(lang, src) {
  if ((lang || "").trim().toLowerCase() === "mermaid") {
    return makeMermaidBlock(src);
  }
  const wrap = document.createElement("div");
  wrap.className = "code-block";
  if (lang) {
    const head = document.createElement("div");
    head.className = "code-header";
    head.textContent = lang.trim();
    wrap.appendChild(head);
  }
  const pre = document.createElement("pre");
  const code = document.createElement("code");
  if (lang) code.className = `language-${lang.trim().toLowerCase()}`;
  highlightCodeInto(code, src, lang);
  pre.appendChild(code);
  wrap.appendChild(pre);
  return wrap;
}

function appendInline(parent, text) {
  // Tokenize inline code, inline LaTeX math ($...$ or \(...\)), bold+italic, bold, underline, italic, and links safely.
  const pattern = /(`[^`\n]+`|\\\([^)\n]+\\\)|\$(?!\s)(?=[^$\n]*[\\^_A-Za-z+\-*/=<>])[^$\n]{1,120}(?<!\s)\$|\*\*\*[^*\n]+\*\*\*|\*\*[^*\n]+\*\*|__[^_\n]+__|\*[^*\n]+\*|\[[^\]\n]+\]\(([^)\s]+)\))/g;
  let lastIndex = 0;
  let match;
  while ((match = pattern.exec(text)) !== null) {
    if (match.index > lastIndex) {
      parent.appendChild(document.createTextNode(text.slice(lastIndex, match.index)));
    }
    const token = match[0];
    if (token.startsWith("`") && token.endsWith("`")) {
      const el = document.createElement("code");
      el.textContent = token.slice(1, -1);
      parent.appendChild(el);
    } else if (token.startsWith("\\(") && token.endsWith("\\)")) {
      parent.appendChild(makeMathNode(token.slice(2, -2), false));
    } else if (token.startsWith("$") && token.endsWith("$")) {
      // Avoid currency pairs like "$5 and $10" (plain digits/spaces only).
      const inner = token.slice(1, -1);
      if (/^\d[\d,.]*\s+(?:and|to|or)\s+/i.test(inner)) {
        parent.appendChild(document.createTextNode(token));
      } else {
        parent.appendChild(makeMathNode(inner, false));
      }
    } else if (token.startsWith("***") && token.endsWith("***")) {
      const strong = document.createElement("strong");
      const em = document.createElement("em");
      em.textContent = token.slice(3, -3);
      strong.appendChild(em);
      parent.appendChild(strong);
    } else if (token.startsWith("**") && token.endsWith("**")) {
      const el = document.createElement("strong");
      el.textContent = token.slice(2, -2);
      parent.appendChild(el);
    } else if (token.startsWith("__") && token.endsWith("__")) {
      const el = document.createElement("u");
      el.textContent = token.slice(2, -2);
      parent.appendChild(el);
    } else if (token.startsWith("*") && token.endsWith("*")) {
      const el = document.createElement("em");
      el.textContent = token.slice(1, -1);
      parent.appendChild(el);
    } else if (token.startsWith("[")) {
      const closeBracket = token.indexOf("](");
      const label = token.slice(1, closeBracket);
      const href = match[2];
      const safeHref = validateSafeUrl(href);
      if (safeHref) {
        const a = document.createElement("a");
        a.href = safeHref;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        a.textContent = label;
        parent.appendChild(a);
      } else {
        parent.appendChild(document.createTextNode(token));
      }
    }
    lastIndex = pattern.lastIndex;
  }
  if (lastIndex < text.length) {
    parent.appendChild(document.createTextNode(text.slice(lastIndex)));
  }
}

export function validateSafeUrl(rawUrl) {
  if (!rawUrl || typeof rawUrl !== "string") return null;
  try {
    const parsed = new URL(rawUrl, window.location.origin);
    if (!SAFE_URL_PROTOCOLS.has(parsed.protocol)) return null;
    return parsed.href;
  } catch {
    return null;
  }
}

export function renderMarkdown(container, markdownText) {
  const frag = document.createDocumentFragment();
  const lines = String(markdownText || "").replace(/\r\n/g, "\n").split("\n");

  let inCode = false;
  let codeLang = "";
  let codeLines = [];
  let inMathBlock = false;
  let mathEnd = "";
  let mathLines = [];
  let currentList = null;
  let listType = null;
  let paragraphLines = [];
  let tableRows = [];

  const flushParagraph = () => {
    if (!paragraphLines.length) return;
    const p = document.createElement("p");
    appendInline(p, paragraphLines.join(" "));
    frag.appendChild(p);
    paragraphLines = [];
  };

  const flushList = () => {
    if (!currentList) return;
    frag.appendChild(currentList);
    currentList = null;
    listType = null;
  };

  const flushTable = () => {
    if (!tableRows.length) return;
    const table = document.createElement("table");
    table.className = "md-table";
    const thead = document.createElement("thead");
    const headTr = document.createElement("tr");
    for (const cell of tableRows[0]) {
      const th = document.createElement("th");
      appendInline(th, cell);
      headTr.appendChild(th);
    }
    thead.appendChild(headTr);
    table.appendChild(thead);
    const bodyStart = tableRows.length > 1 && tableRows[1].every((c) => /^:?-+:?$/.test(c)) ? 2 : 1;
    if (bodyStart < tableRows.length) {
      const tbody = document.createElement("tbody");
      for (let i = bodyStart; i < tableRows.length; i++) {
        const tr = document.createElement("tr");
        for (const cell of tableRows[i]) {
          const td = document.createElement("td");
          appendInline(td, cell);
          tr.appendChild(td);
        }
        tbody.appendChild(tr);
      }
      table.appendChild(tbody);
    }
    frag.appendChild(table);
    tableRows = [];
  };

  for (const line of lines) {
    const trimmed = line.trim();

    if (inMathBlock) {
      if (trimmed.endsWith(mathEnd)) {
        const tail = trimmed.slice(0, -mathEnd.length).trim();
        if (tail) mathLines.push(tail);
        frag.appendChild(makeMathNode(mathLines.join(" "), true));
        mathLines = [];
        inMathBlock = false;
      } else {
        mathLines.push(line);
      }
      continue;
    }

    if (trimmed.startsWith("```")) {
      flushParagraph();
      flushList();
      flushTable();
      if (inCode) {
        frag.appendChild(makeCodeBlock(codeLang, codeLines.join("\n")));
        codeLines = [];
        codeLang = "";
        inCode = false;
      } else {
        inCode = true;
        codeLang = trimmed.slice(3).trim();
      }
      continue;
    }

    if (inCode) {
      codeLines.push(line);
      continue;
    }

    // Single-line display math $$...$$ or \[...\]
    if (trimmed.startsWith("$$") && trimmed.endsWith("$$") && trimmed.length > 4) {
      flushParagraph(); flushList(); flushTable();
      frag.appendChild(makeMathNode(trimmed.slice(2, -2), true));
      continue;
    }
    if (trimmed.startsWith("\\[") && trimmed.endsWith("\\]") && trimmed.length > 4) {
      flushParagraph(); flushList(); flushTable();
      frag.appendChild(makeMathNode(trimmed.slice(2, -2), true));
      continue;
    }
    if (trimmed === "$$" || trimmed === "\\[") {
      flushParagraph(); flushList(); flushTable();
      inMathBlock = true;
      mathEnd = trimmed === "$$" ? "$$" : "\\]";
      continue;
    }

    if (!trimmed) {
      flushParagraph();
      flushList();
      flushTable();
      continue;
    }

    if (trimmed.startsWith("|") && trimmed.endsWith("|") && trimmed.length > 2) {
      flushParagraph();
      flushList();
      tableRows.push(trimmed.slice(1, -1).split("|").map((c) => c.trim()));
      continue;
    }
    flushTable();

    const headingMatch = /^(#{1,4})\s+(.+)$/.exec(trimmed);
    if (headingMatch) {
      flushParagraph();
      flushList();
      const level = Math.min(4, Math.max(3, headingMatch[1].length + 1));
      const h = document.createElement(`h${level}`);
      appendInline(h, headingMatch[2]);
      frag.appendChild(h);
      continue;
    }

    const quoteMatch = /^>\s+(.+)$/.exec(trimmed);
    if (quoteMatch) {
      flushParagraph();
      flushList();
      const bq = document.createElement("blockquote");
      appendInline(bq, quoteMatch[1]);
      frag.appendChild(bq);
      continue;
    }

    const ulMatch = /^[-*]\s+(.+)$/.exec(trimmed);
    if (ulMatch) {
      flushParagraph();
      if (listType !== "ul") {
        flushList();
        currentList = document.createElement("ul");
        listType = "ul";
      }
      const li = document.createElement("li");
      appendInline(li, ulMatch[1]);
      currentList.appendChild(li);
      continue;
    }

    const olMatch = /^\d+\.\s+(.+)$/.exec(trimmed);
    if (olMatch) {
      flushParagraph();
      if (listType !== "ol") {
        flushList();
        currentList = document.createElement("ol");
        listType = "ol";
      }
      const li = document.createElement("li");
      appendInline(li, olMatch[1]);
      currentList.appendChild(li);
      continue;
    }

    flushList();
    paragraphLines.push(trimmed);
  }

  if (inCode && codeLines.length) {
    frag.appendChild(makeCodeBlock(codeLang, codeLines.join("\n")));
  }
  if (inMathBlock && mathLines.length) {
    frag.appendChild(makeMathNode(mathLines.join(" "), true));
  }
  flushParagraph();
  flushList();
  flushTable();

  container.replaceChildren(frag);
}
