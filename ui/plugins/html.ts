// aira · plugins/html.ts
// The HTML pipeline, owned by ONE file.
//
// Two distinct jobs, in a fixed order:
//   1. COMPOSE  — PostHTML `<include>` / `<extend>` assemble the document from
//                 partials. Runs first (enforce: 'pre').
//   2. INJECT   — build facts (integrity hashes, the deployment base) are written
//                 onto the assembled tree. Runs after.
//
// Everything here works on PostHTML's AST, not on strings. Setting `attrs.integrity`
// on a node cannot be broken by a formatting change in the HTML, which is exactly
// what happened to the previous regex-and-placeholder approach. The helpers are
// exported so the build scripts and other plugins reuse the same tree editing.

import posthtml from '@vituum/vite-plugin-posthtml';

export type HtmlPluginOptions = {
  root?: string;
  plugins?: any[];
  app?: { name?: string; shortName?: string; title?: string; description?: string; locale?: string };
  /** Deployment base, substituted for the __BASE__ token in the HTML. */
  base?: string;
};

/* The AST helpers live in a plain .mjs so the Node build scripts can share them.
   Re-exported here so every consumer imports HTML editing from one place. */
export { editHtml, resolveIncludes, injectIntegrity, rewriteUrls, inlineDocument } from './html-ast.mjs';

/* ---------------- the Vite plugin ---------------- */

function identityPlugin(app: HtmlPluginOptions['app'] = {}, base = '') {
  return {
    name: 'aira-html-identity',
    enforce: 'post' as const,
    transformIndexHtml(html: string) {
      return html
        .replace(/__APP_NAME__/g, app.name || '')
        .replace(/__APP_SHORT__/g, app.shortName || '')
        .replace(/__APP_TITLE__/g, app.title || app.name || '')
        .replace(/__APP_DESC__/g, app.description || '')
        .replace(/__APP_LOCALE__/g, app.locale || 'en')
        .replace(/__BASE__/g, base);
    },
  };
}

export function htmlPlugin(opts: HtmlPluginOptions = {}) {
  return [
    posthtml({ root: opts.root || 'partials', include: {}, extend: {}, plugins: opts.plugins || [], enforce: 'pre' }),
    identityPlugin(opts.app, opts.base),
  ];
}
