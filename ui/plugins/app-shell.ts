// aira · plugins/app-shell.ts
// A build report — and only that.
//
// The web manifest and the service worker are owned by vite-plugin-pwa (the
// injectManifest strategy), which generates them from the same config. This plugin
// used to also hand-template a worker from a `templates/sw.js`, which is why it
// carried a `swTemplate` option and a cache-version hash long after both had moved
// to src/sw.ts and Workbox's own revisioning. What is left is the one file nothing
// else produces.

export type AppShellOptions = {
  base: string;              // '' or '/repo'
  appName: string;
  version: string;
};

export function appShellPlugin(opts: AppShellOptions) {
  const base = (opts.base || '').replace(/\/+$/, '');

  return {
    name: 'aira-app-shell',
    enforce: 'post' as const,
    generateBundle(_options: any, bundle: any) {
      const emitted = Object.keys(bundle).filter(f => !/\.map$/.test(f));
      const size = (f: string) => {
        const item = bundle[f];
        return (item.type === 'chunk' ? item.code : item.source).length;
      };

      /* A build report for the Developer pane. It is also the honest answer to
         "what is actually in this build", which the manifest and the worker no
         longer are — they describe themselves. */
      this.emitFile({
        type: 'asset',
        fileName: 'build.json',
        source: JSON.stringify({
          app: opts.appName,
          version: opts.version,
          base,
          at: new Date().toISOString(),
          files: emitted.map(f => ({ file: f, bytes: size(f) })),
        }, null, 2),
      });
    },
  };
}
