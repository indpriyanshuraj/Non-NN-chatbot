// aira · src/lib/qr.ts
// A QR code as an inline SVG.
//
// Built from the module matrix rather than an <img> from a data URL, so it stays crisp at
// any size and costs no extra request. It is deliberately black-on-white whatever the
// theme is: a scanner needs the contrast, and a themed QR is a QR that does not work.
//
// The encoder is qrcode-generator (MIT) — a QR is easy to get subtly wrong, and a QR that
// does not scan is worse than no QR at all, so this is not the place to hand-roll one.

import qrcode from 'qrcode-generator';

export function qrSvg(text: string, opts: { ecc?: 'L' | 'M' | 'Q' | 'H'; size?: number; label?: string } = {}): string {
  const qr = (qrcode as any)(0, opts.ecc || 'M');
  qr.addData(String(text || ''));
  qr.make();
  const n = qr.getModuleCount();
  const parts: string[] = [];
  for (let r = 0; r < n; r++) {
    for (let c = 0; c < n; c++) if (qr.isDark(r, c)) parts.push('M' + c + ' ' + r + 'h1v1h-1z');
  }
  const size = opts.size || 220;
  return '<svg class="qr" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ' + n + ' ' + n + '" ' +
    'width="' + size + '" height="' + size + '" shape-rendering="crispEdges" role="img" ' +
    'aria-label="' + String(opts.label || 'QR code') + '">' +
    '<rect width="' + n + '" height="' + n + '" fill="#ffffff"/>' +
    '<path d="' + parts.join('') + '" fill="#000000"/></svg>';
}
