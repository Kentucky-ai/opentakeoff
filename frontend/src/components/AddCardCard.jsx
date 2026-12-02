// The calm "add a card" card (launch fixes 2026-12-02). Shown where a paid feature the company has ADDED cannot run yet because
// no card is on file, in place of an input that would fail or a refusal worded as an error:
//   kind "indexer"    Documents / the project page: what the Plan Indexer adds to THIS set and its price ("Index these 17 pages: $2")
//   kind "assistant"  the Assistant: it needs a language model and the Plan Indexer, about what a bid package costs, the monthly limit
//   kind "models"     the Assistant with no language model added: the same words, with "Add Kentucky AI models"
// "Add a card" opens the platform's Billing page in the Marketplace pane (lib/billing.js openAddCard), which watches for the card.
import { useEffect, useState } from "react";
import { Icon } from "../brand/icons.jsx";
import { openAddCard, refreshBilling, useBilling } from "../lib/billing.js";
import { refreshNow } from "../lib/account.js";
import { money, quoteWords, usdToCents } from "../lib/stacks.js";
import { AddFeatureAction } from "./PaidFeatureLocked.jsx";
import "./paidFeatureLocked.css";
import { tx } from "../i18n/index.js";

export function AddCardButton({ className = "ot-btn ot-btn-primary", label }) {
  return <button type="button" className={className} onClick={openAddCard} data-testid="add-card">{label || tx("Add a card")}</button>;
}

function assistantWords(billing) {
  const job = money(usdToCents(billing?.job_usd));
  return job
    ? tx("The Assistant answers from your plans with a language model and the Plan Indexer, which reads the set. About {{job}} for a typical bid package, pay as you go, with a monthly spending limit you set on Billing.", { job })
    : tx("The Assistant answers from your plans with a language model and the Plan Indexer, which reads the set. Pay as you go, with a monthly spending limit you set on Billing.");
}

export default function AddCardCard({ kind = "indexer", quote = null, compact = false, className = "", refresh = false }) {
  const billing = useBilling();
  // a refusal just said "no card": the shared answer is asked again, so every surface shows the card state
  useEffect(() => { if (refresh) refreshBilling(true); }, [refresh]);
  const [checking, setChecking] = useState(false);
  const q = quoteWords(quote);
  let title, message;
  if (kind === "indexer") {
    title = q ? (q.minimum ? tx("Index these {{pages}} pages: {{price}} (the minimum)", q) : tx("Index these {{pages}} pages: {{price}}", q))
      : tx("Index this set with the Plan Indexer");
    message = tx("The Plan Indexer reads sheet titles, every schedule, legends and specs, so the set is searchable and the Assistant can answer from it. It starts once a card is on file; nothing is charged until it runs. Sheet numbers, printed scales and page text are read free on this computer meanwhile.");
  } else if (kind === "models") {
    title = tx("Add Kentucky AI models");
    message = assistantWords(billing);
  } else {
    title = tx("The Assistant runs once a card is on file");
    message = assistantWords(billing);
  }
  const check = async () => {
    setChecking(true);
    try { await Promise.all([refreshBilling(true), refreshNow()]); } finally { setChecking(false); }
  };
  return (
    <section className={`pf-locked pf-card${compact ? " is-compact" : ""}${className ? ` ${className}` : ""}`} role="region"
      aria-labelledby={`pf-card-${kind}`} data-add-card={kind}>
      <div className="pf-locked-head">
        <Icon name="sparkle" size={16} />
        <h2 id={`pf-card-${kind}`}>{title}</h2>
      </div>
      <p>{message}</p>
      {kind !== "indexer" && <p className="pf-locked-note">{tx("Measuring on the canvas, conditions, estimates and exports work without it.")}</p>}
      <div className="pf-locked-actions">
        {kind === "models" ? <AddFeatureAction feature="hosted_models" /> : <AddCardButton />}
        <button type="button" className="ot-btn" onClick={check} disabled={checking}>{checking ? tx("Checking…") : tx("Check again")}</button>
      </div>
    </section>
  );
}
