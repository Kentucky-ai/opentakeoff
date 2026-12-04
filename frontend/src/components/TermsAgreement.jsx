// The Kentucky AI Terms of Service and Privacy Policy (backend ka_terms.py).
//
// TermsCheckbox: the one required box, "I agree to the Terms of Service and Privacy Policy", both names linked to the
// hosted pages (their addresses come from the server's config). The account card (FirstRunAccount.jsx) keeps Create
// account and Sign in disabled until it is ticked.
//
// TermsPrompt: a signed-in app whose accepted version is older than the one Kentucky AI now requires shows the box again,
// once, until it is ticked. Nothing else in the app is reachable while it is open.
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
  const box = useRef(null);
  const signed = a.state === "signed_in" || a.state === "offline";
  const open = a.loaded && a.available && signed && !!a.terms?.needs_acceptance;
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
    try { await acceptTerms(a.terms); await refreshAccount(); }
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
        {err && <p role="alert" style={{ color: "var(--danger, #a33a2b)" }}>{err}</p>}
        <div className="ka-actions">
          <button type="button" className="ot-btn ot-btn-primary ot-btn-block" disabled={!agreed || busy} onClick={go} data-testid="terms-continue">
            {busy ? tx("Saving…") : tx("Continue")}</button>
        </div>
      </div>
    </div>
  );
}
