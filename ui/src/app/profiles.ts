// aira · src/app/profiles.ts
// Profiles: separate, isolated workspaces-of-workspaces.
//
// The registry (id, name, bio, photo, auth config) lives under one key; each
// profile's actual document lives under `state/<id>`, and a password-locked
// profile's document is stored as ciphertext. A pre-profiles document at the old
// `state` key is adopted by the default profile — read-time, never rewritten.

import { Store } from '../lib/storage.js';
import { defaultState, loadState, save, setSaveKey, setSaveTransform, setState, state, syncScope } from '../state.js';
import { recordRepair, validateOnRead, validationMode } from '../schema/index.js';
import { enforceProfileDoc } from '../schema/enforce.js';
import { ProfileDocSchema } from '../schema/shapes.js';
import { uid } from '../lib/utils.js';
import {
  assertBiometric, defaultAuth, defaultDocAuth, docAuthOf, decryptDoc, encryptDoc, hashRecovery, isEncryptedDoc, lockNow,
  markUnlocked, matchRecovery, newRecoveryCodes, newSalt, sessionAlive, sessionInfo, touchSession, verifyTotp,
} from './auth.js';
import { refreshScope } from './workspaces.js';

const REG_KEY = 'app/profiles';
const PREFIX = 'state/';

export const stateKeyFor = (id: string) => PREFIX + id;
export const newProfileMeta = (name?: string) => ({
  id: uid(), name: name || 'Profile', bio: '', photo: '', createdAt: Date.now(), auth: defaultAuth(),
});

let registry: any = null;
let sessionPassword: string | null = null;      // held only while a profile is unlocked

/* ---------- registry ---------- */
export async function loadRegistry() {
  let reg: any = null;
  try { reg = await Store.get('kv', REG_KEY); } catch (e) { }
  if (!reg || !Array.isArray(reg.profiles) || !reg.profiles.length) {
    reg = { profiles: [Object.assign(newProfileMeta('Default'), { id: 'default' })], activeId: 'default' };
  }
  for (const p of reg.profiles) p.auth = Object.assign(defaultAuth(), p.auth || {});
  if (!reg.profiles.find((p: any) => p.id === reg.activeId)) reg.activeId = reg.profiles[0].id;
  registry = reg;
  return reg;
}
export async function saveRegistry() { try { await Store.set('kv', REG_KEY, registry); } catch (e) { } }
export const profiles = () => (registry ? registry.profiles : []);
export const activeProfile = () => {
  if (!registry) return null;
  return registry.profiles.find((p: any) => p.id === registry.activeId) || registry.profiles[0] || null;
};
export const activeProfileId = () => (activeProfile() || {}).id || null;

/* ---------- documents ---------- */
export async function loadProfileDoc(id: string) {
  let doc: any = null;
  try { doc = await Store.get('kv', stateKeyFor(id)); } catch (e) { }
  /* An encrypted envelope is skipped — we cannot see inside it, and it is not
     plaintext data that could be corrupt. Everything else goes through the schema
     layer: `enforce` repairs what is merely missing and quarantines what is
     unrecognisable, so a read ALWAYS yields something usable; `report` only counts.
     Nothing here rewrites storage — it fixes the value in memory. */
  if (doc != null && !isEncryptedDoc(doc)) {
    if (validationMode() === 'enforce') {
      const { doc: fixed, report } = enforceProfileDoc(doc);
      if (report.repaired.length || report.quarantined.length) {
        recordRepair(report);
        try { await Store.set('kv', 'quarantine/' + id, { at: Date.now(), summary: report.summary, items: report.quarantined.slice(0, 20) }); } catch (e) { }
      }
      doc = fixed;
    } else {
      doc = validateOnRead('profileDoc', ProfileDocSchema, doc, 'profiles.loadProfileDoc');
    }
  }
  return doc;
}

/* Wire the save path for a profile: key + (optional) encryption. */
function bindPersistence(profile: any) {
  setSaveKey(stateKeyFor(profile.id));
  // A locked profile always installs a transform; it decides AT WRITE TIME
  // whether it can encrypt. Returning null means "skip this write", so a save
  // queued just before locking can never fall through as plaintext (or, worse,
  // be encrypted with a password that is no longer in memory).
  const locked = profile.auth && profile.auth.mode === 'password';
  setSaveTransform(locked ? ((doc: any) => (sessionPassword ? encryptDoc(sessionPassword, doc) : null)) : null);
}

export function applyProfileDoc(profile: any, doc: any) {
  setState(loadState(doc || defaultState()));
  bindPersistence(profile);
  syncScope();
  return state;
}

/* ---------- unlock / lock ---------- */
export const needsUnlock = (profile: any) => !!profile && profile.auth && profile.auth.mode !== 'none' && !sessionAlive(profile.id);
export const isLockedNow = () => { const p = activeProfile(); return needsUnlock(p); };

/* UNLOCK. Verification IS decryption — there is no stored verifier to test a guess
   against, and no second place the password can disagree with the data. The AES-GCM tag
   either authenticates or it does not, and a wrong password leaves nothing readable.

   The second factor is read from the DECRYPTED document, which is exactly why it is a
   second STEP and not a second secret: anyone who can decrypt can read it, so knowing
   the password bypasses it. The UI says so rather than implying more. */
export async function unlock(profile: any, password: string, totpCode: string, recoveryCode?: string, opts: { skipTotp?: boolean } = {}) {
  if (!profile) return { ok: false, error: 'no profile' };
  const auth = profile.auth || defaultAuth();
  if (auth.mode === 'none') return { ok: false, error: 'This profile has no lock.' };
  if (!password) return { ok: false, error: 'Enter the password.' };

  /* 1. THE ONLY TEST. */
  const stored = await loadProfileDoc(profile.id);
  if (!isEncryptedDoc(stored)) {
    /* Fail closed. A profile that says "password" but has readable data on disk is not
       protected, and waving it through would be the worst of both worlds. */
    return { ok: false, error: 'This profile has no encrypted data to open.' };
  }
  let doc: any;
  try { doc = await decryptDoc(password, stored); }
  catch (e) { return { ok: false, error: 'Wrong password.' }; }

  /* 2. The second factor, now that we can read it. */
  const da = docAuthOf(doc);
  let usedRecovery = -1;
  if (da.totp && da.totp.enabled) {
    if (recoveryCode) {
      usedRecovery = await matchRecovery(recoveryCode, da.recoverySalt, da.recovery);
      if (usedRecovery < 0) return { ok: false, needsTotp: true, error: 'That recovery code is not valid (or already used).' };
    } else if (opts.skipTotp) {
      /* biometric proved presence — the code is skipped, nothing else */
    } else if (!totpCode) {
      /* The password was RIGHT (it decrypted). We cannot know whether a code is needed
         until we can read the document, so the lock screen asks in two steps. */
      return { ok: false, needsTotp: true, error: 'Enter your one-time code.' };
    } else if (!(await verifyTotp(da.totp, totpCode))) {
      return { ok: false, needsTotp: true, error: 'That one-time code is not valid.' };
    }
  }

  /* 3. Consume a recovery code: one use, and the record lives INSIDE the document. */
  if (usedRecovery >= 0) {
    const remaining = (da.recovery || []).slice();
    remaining.splice(usedRecovery, 1);
    doc.auth = Object.assign({}, doc.auth || {}, { recovery: remaining });
    syncDocAuth(doc);
    try { await Store.set('kv', stateKeyFor(profile.id), await encryptDoc(password, doc)); } catch (e) { }
  }

  sessionPassword = password;
  bindPersistence(profile);          // from now on this profile's writes are encrypted
  markUnlocked(profile.id, auth.timeoutMinutes || 5);
  return { ok: true, doc, recoveryUsed: usedRecovery >= 0 };
}

/** Re-authenticate the CURRENT profile without applying anything — the gate on the
    account subsection. Same test: it must decrypt. */
export async function reauth(password: string, totpCode: string, recoveryCode?: string, opts: { skipTotp?: boolean } = {}) {
  const p = activeProfile();
  if (!p) return { ok: false, error: 'no profile' };
  const r = await unlock(p, password, totpCode, recoveryCode, opts);
  return { ok: r.ok, error: r.error, recoveryUsed: r.recoveryUsed };
}

/* The second factor lives in the document, and the document is `state`. A write of `state`
   that does not carry it would drop it, so anything that changes it in storage must change
   it in memory too — otherwise a save queued a moment earlier silently undoes the change. */
function syncDocAuth(doc: any) {
  if (state && doc && doc.auth) (state as any).auth = doc.auth;
}

/** The second factor for the ACTIVE profile, read from the decrypted document. */
export async function currentDocAuth(): Promise<any> {
  const p = activeProfile();
  if (!p || !sessionPassword) return defaultDocAuth();
  try {
    const doc = await loadProfileDoc(p.id);
    if (!isEncryptedDoc(doc)) return defaultDocAuth();
    return docAuthOf(await decryptDoc(sessionPassword, doc));
  } catch (e) { return defaultDocAuth(); }
}

/* Biometrics are an ADDITIONAL factor, never the only one: enrolling requires a password
   and two-factor to already be in place, so a lost device is never a lockout. The second
   factor lives in the document now, so this has to look there — reading the registry would
   mean it could never be satisfied. */
export async function canEnrollBiometric(profile: any) {
  const a = (profile && profile.auth) || defaultAuth();
  if (a.mode !== 'password') return { ok: false, error: 'Set a password first — biometrics are an extra factor, not a replacement.' };
  const da = await currentDocAuth();
  if (!da.totp || !da.totp.enabled) return { ok: false, error: 'Enable two-factor (TOTP) first — biometrics always require a second factor.' };
  return { ok: true };
}

/* There is deliberately no "unlock with biometrics" any more. WebAuthn proves presence
   and hands back no key material, so it can never decrypt — and a profile that opened on
   presence alone was not protected by anything. Biometric now does one thing: it asserts
   presence so the ONE-TIME CODE can be skipped. The password is still required. */
export async function assertBiometricSkip(profile: any) {
  const okBio = await assertBiometric(profile && profile.auth && profile.auth.credentialId);
  return okBio ? { ok: true } : { ok: false, error: 'Biometric check was not completed.' };
}

/* Choosing (or changing) a password. No verifier is minted any more — there is nothing
   to store but the fact of the lock. The document is written as ciphertext IMMEDIATELY,
   so a password profile is never left with readable data on disk. */
export async function setPassword(id: string, password: string) {
  const p = registry.profiles.find((x: any) => x.id === id);
  if (!p) return false;
  const keepTotp = (p.auth && p.auth.totp) || undefined;      // legacy field, dropped below
  p.auth = Object.assign(defaultAuth(), p.auth, {
    mode: 'password', salt: undefined, verifier: undefined,
  });
  delete (p.auth as any).totp;
  delete (p.auth as any).recovery;
  delete (p.auth as any).recoverySalt;
  await saveRegistry();
  sessionPassword = password;
  bindPersistence(p);
  markUnlocked(p.id, (p.auth.timeoutMinutes || 5));   // we are already in the app
  /* Persist NOW, encrypted. Without this a freshly-set password could leave the previous
     plaintext on disk until the next save. */
  try { await save.now(); } catch (e) { }
  return { ok: true };
}

/* Set (or clear) the second factor. It lives inside the document, so this needs the
   profile to be unlocked — the caller has already proved that. Returns the recovery
   codes, which are shown exactly once. */
export async function setSecondFactor(id: string, totp: any, opts: { mintRecovery?: boolean } = {}) {
  const p = registry.profiles.find((x: any) => x.id === id);
  if (!p) return { ok: false, error: 'no profile' };
  if (!sessionPassword) return { ok: false, error: 'Unlock the profile first.' };
  const doc = await loadProfileDoc(id);
  if (!isEncryptedDoc(doc)) return { ok: false, error: 'This profile has no encrypted data.' };
  let plain: any;
  try { plain = await decryptDoc(sessionPassword, doc); } catch (e) { return { ok: false, error: 'Could not open the profile.' }; }

  const current = docAuthOf(plain);
  const next: any = { ...current, totp: { ...current.totp, ...(totp || {}) } };
  let codes: string[] | null = null;
  if (opts.mintRecovery) {
    next.recoverySalt = newSalt();
    codes = newRecoveryCodes(10);
    next.recovery = await Promise.all(codes.map(c => hashRecovery(c, next.recoverySalt)));
  }
  plain.auth = next;
  syncDocAuth(plain);
  try { await Store.set('kv', stateKeyFor(id), await encryptDoc(sessionPassword, plain)); }
  catch (e) { return { ok: false, error: 'Could not save.' }; }
  return { ok: true, recoveryCodes: codes };
}

/** How many recovery codes are left, read from the decrypted document. */
export async function recoveryCount() {
  const p = activeProfile();
  if (!p || !sessionPassword) return 0;
  try {
    const doc = await loadProfileDoc(p.id);
    if (!isEncryptedDoc(doc)) return 0;
    const plain = await decryptDoc(sessionPassword, doc);
    return (docAuthOf(plain).recovery || []).length;
  } catch (e) { return 0; }
}

export function clearPassword(id: string) {
  const p = registry.profiles.find((x: any) => x.id === id);
  if (!p) return false;
  p.auth = Object.assign(defaultAuth(), p.auth, { mode: 'none', salt: undefined, verifier: undefined });
  delete (p.auth as any).totp;
  saveRegistry();
  sessionPassword = null;
  bindPersistence(p);
  return true;
}

export function lock() {
  sessionPassword = null;
  lockNow();
  /* NOT setSaveTransform(null). A null transform means "write the document as it is",
     which would put a locked profile on disk in PLAINTEXT the moment anything saved.
     The guard transform returns null for every write, so a locked profile writes
     nothing at all until it is unlocked and re-bound. */
  setSaveTransform(() => null);
}
export function keepAlive() {
  const p = activeProfile();
  if (p && p.auth && p.auth.mode !== 'none') touchSession(p.auth.timeoutMinutes || 5);
}

/* ---------- profile CRUD ---------- */
export async function createProfile(name: string, opts: any = {}) {
  const p = Object.assign(newProfileMeta(name), opts);
  registry.profiles.push(p);
  await saveRegistry();
  return p;
}
export async function updateProfile(id: string, patch: any) {
  const p = registry.profiles.find((x: any) => x.id === id);
  if (!p) return null;
  // A partial `auth` patch must MERGE with the existing config — assigning it
  // wholesale would silently drop the lock mode, salt and verifier.
  const prevAuth = p.auth;
  const { auth, ...rest } = patch || {};
  Object.assign(p, rest);
  if (auth) p.auth = Object.assign(defaultAuth(), prevAuth || {}, auth);
  await saveRegistry();
  return p;
}
export async function deleteProfile(id: string) {
  if (registry.profiles.length <= 1) return false;          // always keep one
  const i = registry.profiles.findIndex((p: any) => p.id === id);
  if (i < 0) return false;
  registry.profiles.splice(i, 1);
  try { await Store.del('kv', stateKeyFor(id)); } catch (e) { }
  if (registry.activeId === id) registry.activeId = registry.profiles[0].id;
  await saveRegistry();
  return true;
}
export async function switchProfile(id: string) {
  const p = registry.profiles.find((x: any) => x.id === id);
  if (!p || p.id === registry.activeId) return { ok: false, error: 'same profile' };
  save.now();                                   // flush the outgoing profile first
  registry.activeId = p.id;
  await saveRegistry();
  lock();
  return { ok: true, profile: p };
}

/* ---------- introspection ---------- */
export function profileInfo() {
  return profiles().map((p: any) => ({
    id: p.id, name: p.name, bio: p.bio || '', photo: p.photo || '',
    active: p.id === activeProfileId(),
    auth: {
      mode: (p.auth && p.auth.mode) || 'none',
      hasPassword: !!(p.auth && p.auth.verifier),
      totp: !!(p.auth && p.auth.totp && p.auth.totp.enabled),
      timeoutMinutes: (p.auth && p.auth.timeoutMinutes) || 5,
      hasCredential: !!(p.auth && p.auth.credentialId),
    },
  }));
}
export const isEncrypted = (doc: any) => isEncryptedDoc(doc);
/* Seconds until the unlocked session expires (0 when locked). */
export function sessionRemaining() {
  const s = sessionInfo();
  return s.until > Date.now() ? Math.ceil((s.until - Date.now()) / 1000) : 0;
}
export const touch = (profile?: any) => {
  const p = profile || activeProfile();
  if (p && p.auth && p.auth.mode !== 'none') touchSession(p.auth.timeoutMinutes || 5);
};
export { save };
