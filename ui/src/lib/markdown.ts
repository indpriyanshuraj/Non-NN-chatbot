// aira · src/lib/markdown.ts
// (auto-split from the single-file build; edit freely)

import { $, I, esc } from './utils.js';
import { pluginGlobal } from '../plugins/registry.js';

/* ---------- markdown (subset) + sanitizer ---------- */
export function mdInline(s) {
  const codes = [];
  s = s.replace(/`([^`\n]+)`/g, (m, c) => { codes.push(c); return '\x02' + (codes.length - 1) + '\x02'; });
  s = s.replace(/!\[([^\]]*)\]\(([^)\s]+)\)/g, (m, alt, src) => {
    if (!/^(https?:|data:image\/)/i.test(src)) return m;
    return '<img src="' + src + '" alt="' + alt.replace(/"/g, '\u0026quot;') + '" loading="lazy">';
  });
  s = s.replace(/\[([^\]]*)\]\(([^)\s]+)\)/g, (m, txt, href) => {
    if (!/^(https?:|mailto:)/i.test(href)) return m;
    return '<a href="' + href + '">' + (txt || href) + '</a>';
  });
  s = s.replace(/\*\*\*([^*\n]+)\*\*\*/g, '<strong><em>$1</em></strong>');
  s = s.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  s = s.replace(/__([^_\n]+)__/g, '<u>$1</u>');
  s = s.replace(/(^|[^*\w])\*([^*\n]+)\*/g, '$1<em>$2</em>');
  s = s.replace(/~~([^~\n]+)~~/g, '<del>$1</del>');
  s = s.replace(/(^|[\s(])((?:https?:\/\/)[^\s<)]+)/g, '$1<a href="$2">$2</a>');
  s = s.replace(/\x02(\d+)\x02/g, (m, i) => '<code>' + esc(codes[+i]) + '</code>');
  return s;
}

export function mdRender(src) {
  if (!src) return '';
  const marked = pluginGlobal('markdown'), DP = pluginGlobal('sanitize');
  if (marked && DP) {
    try {
      return DP.sanitize(marked.parse(String(src)), { ADD_ATTR: ['controls', 'playsinline', 'loading', 'alt'] });
    } catch (e) { /* fall through to built-in renderer */ }
  }
  const fences = [];
  src = String(src).replace(/```([^\n`]*)\r?\n?([\s\S]*?)(?:```|$)/g, (m, lang, code) => {
    fences.push({ code: code.replace(/\n$/, '') });
    return '\x00F' + (fences.length - 1) + '\x00';
  });
  const lines = src.split(/\r?\n/);
  let out = '', para = [], quote = [], lists = [];
  const flushPara = () => { if (para.length) { out += '<p>' + mdInline(para.join('\n')).replace(/\n/g, '<br>') + '</p>'; para = []; } };
  const flushQuote = () => { if (quote.length) { out += '<blockquote>' + mdInline(quote.join('\n')).replace(/\n/g, '<br>') + '</blockquote>'; quote = []; } };
  const closeLists = n => { while (lists.length > n) out += '</' + (lists.pop().o ? 'ol' : 'ul') + '>'; };
  let m;
  for (const line of lines) {
    if (/^\s*$/.test(line)) { flushPara(); flushQuote(); closeLists(0); continue; }
    if (m = line.match(/^\x00F(\d+)\x00\s*$/)) {
      flushPara(); flushQuote(); closeLists(0);
      out += '<pre><code>' + esc(fences[+m[1]].code) + '</code></pre>'; continue;
    }
    if (m = line.match(/^(#{1,6})\s+(.+?)\s*#*\s*$/)) {
      flushPara(); flushQuote(); closeLists(0);
      const h = m[1].length; out += '<h' + h + '>' + mdInline(m[2]) + '</h' + h + '>'; continue;
    }
    if (/^ {0,3}(?:-{3,}|\*{3,}|_{3,})\s*$/.test(line)) { flushPara(); flushQuote(); closeLists(0); out += '<hr>'; continue; }
    if (m = line.match(/^ {0,3}>+\s?(.*)$/)) { flushPara(); closeLists(0); quote.push(m[1]); continue; }
    if (m = line.match(/^( {0,8})([-*+]|\d{1,3}[.)])\s+(.*)$/)) {
      flushPara(); flushQuote();
      const ind = Math.min(2, Math.floor(m[1].length / 2)), o = /\d/.test(m[2]);
      while (lists.length > ind + 1) out += '</' + (lists.pop().o ? 'ol' : 'ul') + '>';
      if (lists.length === ind + 1 && lists[ind].o !== o) out += '</' + (lists.pop().o ? 'ol' : 'ul') + '>';
      if (lists.length === ind) { lists.push({ o }); out += '<' + (o ? 'ol' : 'ul') + '>'; }
      out += '<li>' + mdInline(m[3]) + '</li>'; continue;
    }
    if (lists.length) closeLists(0);
    para.push(line);
  }
  flushPara(); flushQuote(); closeLists(0);
  return sanitizeHTML(out);
}

export const SAN_KEEP = new Set(['B','STRONG','I','EM','U','S','DEL','CODE','PRE','BR','P','DIV','SPAN','A','IMG','UL','OL','LI','BLOCKQUOTE','H1','H2','H3','H4','H5','H6','HR','TABLE','THEAD','TBODY','TR','TD','TH','VIDEO','AUDIO','SOURCE','DETAILS','SUMMARY','FIGURE','FIGCAPTION','KBD','MARK','SUB','SUP']);
export const SAN_KILL = new Set(['SCRIPT','STYLE','IFRAME','OBJECT','EMBED','LINK','META','BASE','FORM','INPUT','BUTTON','TEXTAREA','SELECT','NOSCRIPT','TEMPLATE','FRAME','FRAMESET','APPLET','XML','SVG','MATH']);
export const SAN_ATTR = new Set(['href','src','alt','title','controls','loop','muted','playsinline','autoplay','preload','colspan','rowspan','width','height','type','datetime','start','reversed']);
export const safeUrl = u => {
  if (!u) return null;
  u = String(u).trim();
  if (/^(https?:|mailto:)/i.test(u)) return u;
  if (/^data:image\//i.test(u)) return u;
  return null;
};

export function sanitizeHTML(html) {
  let doc;
  try { doc = new DOMParser().parseFromString('<body>' + html + '</body>', 'text/html'); }
  catch (e) { return esc(html); }
  const walk = node => {
    [...node.childNodes].forEach(child => {
      if (child.nodeType === 8) { child.remove(); return; }
      if (child.nodeType !== 1) return;
      walk(child);
      const tag = child.tagName;
      if (SAN_KILL.has(tag)) { child.remove(); return; }
      if (!SAN_KEEP.has(tag)) { child.replaceWith(...child.childNodes); return; }
      [...child.attributes].forEach(a => {
        const n = a.name.toLowerCase();
        if (n.startsWith('on') || n === 'style' || n === 'class' || n === 'id' || n.startsWith('javascript')) child.removeAttribute(a.name);
        else if ((n === 'href' || n === 'src') && !safeUrl(a.value)) child.removeAttribute(a.name);
        else if (!SAN_ATTR.has(n)) child.removeAttribute(a.name);
      });
      if (tag === 'A') { child.setAttribute('target', '_blank'); child.setAttribute('rel', 'noopener noreferrer'); }
      if (tag === 'VIDEO' || tag === 'AUDIO') { child.setAttribute('controls', ''); child.removeAttribute('autoplay'); }
    });
  };
  walk(doc.body);
  return doc.body.innerHTML;
}

