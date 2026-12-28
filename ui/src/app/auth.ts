// aira · src/app/auth.ts
// Profile locks.
//
// Honest scope: this is PRIVACY-grade, not security-grade. A password lock
// really does encrypt the profile document at rest (PBKDF2-SHA256 ×150k →
// AES-256-GCM, the same primitives as the /aes tool), so the data is unreadable
// without it. A biometric-only lock does NOT encrypt anything — WebAuthn proves
// presence, it does not hand us key material — so the UI must say so plainly.
// Anyone with devtools on an unlocked machine can always bypass a client-side gate.

import { APP_NAME } from '../config.js';
import { aesDecrypt, aesEncrypt, b64, shaHex, te, totp } from '../tools/crypto.js';

export type TotpCfg = { enabled: boolean; secret: string; digits: number; period: number; hash: string };

/* The registry holds only what is NOT secret: which lock, how long a session lasts,
   and the WebAuthn credential id. There is deliberately no verifier and no hash — the
   stored profile must contain nothing an attacker could test a password guess against.
   Verification IS decryption (the AES-GCM tag), which needs the real key. */
export type AuthCfg = {
  mode: 'none' | 'password' | 'biometric';
  timeoutMinutes: number;
  credentialId?: string;      // WebAuthn credential, when biometric is enrolled
  /* legacy fields — never written any more, tolerated on read so an older profile
     still opens. Nothing consults them. */
  salt?: string; verifier?: string;
};

/* The SECOND FACTOR lives INSIDE the encrypted document. That is what makes it a
   second step rather than a second secret: anyone who can decrypt can read it, so
   knowing the password bypasses it. The UI says so. */
export type DocAuth = { totp: TotpCfg; recoverySalt?: string; recovery?: string[] };

export const defaultAuth = (): AuthCfg => ({ mode: 'none', timeoutMinutes: 5 });
export const defaultDocAuth = (): DocAuth => ({ totp: { enabled: false, secret: '', digits: 6, period: 30, hash: 'SHA-1' } });

/** Tolerant read: a doc written before 2FA existed simply has none. */
export function docAuthOf(doc: any): DocAuth {
  const a = doc && doc.auth;
  if (!a || typeof a !== 'object') return defaultDocAuth();
  return {
    totp: normalizeTotp(a.totp),
    recoverySalt: typeof a.recoverySalt === 'string' ? a.recoverySalt : undefined,
    recovery: Array.isArray(a.recovery) ? a.recovery.slice() : [],
  };
}

export const AUTH_LIMITS = { maxTimeoutMinutes: 60, maxPeriodSeconds: 300, hashes: ['SHA-1', 'SHA-256', 'SHA-512'] };

/* ---------- password lock: encrypt / decrypt the whole profile document ---------- */
export const encryptDoc = (password: string, doc: any) => aesEncrypt(password, JSON.stringify(doc));
export async function decryptDoc(password: string, enc: string) {
  return JSON.parse(await aesDecrypt(password, enc));
}
export const isEncryptedDoc = (doc: any) => typeof doc === 'string' && doc.startsWith('ENC1:');

/* ---------- there is no password verifier ----------
   A stored verifier is a thing an attacker can test guesses against offline, and it is
   also a second place the password can disagree with the data. Both problems disappear
   if the only test is the real one: decrypt the document and see whether the AES-GCM tag
   authenticates. A wrong password fails the tag check, which is exactly "wrong password",
   with no cheaper path and nothing readable left in storage.

   The salt and KDF are untouched (a random salt rides inside the ENC1 payload), so every
   profile encrypted before this change still opens with the same password. */
export const newSalt = () => b64.enc(crypto.getRandomValues(new Uint8Array(16)));

/* ---------- recovery codes ----------
   Random, high-entropy codes, so a fast hash is appropriate here (unlike a
   password, which needs the slow KDF). Stored hashed; shown exactly once. */
export function newRecoveryCodes(n = 10): string[] {
  const out: string[] = [];
  const A = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789';           // no confusable characters
  for (let i = 0; i < n; i++) {
    const b = crypto.getRandomValues(new Uint8Array(12));
    let code = '';
    for (const x of b) code += A[x % A.length];
    out.push(code.slice(0, 4) + '-' + code.slice(4, 8) + '-' + code.slice(8, 12));
  }
  return out;
}
export const hashRecovery = (code: string, salt: string) =>
  shaHex('SHA-256', salt + '|' + String(code || '').toUpperCase().replace(/[^A-Z0-9]/g, ''));
/* Returns the index of a matching unused code, or -1. */
export async function matchRecovery(code: string, salt?: string, hashes?: string[]) {
  if (!salt || !hashes || !hashes.length) return -1;
  const h = await hashRecovery(code, salt);
  return hashes.indexOf(h);
}

/* ---------- TOTP ----------
   The APP generates the secret. Asking someone to invent a base32 key, or to paste one
   out of a different app, is how you end up with a weak one. */

const B32 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567';

/** A fresh base32 secret, 160 bits by default (RFC 4226 recommends >= 128). */
export function newTotpSecret(bytes = 20): string {
  const raw = crypto.getRandomValues(new Uint8Array(bytes));
  let bits = 0, value = 0, out = '';
  for (const b of raw) {
    value = (value << 8) | b; bits += 8;
    while (bits >= 5) { out += B32[(value >>> (bits - 5)) & 31]; bits -= 5; }
  }
  if (bits > 0) out += B32[(value << (5 - bits)) & 31];
  return out;
}

/** The otpauth:// URI an authenticator app scans. */
export function otpauthUri(opts: { issuer?: string; account?: string; secret: string; digits?: number; period?: number; hash?: string }) {
  const issuer = opts.issuer || APP_NAME;
  const account = opts.account || 'profile';
  const label = encodeURIComponent(issuer) + ':' + encodeURIComponent(account);
  const q = new URLSearchParams();
  q.set('secret', String(opts.secret || '').toUpperCase());
  q.set('issuer', issuer);
  if (opts.digits) q.set('digits', String(opts.digits));
  if (opts.period) q.set('period', String(opts.period));
  if (opts.hash && opts.hash !== 'SHA-1') q.set('algorithm', String(opts.hash).replace('-', ''));
  return 'otpauth://totp/' + label + '?' + q.toString();
}

/** Group a secret for reading aloud / typing without losing your place. */
export const groupSecret = (s: string, n = 4) => String(s || '').replace(/(.{4})/g, '$1 ').trim();

/* ---------- TOTP verification ---------- */
export function normalizeTotp(cfg: any): TotpCfg {
  const t = Object.assign({ enabled: false, secret: '', digits: 6, period: 30, hash: 'SHA-1' }, cfg || {});
  t.digits = Math.min(10, Math.max(6, parseInt(t.digits) || 6));
  t.period = Math.min(AUTH_LIMITS.maxPeriodSeconds, Math.max(5, parseInt(t.period) || 30));
  if (!AUTH_LIMITS.hashes.includes(t.hash)) t.hash = 'SHA-1';
  return t;
}
/* Verify a code, tolerating one step of clock skew either way. */
export async function verifyTotp(cfg: TotpCfg, code: string, nowMs = Date.now()): Promise<boolean> {
  const clean = String(code || '').replace(/\D/g, '');
  if (!cfg || !cfg.secret || clean.length !== cfg.digits) return false;
  for (const drift of [0, -1, 1]) {
    try {
      const r = await totp(cfg.secret, cfg.digits, cfg.period, cfg.hash, nowMs + drift * cfg.period * 1000);
      if (r.code === clean) return true;
    } catch (e) { return false; }
  }
  return false;
}

/* ---------- biometric (WebAuthn) ----------
   RE-SCOPED: biometrics do NOT unlock a profile any more. WebAuthn proves presence; it
   does not hand us key material, so it can never decrypt, and a profile that opened on
   presence alone was not protected by anything. It now does exactly one thing: it lets
   you skip typing the one-time code. The password is still required, always. */
export const biometricAvailable = () =>
  typeof window !== 'undefined' && !!(window as any).PublicKeyCredential &&
  !!(navigator as any).credentials && !!(navigator as any).credentials.create;

const rnd = (n = 32) => { const a = new Uint8Array(n); crypto.getRandomValues(a); return a; };

export async function enrollBiometric(profileName: string): Promise<string | null> {
  if (!biometricAvailable()) return null;
  try {
    const cred = await (navigator as any).credentials.create({
      publicKey: {
        challenge: rnd(),
        rp: { name: APP_NAME },
        user: { id: rnd(16), name: profileName || 'profile', displayName: profileName || 'profile' },
        pubKeyCredParams: [{ type: 'public-key', alg: -7 }, { type: 'public-key', alg: -257 }],
        authenticatorSelection: { authenticatorAttachment: 'platform', userVerification: 'required' },
        timeout: 60000,
        attestation: 'none',
      },
    });
    if (!cred || !cred.rawId) return null;
    return btoa(String.fromCharCode(...new Uint8Array(cred.rawId)));
  } catch (e) { return null; }
}

export async function assertBiometric(credentialId?: string): Promise<boolean> {
  if (!biometricAvailable() || !(navigator as any).credentials.get) return false;
  try {
    const id = credentialId ? Uint8Array.from(atob(credentialId), c => c.charCodeAt(0)) : undefined;
    const allow = id ? [{ type: 'public-key', id }] : undefined;
    const res = await (navigator as any).credentials.get({
      publicKey: { challenge: rnd(), timeout: 60000, userVerification: 'required', allowCredentials: allow },
    });
    return !!res;
  } catch (e) { return false; }
}

/* ---------- unlocked session ---------- */
let session = { profileId: null as string | null, until: 0 };
export function markUnlocked(profileId: string, minutes: number) {
  session = { profileId, until: Date.now() + Math.max(1, minutes) * 60000 };
}
export function sessionAlive(profileId?: string) {
  return !!session.profileId && session.until > Date.now() && (!profileId || session.profileId === profileId);
}
export function lockNow() { session = { profileId: null, until: 0 }; }
export function touchSession(minutes: number) { if (session.profileId) session.until = Date.now() + Math.max(1, minutes) * 60000; }
export const sessionInfo = () => ({ ...session });
