// aira · pwa-assets.config.ts
// The icon set is GENERATED from one source image, not hand-made.
//
// `public/icons/logo.svg` is the single 512×512 source; everything below derives
// from it — favicons, the PWA icons, the maskable variant and the Apple touch icon.
// Adding a size is a one-line change here instead of a trip to an image editor.

import { defineConfig, minimal2023Preset } from '@vite-pwa/assets-generator/config';

export default defineConfig({
  // `minimal2023Preset` covers the sizes a modern browser actually asks for.
  preset: minimal2023Preset,
  headLinkOptions: { preset: '2023' },
  images: ['public/icons/logo.svg'],
  root: 'public',
});
