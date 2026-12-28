// aira · src/tools/crypto.ts
// (auto-split from the single-file build; edit freely)

/* ---------- crypto: AES / SHA / TOTP ---------- */
export const te = new TextEncoder(), td = new TextDecoder();
export const b64 = {
  enc(bytes) { let s = ''; for (let i = 0; i < bytes.length; i++) s += String.fromCharCode(bytes[i]); return btoa(s); },
  dec(str) { const s = atob(str), u = new Uint8Array(s.length); for (let i = 0; i < s.length; i++) u[i] = s.charCodeAt(i); return u; },
};

export async function aesEncrypt(pass, plain) {
  const salt = crypto.getRandomValues(new Uint8Array(16));
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const km = await crypto.subtle.importKey('raw', te.encode(pass), 'PBKDF2', false, ['deriveKey']);
  const key = await crypto.subtle.deriveKey(
    { name: 'PBKDF2', salt, iterations: 150000, hash: 'SHA-256' }, km,
    { name: 'AES-GCM', length: 256 }, false, ['encrypt']);
  const ct = new Uint8Array(await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, key, te.encode(plain)));
  const out = new Uint8Array(28 + ct.length);
  out.set(salt, 0); out.set(iv, 16); out.set(ct, 28);
  return 'ENC1:' + b64.enc(out);
}
export async function aesDecrypt(pass, enc) {
  if (!enc.startsWith('ENC1:')) throw new Error('Not an ENC1 payload');
  const u = b64.dec(enc.slice(5));
  const km = await crypto.subtle.importKey('raw', te.encode(pass), 'PBKDF2', false, ['deriveKey']);
  const key = await crypto.subtle.deriveKey(
    { name: 'PBKDF2', salt: u.slice(0, 16), iterations: 150000, hash: 'SHA-256' }, km,
    { name: 'AES-GCM', length: 256 }, false, ['decrypt']);
  const pt = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: u.slice(16, 28) }, key, u.slice(28));
  return td.decode(pt);
}
export async function shaHex(algo, text) {
  const h = new Uint8Array(await crypto.subtle.digest(algo, te.encode(text)));
  return [...h].map(x => x.toString(16).padStart(2, '0')).join('');
}
export function b32dec(s) {
  const A = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567';
  s = s.toUpperCase().replace(/[=\s-]/g, '');
  let bits = 0, val = 0; const out = [];
  for (const c of s) {
    const i = A.indexOf(c);
    if (i < 0) throw new Error('invalid base32 character: ' + c);
    val = (val << 5) | i; bits += 5;
    if (bits >= 8) { out.push((val >>> (bits - 8)) & 255); bits -= 8; }
  }
  return new Uint8Array(out);
}
export async function totp(secret, digits = 6, period = 30, hash = 'SHA-1', atMs = Date.now()) {
  const k = await crypto.subtle.importKey('raw', b32dec(secret), { name: 'HMAC', hash }, false, ['sign']);
  const counter = Math.floor(atMs / 1000 / period);
  const msg = new Uint8Array(8);
  let c = counter;
  for (let i = 7; i >= 0; i--) { msg[i] = c & 255; c = Math.floor(c / 256); }
  const h = new Uint8Array(await crypto.subtle.sign('HMAC', k, msg));
  const off = h[h.length - 1] & 15;
  const bin = ((h[off] & 127) << 24) | (h[off + 1] << 16) | (h[off + 2] << 8) | h[off + 3];
  return {
    code: String(bin % 10 ** digits).padStart(digits, '0'),
    remaining: period - (Math.floor(atMs / 1000) % period),
  };
}

