// The Kentucky AI Terms of Service and Privacy Policy (backend ka_terms.py).
//
// TermsCheckbox: the one required box, "I agree to the Terms of Service and Privacy Policy", both names linked to the
// hosted pages (their addresses come from the server's config). The account card (FirstRunAccount.jsx) keeps Create
// account and Sign in disabled until it is ticked.
//
// TermsPrompt: a signed-in app whose accepted version is older than the one Kentucky AI now requires shows the box again,
// once, until it is ticked. Nothing else in the app is reachable while it is open. Someone who had turned "Help improve
// Kentucky AI models" off keeps it off unless they choose otherwise here: "Keep excluded" is the default, "Allow new data
// from now on" turns it on (from now on only; Settings can change it again).
import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { refreshAccount, useAccount } from "../lib/account.js";
import { tx } from "../i18n/index.js";
import { TermsCheckbox } from "./TermsCheckbox.jsx";
import "../styles/account.css";

export { TermsCheckbox };

/** Record the box for the versions shown. Resolves to the new terms view; throws with the server's words. */
export async function acceptTerms(terms) {
  return api.acceptTerms(terms.terms_version, terms.privacy_version);
}

export default function TermsPrompt() {
  const a = useAccount();
  const [agreed, setAgreed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [excluded, setExcluded] = useState(false);     // training was off before these Terms
  const [allow, setAllow] = useState(false);           // "Allow new data from now on"; off = "Keep excluded"
  const box = useRef(null);
  const signed = a.state === "signed_in" || a.state === "offline";
  const open = a.loaded && a.available && signed && !!a.terms?.needs_acceptance;
  useEffect(() => {
    if (!open || !a.terms?.updated) return;
    api.cloudSync().then((v) => setExcluded(v?.training === false)).catch(() => {});
  }, [open, a.terms?.updated]);
  useEffect(() => {
    if (!open) return undefined;
    const t = setTimeout(() => box.current?.querySelector("input")?.focus(), 0);
    const onKey = (e) => {     // Tab stays inside; there is no Escape: the box is required
      if (e.key !== "Tab" || !box.current) return;
      const items = Array.from(box.current.querySelectorAll("a[href], input:not([disabled]), button:not([disabled])"));
      if (!items.length) return;
      const first = items[0], last = items[items.length - 1];
      if (!box.current.contains(document.activeElement)) { e.preventDefault(); first.focus(); }
      else if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", onKey, true);
    return () => { clearTimeout(t); document.removeEventListener("keydown", onKey, true); };
  }, [open]);
  if (!open) return null;
  const go = async () => {
    setBusy(true); setErr("");
    try {
      await acceptTerms(a.terms);
      if (excluded && allow) await api.setCloudTraining(true);
      await refreshAccount();
    }
    catch (e) { setErr(e.message); await refreshAccount(); setAgreed(false); }
    finally { setBusy(false); }
  };
  return (
    <div className="ka-firstrun-backdrop" role="presentation">
      <div className="ka-firstrun" role="dialog" aria-modal="true" aria-labelledby="ka-terms-h" data-testid="terms-prompt" ref={box}>
        <h2 id="ka-terms-h">{a.terms.updated ? tx("We've updated our Terms of Service and Privacy Policy") : tx("Terms of Service and Privacy Policy")}</h2>
        <p>{a.terms.updated
          ? tx("Please review the updated Terms of Service and Privacy Policy. Tick the box to keep using your Kentucky AI account in this app.")
          : tx("Please review the Terms of Service and Privacy Policy for your Kentucky AI account.")}</p>
        <TermsCheckbox terms={a.terms} checked={agreed} onChange={setAgreed} id="ka-terms-reagree" />
        {excluded && (
          <fieldset className="ka-terms-choice" data-testid="terms-training-choice" style={{ border: 0, padding: 0, margin: "12px 0 0" }}>
            <legend style={{ font: "600 14px/1.4 var(--f-body, system-ui)", marginBottom: 4 }}>{tx("You had turned off \"Help improve Kentucky AI models\".")}</legend>
            <label style={{ display: "flex", gap: 8 }}><input type="radio" name="ka-training" checked={!allow} onChange={() => setAllow(false)} data-testid="terms-keep-excluded" />{tx("Keep excluded")}</label>
            <label style={{ display: "flex", gap: 8 }}><input type="radio" name="ka-training" checked={allow} onChange={() => setAllow(true)} data-testid="terms-allow-new" />{tx("Allow new data from now on")}</label>
            <p style={{ margin: "4px 0 0", fontSize: 13 }}>{tx("Either way, nothing already excluded is used, and you can change this in Settings.")}</p>
          </fieldset>
        )}
        {err && <p role="alert" style={{ color: "var(--danger, #a33a2b)" }}>{err}</p>}
        <div className="ka-actions">
          <button type="button" className="ot-btn ot-btn-primary ot-btn-block" disabled={!agreed || busy} onClick={go} data-testid="terms-continue">
            {busy ? tx("Saving…") : tx("Continue")}</button>
        </div>
      </div>
    </div>
  );
}
