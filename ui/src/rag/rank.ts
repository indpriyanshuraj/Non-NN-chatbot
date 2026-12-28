// aira · src/rag/rank.ts
// A compact BM25 over chunks. Defaults k1 = 1.2, b = 0.75. Self-contained so the
// retrieval path works with no library installed; a richer engine (Orama) can
// replace it behind the same two functions later.

import type { Chunk } from './chunk.js';

const STOP = new Set(('a an the is are was were be been being of in on at to for with by from as that this these those there here what which who whom whose and or but if then than it its it\'s i you he she they we me my your our their').split(/\s+/));
const K1 = 1.2, B = 0.75;

export const tokenize = (s: string) =>
  String(s || '').toLowerCase().replace(/[^a-z0-9\s'-]/g, ' ').split(/\s+/).filter(w => w.length > 1 && !STOP.has(w));

export function rank(query: string, chunks: Chunk[], topK = 3): (Chunk & { score: number })[] {
  if (!chunks.length) return [];
  const q = tokenize(query);
  if (!q.length) return chunks.slice(0, topK).map(c => ({ ...c, score: 0 }));

  const docs = chunks.map(c => tokenize(c.text));
  const N = docs.length;
  const avgLen = docs.reduce((a, d) => a + d.length, 0) / Math.max(1, N) || 1;
  const df = new Map<string, number>();
  for (const d of docs) for (const t of new Set(d)) df.set(t, (df.get(t) || 0) + 1);

  const scored = chunks.map((c, i) => {
    const d = docs[i];
    const tf = new Map<string, number>();
    for (const t of d) tf.set(t, (tf.get(t) || 0) + 1);
    let score = 0;
    for (const t of q) {
      const f = tf.get(t); if (!f) continue;
      const n = df.get(t) || 0;
      const idf = Math.log(1 + (N - n + 0.5) / (n + 0.5));
      score += idf * (f * (K1 + 1)) / (f + K1 * (1 - B + B * (d.length / avgLen)));
    }
    return { ...c, score };
  });
  return scored.sort((a, b) => b.score - a.score).slice(0, topK);
}
