// aira · plugins/html-ast.mjs
// PostHTML AST helpers. Plain JS on purpose: the Vite plugin (TypeScript) and the
// build scripts (Node) both import this one file, so HTML is edited in exactly one
// place — and always on the tree, never by string replacement.
//
// Setting `attrs.integrity` on a node cannot be broken by a formatting change in
// the HTML. That is the whole reason this is AST-based: the previous
// regex-and-placeholder approach silently stopped matching when the markup moved.

import posthtml from 'posthtml';
import posthtmlInclude from 'posthtml-include';

/** Parse, mutate the tree, re-serialise. */
export async function editHtml(html, mutate) {
  const result = await posthtml([(tree) => { mutate(tree); return tree; }]).process(html);
  return result.html;
}

/** Resolve `<include>` tags. Used by build.mjs, which has no Vite pipeline. */
export async function resolveIncludes(html, root = 'partials') {
  const result = await posthtml([posthtmlInclude({ root })]).process(html, { from: 'index.html' });
  return result.html;
}

const urlOf = (node) => (node && node.attrs && (node.attrs.src || node.attrs.href)) || null;

/**
 * Write `integrity` onto the resources SRI actually applies to: scripts, and
 * stylesheet/preload/modulepreload links. An icon or a web-manifest link is not
 * integrity-checked by the browser, and annotating one is meaningless at best —
 * html-validate flags it as `attribute-misuse`, which is how this was caught.
 */
const SRI_RELS = new Set(['stylesheet', 'preload', 'modulepreload']);

export async function injectIntegrity(html, resolve) {
  return editHtml(html, (tree) => {
    const annotate = (node) => {
      const url = urlOf(node);
      if (!url) return node;
      const sri = resolve(url);
      if (sri) node.attrs.integrity = sri;
      return node;
    };
    tree.match({ tag: 'script' }, annotate);
    tree.match({ tag: 'link' }, (node) => {
      const rel = node.attrs && node.attrs.rel;
      return rel && SRI_RELS.has(String(rel).toLowerCase()) ? annotate(node) : node;
    });
  });
}

/** Rewrite root-relative URLs through `map` (the deployment base). */
export async function rewriteUrls(html, map) {
  return editHtml(html, (tree) => {
    const apply = (node) => {
      const url = urlOf(node);
      if (url) { const next = map(url); if (next !== url) node.attrs[node.attrs.src ? 'src' : 'href'] = next; }
      return node;
    };
    tree.match({ tag: 'script' }, apply);
    tree.match({ tag: 'link' }, apply);
  });
}

/**
 * Fold a served document into one file: stylesheet link → `<style>`, module
 * script → inline classic script, PWA-only tags dropped. Returning `false` from a
 * match REMOVES the node, so no stray empty element survives.
 */
export async function inlineDocument(html, parts) {
  return editHtml(html, (tree) => {
    // The stylesheet is MOVED to the top of <head>, not replaced in place. Vite
    // emits the entry script before the CSS link, and in a single file that means
    // half a megabyte of JS would parse and run before the first style rule —
    // a visible flash of unstyled content. Remove the link, prepend the <style>.
    tree.match({ tag: 'link', attrs: { rel: 'stylesheet' } }, () => false);
    tree.match({ tag: 'head' }, (node) => {
      node.content = node.content || [];
      node.content.unshift({ tag: 'style', content: [parts.css] });
      return node;
    });
    tree.match({ tag: 'script', attrs: { type: 'module' } }, () => ({ tag: 'script', content: [parts.js] }));
    if (parts.dropPwaTags) {
      tree.match({ tag: 'link', attrs: { rel: 'manifest' } }, () => false);
      tree.match({ tag: 'link', attrs: { rel: 'icon' } }, () => false);
      tree.match({ tag: 'link', attrs: { rel: 'apple-touch-icon' } }, () => false);
    }
    return tree;
  });
}
