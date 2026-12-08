// The one locked-feature component (with its AddFeatureAction): a Kentucky AI paid feature this company has not added,
// said plainly in place of what it would show (never a silent gap and never a generic failure). Shown where the
// backend answers 402 paid_feature_locked (api.js puts the detail on error.paidFeature), where a summary says the
// feature is locked (the plan index's state "locked"), or where GET /api/ka/account says it is off.
//
// Signed out of Kentucky AI → "Sign in to Kentucky AI": the account's sign-in (POST /api/account/start, then the
// platform's authorize page in the system browser; lib/account.js startSignIn).
// Signed in without the feature → "Add <feature>": the in-app Marketplace at that item (pages/Marketplace.jsx), which
// adds it on the platform. Greyed out, with "Ask your company owner to add this", for a team member the platform does
// not let add paid features (can_add_features, the company's can_add_paid); using a feature the company has never is.
// "Check again" asks Kentucky AI afresh so the page turns the feature on without a reload.
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { Icon } from "../brand/icons.jsx";
import { usePaidFeatures } from "../hooks/useKentuckyExtensions.js";
import { addFeatureAction, marketplacePath } from "../lib/kaAccess.js";
import { refreshNow, startSignIn } from "../lib/account.js";
import { indexLockDetail, indexLocked } from "../lib/planContentGate.js";
import { toast } from "../lib/toast.js";
import { marketplaceOpenNow, useMarketplaceOpen } from "../lib/marketplace.js";
import AddCardCard from "./AddCardCard.jsx";
import { usePaywallShown } from "../lib/paywallEvent.js";
import "./paidFeatureLocked.css";
import "../styles/account.css";
import { tx } from "../i18n/index.js";

export const SIGNED_OUT_AI = tx("Sign in to Kentucky AI to use AI features.");

export const PAID_FEATURE_INFO = {
  plan_indexer: { name: "Plan Indexer", title: tx("Add Plan Indexer"),
    unlocks: tx("The Plan Indexer reads the schedules, rooms, tags, callouts and specifications on your drawings so you can take off and check against them.") },
  hosted_models: { name: "Kentucky AI models", title: tx("Add Kentucky AI models"),
    unlocks: tx("The assistant and every AI feature in this app run on Kentucky AI models. To use your own AI subscription instead, connect your agent to OpenTakeoff's MCP server.") },
  mail_ingestion: { name: "Kentucky AI models", title: tx("Sign in to Kentucky AI"),
    unlocks: tx("Sign in to Kentucky AI and the app reads your connected mailbox with your company's AI models, filing bid invites, addenda and RFI replies to the right job on its own. It costs only the AI use.") },
  teams: { name: "Teams", title: tx("Add Teams"),
    unlocks: tx("Teams lets everyone in your company work on the same projects together, live.") },
  cloud_backup: { name: "Cloud Backup", title: tx("Add Cloud Backup"),
    unlocks: tx("Cloud Backup is a paid add-on: every night your whole workspace is copied, checked and kept on your Kentucky AI account, and you can restore from it here. Without it nothing leaves this computer.") },
};

/** The 402 paid_feature_locked detail an API error carries, or null. */
export const paidFeatureOf = (error) => (error && typeof error === "object" && error.paidFeature) || null;

/** The plan index summary says the Plan Indexer is not added: its graph-derived parts are absent, not empty. */
export const indexerLocked = (index) => indexLocked(index);
export { indexLockDetail };

/** The "Add <feature>" action on its own: "Sign in to Kentucky AI" when signed out, the Marketplace at the item when
 *  allowed, and a greyed-out button with "Ask your company owner to add this" when not. */
export function AddFeatureAction({ feature, view: given = null, label, className = "ot-btn ot-btn-primary", signedIn: hint }) {
  const live = usePaidFeatures();
  const nav = useNavigate();
  const market = useMarketplaceOpen();
  const [err, setErr] = useState("");
  const ka = given || live;
  const info = PAID_FEATURE_INFO[feature] || { title: tx("Add {{feature}}", { feature }) };
  const view = typeof hint === "boolean" && !ka.loaded ? { ...ka, signed_in: hint } : ka;
  const act = addFeatureAction(view, feature);
  if (!market) return null;   // Marketplace closed until it opens: no add or sign-in upsell (lib/marketplace.js)
  if (act.kind === "sign_in") return (
    <button type="button" className={`${className} locked-cta`} data-locked-feature={feature} title={err || undefined}
      onClick={() => { setErr(""); startSignIn().catch((e) => { setErr(e?.message || ""); nav("/settings#account-ai"); }); }}>
      {tx("Sign in to Kentucky AI")}</button>
  );
  const text = label || tx(info.title);
  if (act.disabled) return <span className="pf-add-off" title={act.title} data-locked-feature={feature}><button type="button" className={className} disabled>{text}</button><span className="ot-sr">{act.title}</span></span>;
  return <Link className={`${className} locked-cta`} data-locked-feature={feature} to={act.href}><Icon name="lock" size={14} />{text}</Link>;
}

/** A short inline "Add Plan Indexer" note where a Plan Indexer read would have answered (search, a sweep, a scale read). */
export function PlanIndexerNote({ text = "This reads the drawings, which needs the Plan Indexer.", className = "" }) {
  if (!useMarketplaceOpen()) return null;   // the Indexer is hidden until the Marketplace opens
  return (
    <p className={`pf-inline${className ? ` ${className}` : ""}`} role="status" data-paid-feature-locked="plan_indexer">
      <span>{text}</span> <AddFeatureAction feature="plan_indexer" className="ot-btn ot-btn-sm" label={tx("Add Plan Indexer")} />
    </p>
  );
}

// A toast that says an action needed the Plan Indexer, with the way to add it. notePlanIndexer: every time (a button the
// person pressed); notePlanIndexerOnce: once per kind per page load (a manual aid such as snapping, which then stays
// quiet while measuring carries on without it).
export function notePlanIndexer(text, kind = "action") {
  if (!marketplaceOpenNow()) {   // hidden Indexer: say the hand path, no add button
    toast(tx("That isn't available yet. Measuring and counting by hand keep working."), { tone: "info", key: `plan-indexer-${kind}` });
    return;
  }
  const settings = () => { window.location.assign(marketplacePath("plan_indexer")); };
  toast(text || tx("That needs the Plan Indexer. Measuring and counting by hand keep working."), { tone: "info", key: `plan-indexer-${kind}`,
    action: { label: tx("Add Plan Indexer"), onClick: settings } });
}
const noted = new Set();
export function notePlanIndexerOnce(kind, text) {
  if (noted.has(kind)) return;
  noted.add(kind);
  notePlanIndexer(text, kind);
}

export default function PaidFeatureLocked({ feature, detail = null, compact = false, onClose, className = "" }) {
  const ka = usePaidFeatures();
  const market = useMarketplaceOpen();
  const [checking, setChecking] = useState(false);
  const key = detail?.feature || feature || "plan_indexer";
  usePaywallShown(key, market);
  if (!market) {
    // Marketplace closed until it opens: the Indexer leaves no trace; anything else says one plain line, no upsell
    if (key === "plan_indexer") return null;
    return <p className={`pf-inline${className ? ` ${className}` : ""}`} role="status" data-paid-feature-locked={key}>
      <span>{key === "hosted_models" ? tx("Kentucky AI models aren't available yet. Connect your own AI agent under Settings › Account & AI.") : tx("This isn't available yet.")}</span>
      {onClose && <button type="button" className="pf-locked-x" aria-label={tx("Close")} onClick={onClose}>×</button>}</p>;
  }
  // added, but no card on file (backend plan_index._card_detail): this set's price and "Add a card", never an error
  if (detail?.code === "card_required") return <AddCardCard kind="indexer" quote={detail.quote} compact={compact} className={className} />;
  const info = PAID_FEATURE_INFO[key] || { name: key, title: tx("Add {{key}}", { key }), unlocks: "" };
  const signedIn = typeof detail?.signed_in === "boolean" && !ka.loaded ? detail.signed_in : ka.signed_in;
  // AI signed out says one thing everywhere: sign in to Kentucky AI (there is no key to add)
  const aiOut = key === "hosted_models" && !signedIn;
  const title = aiOut ? tx("Sign in to Kentucky AI") : detail?.title ? tx(detail.title) : tx(info.title);
  const message = aiOut ? tx(SIGNED_OUT_AI) : detail?.message ? tx(detail.message) : tx(info.unlocks);
  const check = async () => {
    setChecking(true);
    try { await refreshNow(); } finally { setChecking(false); }
  };
  return (
    <section className={`pf-locked${compact ? " is-compact" : ""}${className ? ` ${className}` : ""}`} role="region"
      aria-labelledby={`pf-locked-${key}`} data-paid-feature-locked={key}>
      <div className="pf-locked-head">
        <Icon name="sparkle" size={16} />
        <h2 id={`pf-locked-${key}`}>{title}</h2>
        {onClose && <button type="button" className="pf-locked-x" aria-label={tx("Close")} onClick={onClose}>×</button>}
      </div>
      {message && <p>{message}</p>}
      {ka.error === "unreachable" && <p className="pf-locked-note" role="status">{tx("Kentucky AI can't be reached right now. Check again in a moment.")}</p>}
      <div className="pf-locked-actions">
        <AddFeatureAction feature={key} signedIn={signedIn} />
        <button type="button" className="ot-btn" onClick={check} disabled={checking}>{checking ? tx("Checking…") : tx("Check again")}</button>
      </div>
    </section>
  );
}
