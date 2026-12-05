// The one required box, "I agree to the Terms of Service and Privacy Policy" (TermsAgreement.jsx, backend ka_terms.py).
// Both names link to the hosted pages; their addresses come from the server's config (terms.terms_url, terms.privacy_url).
// Under it, in plain words, what agreeing means for the workspace: it syncs, and unless turned off in Settings it is also
// used to train Kentucky AI models (backend cloud_backup.py).
import { openExternal } from "../lib/account.js";
import { Tx } from "../i18n/Tx.jsx";
import { tx } from "../i18n/index.js";

export const SYNC_AND_TRAINING = "Your workspace syncs to your account. Unless you turn it off in Settings, your synced workspace, including projects, plans, takeoffs, corrections and Assistant conversations, is also used to train and improve Kentucky AI models.";

function ExternalLink({ href, children }) {
  return (
    <a href={href} target="_blank" rel="noopener noreferrer"
      onClick={(e) => { e.preventDefault(); openExternal(href).catch(() => {}); }}>{children}</a>
  );
}

export function TermsCheckbox({ terms, checked, onChange, id = "ka-terms-agree" }) {
  if (!terms) return null;
  return (
    <label className="ka-terms" htmlFor={id} data-testid="terms-agree-label">
      <input id={id} type="checkbox" required checked={checked} onChange={(e) => onChange(e.target.checked)} data-testid="terms-agree" />
      <span><Tx k={"I agree to the <0>Terms of Service</0> and <1>Privacy Policy</1>"}
        c={[<ExternalLink href={terms.terms_url} />, <ExternalLink href={terms.privacy_url} />]} />
        <small className="ka-terms-note" data-testid="terms-sync-training">{tx("Your workspace syncs to your account. Unless you turn it off in Settings, your synced workspace, including projects, plans, takeoffs, corrections and Assistant conversations, is also used to train and improve Kentucky AI models.")}</small></span>
    </label>
  );
}

