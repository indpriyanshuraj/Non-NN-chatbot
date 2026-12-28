// aira · src/lib/chunkmd.ts
// Split rendered markdown into blocks/sentences so a reply can be revealed
// progressively. Pure text — no DOM — so the engine harness can use it too.

export function chunkMarkdown(md: string): string {
  return String(md || '').split(/\n\n+/).flatMap(block => {
    const b = block.trim();
    if (!b) return [];
    if (/^(#|>|```|- |\d+\. |\||\*|---)/.test(b)) return [b];
    const sents = b.split(/(?<=[.!?])\s+(?=[A-Z*`\d])/);
    if (sents.length <= 1) return [b];
    return sents;
  }).join('\n\n');
}
