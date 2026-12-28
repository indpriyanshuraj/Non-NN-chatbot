// Rich content: KaTeX maths and Mermaid diagrams inside rendered messages.
import 'katex/dist/katex.min.css';
import katex from 'katex';
import mermaid from 'mermaid';

let mermaidReady = false;

function ensureMermaid() {
  if (mermaidReady) return;
  mermaidReady = true;
  try {
    mermaid.initialize({ startOnLoad: false, theme: 'dark', securityLevel: 'strict' });
  } catch (e) { /* diagrams stay as text */ }
}

/** Render $$…$$ / $…$ maths and ```mermaid fences inside an element. */
export function enhanceRich(root: HTMLElement) {
  if (!root) return;
  // Mermaid: a <pre><code> whose body looks like a diagram definition.
  root.querySelectorAll('pre > code').forEach((code) => {
    const text = (code.textContent || '').trim();
    if (!/^(graph|flowchart|sequenceDiagram|classDiagram|stateDiagram|erDiagram|gantt|pie|journey|mindmap|timeline)\b/.test(text)) return;
    ensureMermaid();
    const box = document.createElement('div');
    box.className = 'mermaid';
    box.textContent = text;
    const pre = code.parentElement;
    if (pre && pre.parentElement) pre.replaceWith(box);
    try {
      mermaid.run({ nodes: [box] }).catch(() => { /* leave the source visible */ });
    } catch (e) { /* leave the source visible */ }
  });

  // Maths: walk text nodes so code blocks are never touched.
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const nodes: Text[] = [];
  while (walker.nextNode()) nodes.push(walker.currentNode as Text);
  for (const node of nodes) {
    const text = node.nodeValue || '';
    if (!text.includes('$')) continue;
    const parent = node.parentElement;
    if (!parent || parent.closest('pre, code, .mermaid')) continue;
    const html = text
      .replace(/\$\$([^$]+)\$\$/g, (_, tex) => katex.renderToString(tex, { displayMode: true, throwOnError: false }))
      .replace(/(^|[^$])\$([^$\n]+)\$/g, (m, pre, tex) => pre + katex.renderToString(tex, { displayMode: false, throwOnError: false }));
    if (html === text) continue;
    const span = document.createElement('span');
    span.innerHTML = html;
    node.replaceWith(span);
  }
}
