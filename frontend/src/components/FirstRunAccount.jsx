// Opening the local app: create a free Kentucky AI account or sign in (both on the platform, in the system browser).
// Founder 2026-12-07: "a free account is required regardless". So the card stays until the app is signed in (a remembered
// sign-in counts offline) and offers only "Create a free account" and "Sign in"; takeoff, estimating and bids stay free.
// OTP_REQUIRE_SIGN_IN=0 stated (a developer checkout, an e2e run, a self-host without Kentucky AI) brings back "Continue
// without an account" (or Escape), and the sidebar's Finish setup list keeps nudging (backend: ka_account.sign_in_required).
import { useEffect, useRef, useState } from "react";
import { useLocation } from "react-router";
import { OpenTakeoffMark } from "../brand/marks.jsx";
import UsageSetting from "./UsageSetting.jsx";
import { useDesktopUsage } from "../lib/desktopUsage.js";
import { continueWithoutAccount, startSignIn, useAccount } from "../lib/account.js";
import "../styles/account.css";
import { tx } from "../i18n/index.js";

// Pages a person lands on from a link their own AI agent handed them: a task with one decision to make. The welcome
// waits for the next ordinary page instead of covering it (it is asked once, and still is).
export const TASK_PAGE = /^\/(approvals|marketplace)(\/|$)/;   // and the portal pane, where signing in happens

export default function FirstRunAccount() {
  const a = useAccount();
  const { pathname } = useLocation();
  const [waiting, setWaiting] = useState(false);
  const [err, setErr] = useState("");
  const [retry, setRetry] = useState(null);   // "signin" | "create" when sign-in was unavailable
  const [usage, changeUsage] = useDesktopUsage();
  const box = useRef(null);
  const required = !!a.required;
  const signed = a.state === "signed_in" || a.state === "offline";
  const open = a.loaded && a.available && !signed && (required || (a.first_run && !TASK_PAGE.test(pathname)));
  // A modal dialog: focus moves into it, Tab stays inside it, Escape closes it (it is "Continue without an account").
  useEffect(() => {
    if (!open) return undefined;
    const prev = document.activeElement;
    const focusables = () => Array.from(box.current?.querySelectorAll(
      'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])') || []);
    const t = setTimeout(() => { if (box.current && !box.current.contains(document.activeElement)) focusables()[0]?.focus(); }, 0);
    const onKey = (e) => {
      if (e.key === "Escape") {
        if (!required) { e.preventDefault(); continueWithoutAccount().catch(() => {}); }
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
  }, [open, required]);
  // The note about the anonymous install ID is shown once: seeing this dialog is what marks it as shown.
  const shown = open && usage.loaded && usage.available;
  useEffect(() => {
    if (shown && !usage.notice_seen) changeUsage({ notice_seen: true }).catch(() => {});
  }, [shown]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!open) return null;
  const go = async (intent) => {
    setErr(""); setRetry(null);
    try { await startSignIn(intent); setWaiting(true); } catch (e) { setErr(e.message); setRetry(e.retryIntent || null); }
  };
  return (
    <div className="ka-firstrun-backdrop" role="presentation">
      <div className="ka-firstrun" role="dialog" aria-modal="true" aria-labelledby="ka-fr-h" aria-describedby="ka-fr-d" data-testid="first-run" ref={box}>
        <OpenTakeoffMark size={34} />
        <h2 id="ka-fr-h">{tx("Welcome to OpenTakeoff")}</h2>
        <p id="ka-fr-d">{tx("Create a free Kentucky AI account, or sign in. The same account connects your own AI agent and unlocks Kentucky AI features when you want them.")}</p>
        <ul><li>{tx("Your plans and projects stay on this computer.")}</li>
          <li>{required ? tx("Takeoff, estimating and bids are free.") : tx("Takeoff, estimating and bids work without an account.")}</li>
          {/* the paid part said up front (new-user walk 2026-12-18: nothing on the first screen mentioned usage billing) */}
          <li>{tx("AI plan reading, AI takeoff and the Assistant are billed per use, after the free amount, with a monthly limit you set.")}</li></ul>
        <UsageSetting usage={usage} change={changeUsage} compact />
        {a.state === "not_allowed" && <p role="alert" style={{ color: "var(--danger, #a33a2b)" }}><b>{tx("Your account can't use this app yet.")}</b> {a.message}</p>}
        {waiting && <p role="status">{tx("Opening Kentucky AI…")}</p>}
        {err && <p role="alert" style={{ color: "var(--danger, #a33a2b)" }}>{err}
          {retry && <> <button type="button" className="ot-btn ot-btn-sm" onClick={() => go(retry)}>{tx("Retry")}</button></>}</p>}
        <div className="ka-actions">
          <button type="button" className="ot-btn ot-btn-primary ot-btn-block" data-testid="first-run-create" onClick={() => go("create")}>{tx("Create a free account")}</button>
          <button type="button" className="ot-btn ot-btn-block" data-testid="first-run-signin" onClick={() => go("signin")}>{tx("Sign in")}</button>
          {!required && <button type="button" className="ot-btn ot-btn-ghost ot-btn-block ka-firstrun-skip" data-testid="first-run-skip" onClick={() => continueWithoutAccount().catch((e) => setErr(e.message))}>{tx("Continue without an account")}</button>}
        </div>
      </div>
    </div>
  );
}
