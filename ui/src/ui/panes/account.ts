// aira · src/ui/panes/account.ts
// Account — the security settings, behind a re-authentication gate.
//
// Everything here changes how the profile is protected, so it is not enough to be in an
// unlocked session: you must prove the password again. A walk-up attacker on an unlocked
// machine is exactly the case this is for.
//
// The model, stated plainly because it matters:
//   * the PASSWORD is the only thing that decrypts;
//   * verification IS decryption — there is no stored verifier to test a guess against;
//   * two-factor is a second STEP, and it lives inside the encrypted document, so anyone
//     who knows the password can bypass it. It is not a second secret.

import { el, esc } from '../../lib/utils.js';
import { t } from '../../app/i18n.js';
import { APP_NAME, APP_VERSION } from '../../config.js';
import {
  AUTH_LIMITS, biometricAvailable, defaultAuth, enrollBiometric, groupSecret,
  newTotpSecret, normalizeTotp, otpauthUri, verifyTotp,
} from '../../app/auth.js';
import {
  activeProfile, canEnrollBiometric, clearPassword, reauth,
  recoveryCount, setPassword, setSecondFactor, updateProfile,
} from '../../app/profiles.js';
import { qrSvg } from '../../lib/qr.js';
import { openModal, toast } from '../overlays.js';
import { head, note, field, row, btn, textInput, checkboxRow } from './common.js';

/* Granted once per session, in memory only — a reload asks again. */
let granted = false;
export const accountGranted = () => granted;
export const resetAccountGate = () => { granted = false; };

export function accountPane(): HTMLElement {
  const wrap = el('div', 'pane', null);
  wrap.appendChild(head('account', false));
  const rerender = () => { const host = wrap.parentElement; if (host) { host.innerHTML = ''; host.appendChild(accountPane()); } };

  if (!granted) { wrap.appendChild(gate(rerender)); return wrap; }

  const p = activeProfile();
  if (!p) { wrap.appendChild(note(t('account.noProfile'))); return wrap; }
  const auth = Object.assign(defaultAuth(), p.auth || {});

  /* ---------------- password ---------------- */
  wrap.appendChild(el('div', 'pane-sec', t('account.password')));
  const isLocked = auth.mode === 'password';
  wrap.appendChild(note(esc(isLocked ? t('account.passwordOn') : t('account.passwordOff'))));
  const pw1 = textInput('', 'password', t('account.newPassword'));
  const pw2 = textInput('', 'password', t('account.repeat'));
  wrap.append(field(t('account.newPassword'), pw1), field(t('account.repeat'), pw2));
  const setBtn = btn(isLocked ? t('account.changePassword') : t('account.setPassword'), 'btn primary');
  setBtn.onclick = async () => {
    if (!pw1.value) { toast(t('account.needPassword'), 'err'); return; }
    if (pw1.value !== pw2.value) { toast(t('account.mismatch'), 'err'); return; }
    await setPassword(p.id, pw1.value);
    toast(t('account.passwordSet'), 'ok');
    rerender();
  };
  const offBtn = btn(t('account.removePassword'), 'btn ghost');
  offBtn.onclick = () => {
    if (!confirm(t('account.removeConfirm'))) return;
    clearPassword(p.id);
    toast(t('account.passwordRemoved'), 'ok');
    rerender();
  };
  wrap.appendChild(row(setBtn, isLocked ? offBtn : el('span', '', '')));

  const timeoutIn = textInput(String(auth.timeoutMinutes || 5), 'number');
  timeoutIn.min = '1'; timeoutIn.max = String(AUTH_LIMITS.maxTimeoutMinutes);
  timeoutIn.onchange = async () => {
    await updateProfile(p.id, { auth: { timeoutMinutes: Math.min(AUTH_LIMITS.maxTimeoutMinutes, Math.max(1, parseInt(timeoutIn.value) || 5)) } });
    toast(t('account.saved'), 'ok');
  };
  wrap.appendChild(field(t('account.timeout'), timeoutIn));

  /* ---------------- two-factor ---------------- */
  wrap.appendChild(el('div', 'pane-sec', t('account.twoFactor')));
  let totpOn = false;
  try { const doc = null; totpOn = false; } catch (e) { }
  /* Read from the decrypted document — that is where it lives. */
  const twoNote = note(t('account.tfChecking'));
  wrap.appendChild(twoNote);
  recoveryCount().then((n) => {
    twoNote.innerHTML = esc(t('account.tfState', { n }));
  }).catch(() => { });

  const setup = btn(t('account.setupTotp'), 'btn primary');
  setup.onclick = () => openTotpSetup(p, rerender);
  wrap.appendChild(setup);

  wrap.appendChild(note(esc(t('account.tfLimit'))));

  /* ---------------- biometric ----------------
     The gate depends on the DOCUMENT (does two-factor exist?), so it resolves async.
     The pane itself must return an element synchronously, so this section fills itself
     in when the answer arrives. */
  wrap.appendChild(el('div', 'pane-sec', t('account.biometric')));
  const bioBox = el('div', '', null);
  wrap.appendChild(bioBox);
  canEnrollBiometric(p).then((allowed) => {
    if (!biometricAvailable()) { bioBox.appendChild(note(t('account.bioUnavailable'))); return; }
    const enrolled = !!auth.credentialId;
    bioBox.appendChild(note(esc(enrolled ? t('account.bioOn') : t('account.bioOff'))));
    const eb = btn(enrolled ? t('account.bioReenroll') : t('account.bioEnroll'), 'btn');
    eb.disabled = !allowed.ok && !enrolled;
    eb.onclick = async () => {
      const ok = await canEnrollBiometric(activeProfile());
      if (!ok.ok) { toast(ok.error as string, 'err'); return; }
      const id = await enrollBiometric(p.name);
      if (!id) { toast(t('account.bioFailed'), 'err'); return; }
      await updateProfile(p.id, { auth: { credentialId: id } });
      toast(t('account.bioEnrolled'), 'ok');
      rerender();
    };
    bioBox.appendChild(eb);
    if (!allowed.ok) bioBox.appendChild(note(esc(String(allowed.error))));
    bioBox.appendChild(note(esc(t('account.bioScope'))));
  }).catch(() => { bioBox.appendChild(note(t('account.bioUnavailable'))); });

  return wrap;
}

/* ---------------- the re-auth gate ---------------- */
function gate(rerender: () => void): HTMLElement {
  const box = el('div', 'gate', null);
  box.appendChild(el('div', 'pane-sec', t('account.gate')));
  box.appendChild(note(t('account.gateWhy')));
  const pw = textInput('', 'password', t('account.password'));
  const code = textInput('', 'text', t('account.code'));
  const err = el('div', 'lock-err', '');
  err.hidden = true;
  const go = btn(t('account.gateGo'), 'btn primary');
  const attempt = async () => {
    err.hidden = true;
    const r: any = await reauth(pw.value, code.value);
    if (r.ok) { granted = true; rerender(); return; }
    if (r.needsTotp) { code.style.display = ''; }
    err.hidden = false; err.textContent = r.error || t('account.gateFailed');
  };
  go.onclick = attempt;
  [pw, code].forEach(i => i.addEventListener('keydown', (e: any) => { if (e.key === 'Enter') attempt(); }));
  box.append(field(t('account.password'), pw), field(t('account.code'), code), err, go);
  pw.focus();
  return box;
}

/* ---------------- TOTP setup: its own prompt ----------------
   The APP generates the secret. The QR is a convenience; the reveal-key button is the
   reliable path, because a QR can fail to scan and a key can always be typed. */
function openTotpSetup(profile: any, onDone: () => void) {
  const secret = newTotpSecret(20);
  const cfg = normalizeTotp({ enabled: true, secret, digits: 6, period: 30, hash: 'SHA-1' });
  const uri = otpauthUri({ issuer: APP_NAME, account: profile.name, secret, digits: cfg.digits, period: cfg.period, hash: cfg.hash });

  const m = openModal('<div id="ts"></div>');
  m.box.classList.add('modal-wide');
  const host = m.box.querySelector('#ts') as HTMLElement;

  const draw = (revealed: boolean, codes: string[] | null) => {
    host.innerHTML = '';
    host.appendChild(el('h3', '', t('account.totpTitle')));
    if (codes) {
      host.appendChild(el('p', 'dim', t('account.recoveryShownOnce')));
      const list = el('div', 'recovery-codes', null);
      for (const c of codes) list.appendChild(el('code', 'rc', c));
      host.appendChild(list);
      const copy = btn(t('account.copyCodes'), 'btn');
      copy.onclick = () => { try { navigator.clipboard.writeText(codes.join('\n')); toast(t('account.copied'), 'ok'); } catch (e) { } };
      const done = btn(t('common.done'), 'btn primary');
      done.onclick = () => { m.close(); onDone(); };
      host.appendChild(row(copy, done));
      return;
    }

    host.appendChild(el('p', 'dim', t('account.scanOrKey')));
    const qr = el('div', 'qr-wrap', null);
    qr.innerHTML = qrSvg(uri, { ecc: 'M', size: 200, label: t('account.qrLabel') });
    host.appendChild(qr);

    const keyBox = el('div', 'key-box', null);
    keyBox.innerHTML = revealed
      ? '<code class="secret">' + esc(groupSecret(secret)) + '</code>'
      : '<button type="button" class="btn ghost reveal">' + esc(t('account.revealKey')) + '</button>';
    host.appendChild(keyBox);
    const reveal = keyBox.querySelector('.reveal') as HTMLElement;
    if (reveal) reveal.onclick = () => draw(true, null);
    if (revealed) {
      const cp = btn(t('account.copyKey'), 'btn ghost');
      cp.onclick = () => { try { navigator.clipboard.writeText(secret); toast(t('account.copied'), 'ok'); } catch (e) { } };
      keyBox.appendChild(cp);
    }

    const codeIn = textInput('', 'text', t('account.confirmCode'));
    codeIn.setAttribute('inputmode', 'numeric');
    host.appendChild(field(t('account.confirmCode'), codeIn));

    const err = el('div', 'lock-err', ''); err.hidden = true;
    host.appendChild(err);

    const on = btn(t('account.turnOn'), 'btn primary');
    on.onclick = async () => {
      const good = await verifyTotp(cfg, codeIn.value);
      if (!good) { err.hidden = false; err.textContent = t('account.codeBad'); return; }
      const r: any = await setSecondFactor(profile.id, cfg, { mintRecovery: true });
      if (!r.ok) { err.hidden = false; err.textContent = r.error || t('account.saveFailed'); return; }
      toast(t('account.tfOn'), 'ok');
      draw(false, r.recoveryCodes || []);
    };
    const other = btn(t('account.otherMethod'), 'btn ghost');
    other.onclick = async () => {
      const r: any = await setSecondFactor(profile.id, cfg, { mintRecovery: true });
      if (!r.ok) { err.hidden = false; err.textContent = r.error || t('account.saveFailed'); return; }
      toast(t('account.tfOn'), 'ok');
      draw(false, r.recoveryCodes || []);
    };
    const cancel = btn(t('common.cancel'), 'btn ghost');
    cancel.onclick = () => m.close();
    host.appendChild(row(on, other, cancel));
    host.appendChild(note(esc(t('account.tfLimit'))));
  };

  draw(false, null);
}
