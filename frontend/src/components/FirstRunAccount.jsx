// Opening the local app: create a free Kentucky AI account or sign in, here in the app. Every other "Sign in" in the app opens
// this card too (lib/account.js openSignIn).
// The desktop app requires the account (founder 2026-12-04: "Okay lets start requiring an account"; backend
// ka_account.sign_in_required): the card has no "Continue without an account" and stays until the app is signed in.
// It is asked once: the sign-in is kept on this computer, counts offline, and is refreshed as the app is used (unused for
// 90 days, the platform asks again). A browser, developer or self-hosted install asks once and offers "Continue without
// an account" (or Escape) unless OTP_REQUIRE_SIGN_IN=1; OTP_REQUIRE_SIGN_IN=0 turns the card off everywhere.
// Creating an account or signing in happens here, in the app (email and password; owner decision: no browser hop; backend
// ka_account.password_auth), and needs the Terms box ticked (TermsAgreement.jsx, ka_terms.py): the button stays disabled
// until it is and the email and password are filled in. "Forgot password?" opens the reset page in the browser; the
// authenticator code is asked here when the account has one. The browser sign-in is offered only when the platform does
// not have in-app sign-in yet.
import { useEffect, useRef, useState } from "react";
import { useLocation } from "react-router";
import { OpenTakeoffMark } from "../brand/marks.jsx";
import UsageSetting from "./UsageSetting.jsx";
import { TermsCheckbox, acceptTerms } from "./TermsAgreement.jsx";
import { useDesktopUsage } from "../lib/desktopUsage.js";
import { continueWithoutAccount, openExternal, refreshAccount, startSignIn, useAccount } from "../lib/account.js";
import { api } from "../api.js";
import { openPortal } from "../lib/portal.js";
import "../styles/account.css";
import { tx } from "../i18n/index.js";

// Pages a person lands on from a link their own AI agent handed them: a task with one decision to make. The welcome
// waits for the next ordinary page instead of covering it (it is asked once, and still is).
const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/;
const MIN_PASSWORD = 8;       // the backend's ka_account.MIN_PASSWORD; the platform's own rule is the last word

export const TASK_PAGE = /^\/(approvals|marketplace)(\/|$)/;   // and the portal pane, where signing in happens

export default function FirstRunAccount() {
  const a = useAccount();
  const { pathname } = useLocation();
  const [waiting, setWaiting] = useState(false);
  const [err, setErr] = useState("");
  const [retry, setRetry] = useState(null);   // "signin" | "create" when sign-in was unavailable
  const [usage, changeUsage] = useDesktopUsage();
  const [agreed, setAgreed] = useState(false);
  const [mode, setMode] = useState("create");          // "create" | "signin"
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [otp, setOtp] = useState("");
  const [otpStep, setOtpStep] = useState(false);       // the account asked for its authenticator code
  const [codeStep, setCodeStep] = useState(false);     // a 6-digit code was emailed to confirm the address
  const [code, setCode] = useState("");
  const [note, setNote] = useState("");               // "We sent a code to …", "A new code is on its way."
  const [busy, setBusy] = useState(false);
  const [errCode, setErrCode] = useState("");
  const [asked, setAsked] = useState(null);           // {intent, next}: a "Sign in" elsewhere in the app opened the card
  const box = useRef(null);
  useEffect(() => {
    const onAsk = (e) => { const d = e.detail || {}; setAsked(d); setMode(d.intent === "create" ? "create" : "signin"); };
    window.addEventListener("otp:open-sign-in", onAsk);
    return () => window.removeEventListener("otp:open-sign-in", onAsk);
  }, []);
  const needsTerms = !!a.terms?.needs_acceptance;
  const required = !!a.required;
  const signed = a.state === "signed_in" || a.state === "offline";
  const open = a.loaded && a.available && !signed && (required || !!asked || (a.first_run && !TASK_PAGE.test(pathname)));
  // A modal dialog: focus moves into it and Tab stays inside it. When sign-in is required there is no way out; otherwise
  // Escape closes a card a "Sign in" button opened, or is "Continue without an account" on first run.
  useEffect(() => {
    if (!open) return undefined;
    const prev = document.activeElement;
    const focusables = () => Array.from(box.current?.querySelectorAll(
      'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])') || []);
    const t = setTimeout(() => { if (box.current && !box.current.contains(document.activeElement)) focusables()[0]?.focus(); }, 0);
    const onKey = (e) => {
      if (e.key === "Escape") {
        // when sign-in is not required: Escape closes a card a "Sign in" button opened, else it is "Continue without an account"
        if (!required) { e.preventDefault(); if (asked) setAsked(null); else continueWithoutAccount().catch(() => {}); }
        return;
      }
      if (e.key !== "Tab" || !box.current) return;
      const items = focusables();
      if (!items.length) { e.preventDefault(); return; }
      const first = items[0], last = items[items.length - 1];
      if (!box.current.contains(document.activeElement)) { e.preventDefault(); first.focus(); }
      else if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", onKey, true);
    return () => {
      clearTimeout(t);
      document.removeEventListener("keydown", onKey, true);
      if (prev && typeof prev.focus === "function" && document.contains(prev)) prev.focus();
    };
  }, [open, required, asked]);
  // The note about the anonymous install ID is shown once: seeing this dialog is what marks it as shown.
  const shown = open && usage.loaded && usage.available;
  useEffect(() => {
    if (shown && !usage.notice_seen) changeUsage({ notice_seen: true }).catch(() => {});
  }, [shown]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!open) return null;
  // The browser sign-in (#711): now only the fallback when this platform does not offer in-app sign-in yet (not_available).
  const goBrowser = async (intent) => {
    setErr(""); setRetry(null); setErrCode("");
    try {
      if (needsTerms) { await acceptTerms(a.terms); await refreshAccount(); }
      await startSignIn(intent); setWaiting(true);
    } catch (e) { setErr(e.message); setRetry(e.retryIntent || null); if (needsTerms) { setAgreed(false); refreshAccount(); } }
  };
  const emailOk = EMAIL.test(email.trim());
  const passwordOk = mode === "create" ? password.length >= MIN_PASSWORD : password.length > 0;
  const blocked = codeStep ? (!emailOk || busy || code.replace(/\s/g, "").length < 6)
    : (needsTerms && !agreed) || !emailOk || !passwordOk || busy || (otpStep && !otp.trim());
  // In-app sign-up / sign-in (owner decision: no browser hop). The password is sent once and only kept in this card's state
  // while it is open; it is cleared on success and never stored (backend ka_account.password_auth).
  const submit = async (e) => {
    e?.preventDefault?.();
    if (blocked) return;
    setErr(""); setErrCode(""); setBusy(true);
    try {
      if (codeStep) await api.accountVerify(email.trim(), code);
      else {
        if (needsTerms) { await acceptTerms(a.terms); }
        if (mode === "create") {
          const r = await api.accountSignup(email.trim(), password);
          if (r?.verification_required) {          // no account until the address is confirmed: the emailed code
            setPassword(""); setCodeStep(true); setNote(tx("We sent a 6-digit code to {{email}}. Enter it to confirm your email.", { email: r.email || email.trim() }));
            return;
          }
        } else await api.accountLogin(email.trim(), password, otpStep ? otp : "");
      }
      setPassword(""); setOtp(""); setOtpStep(false); setCode(""); setCodeStep(false); setNote("");
      await refreshAccount(true);
      const next = asked?.next;
      setAsked(null);
      if (next) openPortal(next);           // the portal page the "Sign in" was for
    } catch (ex) {
      const code = ex?.detail?.code || "";
      setErrCode(code);
      if (code === "otp_required") { setOtpStep(true); setErr(""); }
      else if (code === "email_not_verified") {   // the platform emailed a new code: confirm the address, then signed in
        setPassword(""); setCodeStep(true); setErr(""); setNote(ex.message);
      } else {
        setErr(ex.message);
        if (code === "terms_required" || code === "version_mismatch") { setAgreed(false); refreshAccount(true); }
      }
    } finally { setBusy(false); }
  };
  const switchMode = (m) => { setMode(m); setErr(""); setErrCode(""); setOtpStep(false); setOtp(""); setCodeStep(false); setCode(""); setNote(""); };
  const resend = async () => {
    setErr(""); setErrCode("");
    try { await api.accountResend(email.trim()); setNote(tx("A new code is on its way to {{email}}.", { email: email.trim() })); }
    catch (ex) { setErr(ex.message); setErrCode(ex?.detail?.code || ""); }
  };
  return (
    <div className="ka-firstrun-backdrop" role="presentation">
      <div className="ka-firstrun" role="dialog" aria-modal="true" aria-labelledby="ka-fr-h" aria-describedby="ka-fr-d" data-testid="first-run" ref={box}>
        <OpenTakeoffMark size={34} />
        <h2 id="ka-fr-h">{tx("Welcome to OpenTakeoff")}</h2>
        <p id="ka-fr-d">{tx("Create a free Kentucky AI account, or sign in. The same account connects your own AI agent and unlocks Kentucky AI features when you want them.")}</p>
        <ul><li>{tx("Your plans and projects are kept on this computer. Signed in, your workspace also syncs to your account, so you can restore it; you can turn that off in Settings.")}</li>
          <li>{required ? tx("Takeoff, estimating and bids are free.") : tx("Takeoff, estimating and bids work without an account.")}</li></ul>
        <UsageSetting usage={usage} change={changeUsage} compact />
        {a.state === "not_allowed" && <p role="alert" style={{ color: "var(--danger, #a33a2b)" }}><b>{tx("Your account can't use this app yet.")}</b> {a.message}</p>}
        <form className="ka-auth" onSubmit={submit} noValidate data-testid="first-run-form" data-mode={mode}>
          {codeStep ? (<>
            {note && <p role="status" data-testid="first-run-code-sent">{note}</p>}
            <label className="ka-field"><span>{tx("6-digit code")}</span>
              <input type="text" inputMode="numeric" className="ot-input" autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)}
                autoFocus data-testid="first-run-code" /></label>
            {err && <p role="alert" data-testid="first-run-error" data-code={errCode} style={{ color: "var(--danger, #a33a2b)" }}>{err}</p>}
            <div className="ka-actions">
              <button type="submit" className="ot-btn ot-btn-primary ot-btn-block" data-testid="first-run-verify" disabled={blocked}>{busy ? tx("Checking…") : tx("Confirm email")}</button>
              <button type="button" className="ot-btn ot-btn-block" data-testid="first-run-resend" disabled={busy} onClick={resend}>{tx("Resend code")}</button>
              <button type="button" className="ot-btn ot-btn-ghost ot-btn-block" data-testid="first-run-code-back" onClick={() => switchMode("signin")}>{tx("Back to sign in")}</button>
            </div>
          </>) : (<>
          <label className="ka-field"><span>{tx("Email")}</span>
            <input type="email" className="ot-input" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)}
              disabled={otpStep} required data-testid="first-run-email" /></label>
          <label className="ka-field"><span>{tx("Password")}</span>
            <input type="password" className="ot-input" autoComplete={mode === "create" ? "new-password" : "current-password"} value={password}
              onChange={(e) => setPassword(e.target.value)} disabled={otpStep} required minLength={mode === "create" ? MIN_PASSWORD : undefined}
              data-testid="first-run-password" /></label>
          {mode === "create" && <small className="ka-terms-note">{tx("At least {{n}} characters.", { n: MIN_PASSWORD })}</small>}
          {otpStep && (
            <label className="ka-field"><span>{tx("Code from your authenticator app")}</span>
              <input type="text" inputMode="numeric" className="ot-input" autoComplete="one-time-code" value={otp} onChange={(e) => setOtp(e.target.value)}
                autoFocus data-testid="first-run-otp" /></label>
          )}
          {mode === "signin" && a.password_reset_url && (
            <a href={a.password_reset_url} target="_blank" rel="noopener noreferrer" className="ka-forgot" data-testid="first-run-forgot"
              onClick={(e) => { e.preventDefault(); openExternal(a.password_reset_url).catch(() => {}); }}>{tx("Forgot password?")}</a>
          )}
          {needsTerms && <TermsCheckbox terms={a.terms} checked={agreed} onChange={setAgreed} />}
          {waiting && <p role="status">{tx("Opening Kentucky AI…")}</p>}
          {err && <p role="alert" data-testid="first-run-error" data-code={errCode} style={{ color: "var(--danger, #a33a2b)" }}>{err}
            {retry && <> <button type="button" className="ot-btn ot-btn-sm" onClick={() => goBrowser(retry)}>{tx("Retry")}</button></>}</p>}
          <div className="ka-actions">
            {mode === "create"
              ? <button type="submit" className="ot-btn ot-btn-primary ot-btn-block" data-testid="first-run-create" disabled={blocked}>{busy ? tx("Creating your account…") : tx("Create a free account")}</button>
              : <button type="submit" className="ot-btn ot-btn-primary ot-btn-block" data-testid="first-run-signin" disabled={blocked}>{busy ? tx("Signing in…") : tx("Sign in")}</button>}
            {(errCode === "not_available" || errCode === "browser_sign_in_required") && (
              <button type="button" className="ot-btn ot-btn-block" data-testid="first-run-browser" disabled={needsTerms && !agreed}
                onClick={() => goBrowser(mode === "create" ? "create" : "signin")}>{tx("Use your browser instead")}</button>
            )}
            {mode === "create"
              ? <button type="button" className="ot-btn ot-btn-ghost ot-btn-block" data-testid="first-run-to-signin" onClick={() => switchMode("signin")}>{tx("Already have an account? Sign in")}</button>
              : <button type="button" className="ot-btn ot-btn-ghost ot-btn-block" data-testid="first-run-to-create" onClick={() => switchMode("create")}>{tx("New here? Create a free account")}</button>}
            {!required && <button type="button" className="ot-btn ot-btn-ghost ot-btn-block ka-firstrun-skip" data-testid="first-run-skip" onClick={() => continueWithoutAccount().catch((e) => setErr(e.message))}>{tx("Continue without an account")}</button>}
          </div>
          </>)}
        </form>
      </div>
    </div>
  );
}
