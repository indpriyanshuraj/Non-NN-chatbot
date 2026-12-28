// aira · src/rag/chunk.ts
// Structural chunking first, fixed windows with overlap as the fallback.
// Deliberately simple and dependency-free; the ranking layer is what matters.

export type Chunk = { id: string; text: string; index: number; heading?: string };

const WINDOW = 800;
const OVERLAP = 0.15;

export function chunkText(text: string, kind: 'markdown' | 'csv' | 'code' | 'plain' = 'plain'): Chunk[] {
  const src = String(text || '').replace(/\r\n/g, '\n');
  if (!src.trim()) return [];
  let parts: { text: string; heading?: string }[] = [];

  if (kind === 'markdown') {
    let heading: string | undefined;
    let buf: string[] = [];
    for (const line of src.split('\n')) {
      const h = line.match(/^(#{1,3})\s+(.*)$/);
      if (h) { if (buf.length) parts.push({ text: buf.join('\n'), heading }); buf = []; heading = h[2].trim(); }
      buf.push(line);
      if (buf.join('\n').length > WINDOW) { parts.push({ text: buf.join('\n'), heading }); buf = []; }
    }
    if (buf.length) parts.push({ text: buf.join('\n'), heading });
  } else if (kind === 'csv') {
    const lines = src.split('\n');
    const header = lines[0];
    for (let i = 1; i < lines.length; i += 7) {
      const block = lines.slice(i, i + 7).filter(Boolean);
      if (block.length) parts.push({ text: header + '\n' + block.join('\n'), heading: 'rows ' + i + '–' + (i + block.length) });
    }
  } else if (kind === 'code') {
    const lines = src.split('\n');
    let buf: string[] = [];
    for (const line of lines) {
      if (/^(export\s+)?(async\s+)?(function|class|const\s+\w+\s*=\s*(async\s*)?\(|def |func )/.test(line) && buf.length) { parts.push({ text: buf.join('\n') }); buf = []; }
      buf.push(line);
      if (buf.join('\n').length > WINDOW) { parts.push({ text: buf.join('\n') }); buf = []; }
    }
    if (buf.length) parts.push({ text: buf.join('\n') });
  } else {
    for (const para of src.split(/\n{2,}/)) if (para.trim()) parts.push({ text: para });
  }

  // fallback: split anything still too long into overlapping windows
  const out: Chunk[] = [];
  for (const p of parts) {
    if (p.text.length <= WINDOW * 1.5) { out.push({ id: 'c' + out.length, text: p.text, index: out.length, heading: p.heading }); continue; }
    const step = Math.floor(WINDOW * (1 - OVERLAP));
    for (let i = 0; i < p.text.length; i += step) {
      out.push({ id: 'c' + out.length, text: p.text.slice(i, i + WINDOW), index: out.length, heading: p.heading });
      if (i + WINDOW >= p.text.length) break;
    }
  }
  return out;
}

export function detectKind(name: string, text: string): 'markdown' | 'csv' | 'code' | 'plain' {
  if (/\.(md|markdown)$/i.test(name)) return 'markdown';
  if (/\.csv$/i.test(name)) return 'csv';
  if (/\.(ts|js|tsx|jsx|py|rb|go|rs|java|c|cpp|sh)$/i.test(name)) return 'code';
  if (/^\s*#{1,3}\s+/m.test(text)) return 'markdown';
  if (/^[\w"', ]+\n(?:[^,\n]*,[^,\n]*\n){2,}/.test(text)) return 'csv';
  return 'plain';
}
