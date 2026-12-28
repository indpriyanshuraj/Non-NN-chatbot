// aira · src/tools/zip.ts
// (auto-split from the single-file build; edit freely)

import { te, td } from './crypto.js';

/* ---------- zip: create / extract (deflate-raw via CompressionStream) ---------- */
export const CRC_T = (() => {
  const t = new Uint32Array(256);
  for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1; t[n] = c; }
  return t;
})();
export const crc32 = u8 => { let c = ~0; for (let i = 0; i < u8.length; i++) c = CRC_T[(c ^ u8[i]) & 255] ^ (c >>> 8); return (~c) >>> 0; };

export async function deflateRaw(bytes) {
  const cs = new CompressionStream('deflate-raw');
  const stream = new Blob([bytes]).stream().pipeThrough(cs);
  return new Uint8Array(await new Response(stream).arrayBuffer());
}
export async function inflateRaw(bytes) {
  const ds = new DecompressionStream('deflate-raw');
  const stream = new Blob([bytes]).stream().pipeThrough(ds);
  return new Uint8Array(await new Response(stream).arrayBuffer());
}

export async function zipCreate(files) { // files: [{name, bytes}]
  const parts = [], central = [];
  let offset = 0;
  const now = new Date();
  const dtime = ((now.getHours() << 11) | (now.getMinutes() << 5) | (now.getSeconds() >> 1)) & 0xffff;
  const ddate = (((now.getFullYear() - 1980) << 9) | ((now.getMonth() + 1) << 5) | now.getDate()) & 0xffff;
  for (const f of files) {
    const nameB = te.encode(f.name);
    let method = 0, comp = f.bytes;
    const crc = crc32(f.bytes);
    if (typeof CompressionStream !== 'undefined' && f.bytes.length > 0) {
      try { const d = await deflateRaw(f.bytes); if (d.length < f.bytes.length) { method = 8; comp = d; } } catch (e) {}
    }
    const lh = new Uint8Array(30 + nameB.length), dv = new DataView(lh.buffer);
    dv.setUint32(0, 0x04034b50, true); dv.setUint16(4, 20, true); dv.setUint16(6, 0x0800, true);
    dv.setUint16(8, method, true); dv.setUint16(10, dtime, true); dv.setUint16(12, ddate, true);
    dv.setUint32(14, crc, true); dv.setUint32(18, comp.length, true); dv.setUint32(22, f.bytes.length, true);
    dv.setUint16(26, nameB.length, true); dv.setUint16(28, 0, true);
    lh.set(nameB, 30);
    parts.push(lh, comp);
    const ch = new Uint8Array(46 + nameB.length), cv = new DataView(ch.buffer);
    cv.setUint32(0, 0x02014b50, true); cv.setUint16(4, 20, true); cv.setUint16(6, 20, true);
    cv.setUint16(8, 0x0800, true); cv.setUint16(10, method, true); cv.setUint16(12, dtime, true);
    cv.setUint16(14, ddate, true); cv.setUint32(16, crc, true);
    cv.setUint32(20, comp.length, true); cv.setUint32(24, f.bytes.length, true);
    cv.setUint16(28, nameB.length, true); cv.setUint32(42, offset, true);
    ch.set(nameB, 46);
    central.push(ch);
    offset += lh.length + comp.length;
  }
  const cdSize = central.reduce((a, c) => a + c.length, 0);
  const eocd = new Uint8Array(22), ev = new DataView(eocd.buffer);
  ev.setUint32(0, 0x06054b50, true);
  ev.setUint16(8, files.length, true); ev.setUint16(10, files.length, true);
  ev.setUint32(12, cdSize, true); ev.setUint32(16, offset, true);
  return new Blob([...parts, ...central, eocd], { type: 'application/zip' });
}

export async function zipRead(buf) { // ArrayBuffer -> [{name, bytes}]
  const u = new Uint8Array(buf), dv = new DataView(buf);
  let eocd = -1;
  for (let i = u.length - 22; i >= Math.max(0, u.length - 22 - 66000); i--) {
    if (dv.getUint32(i, true) === 0x06054b50) { eocd = i; break; }
  }
  if (eocd < 0) throw new Error('not a zip file (no end-of-central-directory record)');
  const count = dv.getUint16(eocd + 10, true);
  let p = dv.getUint32(eocd + 16, true);
  const raw = [];
  for (let n = 0; n < count; n++) {
    if (dv.getUint32(p, true) !== 0x02014b50) throw new Error('corrupt zip (central directory)');
    const method = dv.getUint16(p + 10, true);
    const flags = dv.getUint16(p + 8, true);
    if (flags & 1) throw new Error('password-protected zips are not supported');
    const compSize = dv.getUint32(p + 20, true);
    const nameLen = dv.getUint16(p + 28, true), extraLen = dv.getUint16(p + 30, true), cmtLen = dv.getUint16(p + 32, true);
    const lho = dv.getUint32(p + 42, true);
    const name = td.decode(u.subarray(p + 46, p + 46 + nameLen));
    const lnl = dv.getUint16(lho + 26, true), lel = dv.getUint16(lho + 28, true);
    const dOff = lho + 30 + lnl + lel;
    raw.push({ name, method, data: u.slice(dOff, dOff + compSize) });
    p += 46 + nameLen + extraLen + cmtLen;
  }
  const files = [];
  for (const e of raw) {
    if (e.name.endsWith('/')) continue;
    let bytes = e.data;
    if (e.method === 8) bytes = await inflateRaw(e.data);
    else if (e.method !== 0) throw new Error('unsupported compression method for ' + e.name);
    files.push({ name: e.name, bytes });
  }
  return files;
}

