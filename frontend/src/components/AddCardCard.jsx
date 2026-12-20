// The calm "add a card" card (launch fixes 2026-12-02). Shown where a paid feature the company has ADDED cannot run yet because
// no card is on file, in place of an input that would fail or a refusal worded as an error:
//   kind "indexer"    Documents / the project page: what the Plan Indexer adds to THIS set and its price ("Index these 17 pages: $2")
//   kind "assistant"  the Assistant: it needs a language model and the Plan Indexer, about what a bid package costs, the monthly limit
//   kind "models"     the Assistant with no language model added: the same words, with "Add Kentucky AI models"
// "Add a card" opens the platform's Billing page in the Marketplace pane (lib/billing.js openAddCard), which watches for the card.
// The starter allowance (owner 2026-12-10; billing.starter): free Plan Indexer pages, AI takeoff runs and Assistant questions
// (the counts the platform sends) with no card, in the starter countries. This card shows when the one a feature needs has run out: it says so first.
// A teammate who may not add a card (billing.can_add false: only the owner, or someone they let) gets "Ask <owner>" instead, which
// emails the owner what this is, its pages and its price, with a link to Billing (POST /api/marketplace/ask-owner).
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { Icon } from "../brand/icons.jsx";
import { openAddCard, refreshBilling, useBilling } from "../lib/billing.js";
import { refreshNow } from "../lib/account.js";
import { usePaywallShown } from "../lib/paywallEvent.js";
import { freePagesLeft, freePagesWords, money, quoteWords, usdToCents } from "../lib/stacks.js";
import { useAddedModels } from "../hooks/useKentuckyExtensions.js";
import { modelPriceWords } from "../lib/takeoffPrice.js";
import { SupportLink } from "./SupportPanel.jsx";
import { AddFeatureAction } from "./PaidFeatureLocked.jsx";
import "./paidFeatureLocked.css";
import { tx } from "../i18n/index.js";

/** "Add a card": the card form at once (lib/billing.js openAddCard). `resume` ({label, event, detail} or {label, run}): what the person was blocked on, offered
 *  again once the card is saved (a paid action is never re-run on its own). */
export function AddCardButton({ className = "ot-btn ot-btn-primary", label, from = "add_card_card", resume = null }) {
  return <button type="button" className={className} onClick={() => openAddCard(from, { resume })} data-testid="add-card">{label || tx("Add a card")}</button>;
}

/** "Ask Dana to add a card": one email to the owner with what this is and its price; once an hour per person. */
export function AskOwnerButton({ kind = "indexer", quote = null, ownerName = "", className = "ot-btn ot-btn-primary" }) {
  const [state, setState] = useState({ busy: false, sent: false, error: "" });
  const who = ownerName || tx("your company owner");
  const ask = async () => {
    setState({ busy: true, sent: false, error: "" });
    const q = quoteWords(quote);
    try {
      await api.askOwnerForCard({ kind, what: quote?.name || quote?.file || "", pages: q ? q.pages : 0, cost: q ? q.price : "" });
      setState({ busy: false, sent: true, error: "" });
    } catch (e) {
      if (e?.status === 429) setState({ busy: false, sent: true, error: "" });   // already asked this hour: it is on its way
      else setState({ busy: false, sent: false, error: e?.message || tx("The request could not be sent.") });
    }
  };
  if (state.sent) {
    return <p className="pf-locked-note" role="status" data-testid="ask-owner-sent">
      {tx("Sent. {{who}} gets an email with the price and a link to add the card. This starts by itself once they do.", { who })}</p>;
  }
  return (
    <>
      <button type="button" className={className} onClick={ask} disabled={state.busy} data-testid="ask-owner">
        {state.busy ? tx("Sending…") : tx("Ask {{who}} to add a card", { who })}</button>
      {state.error && <><p className="pf-locked-note" role="alert">{state.error}</p><SupportLink lead={tx("Problem with billing or the app itself?")} className="pf-locked-note" /></>}
    </>
  );
}

// The free Plan Indexer pages left, as the platform says them (lib/stacks.js freePagesLeft: billing.starter.pages, else an older
// platform's first_set_free.pages); nothing when it sent no count, never a built-in number. With a set bigger than the free
// pages left (`quote.pages`) the set needs a card even on the starter allowance (TTV walk 2026-12-10).
const firstSetWords = (billing, quote = null) => freePagesWords(billing, quote);

// "Your 20 free Assistant questions are used." when that part of the starter allowance ran out (billing.starter), else "".
function usedUp(billing, kind) {
  const part = billing?.starter?.[kind];
  if (!part || !(part.granted > 0) || part.left > 0) return "";
  const n = part.granted.toLocaleString();
  return kind === "questions" ? tx("Your {{n}} free Assistant questions are used.", { n })
    : kind === "model_sheets" ? tx("Your {{n}} free AI takeoff runs are used.", { n })
    : tx("Your {{n}} free Plan Indexer pages are used.", { n });
}

/** "First 2 drawing-model sheets free · 1 left" (billing.first_model_sheets); "" when the platform does not send it. */
export function modelSheetsWords(billing) {
  const m = billing?.first_model_sheets;
  if (!m || !Number.isFinite(m.granted) || !Number.isFinite(m.left)) return "";
  return tx("First {{granted}} drawing-model sheets free · {{left}} left", { granted: m.granted, left: m.left });
}

/** The free-use lines for a billing answer, each only when present. */
export function FreeUseNotes({ billing, pages = true, quote = null, className = "pf-locked-note" }) {
  const p = pages ? firstSetWords(billing, quote) : "";
  const m = modelSheetsWords(billing);
  if (!p && !m) return null;
  return <>
    {p && <p className={`${className} pf-first-free`} data-testid="first-set-free">{p}</p>}
    {m && <p className={`${className} pf-first-free`} data-testid="first-model-sheets">{m}</p>}
  </>;
}

function assistantWords(billing) {
  const job = money(usdToCents(billing?.job_usd));
  return job
    ? tx("The Assistant answers from your plans with a language model and the Plan Indexer, which reads the set. About {{job}} for a typical bid package, pay as you go, with a monthly spending limit you set on Billing.", { job })
    : tx("The Assistant answers from your plans with a language model and the Plan Indexer, which reads the set. Pay as you go, with a monthly spending limit you set on Billing.");
}

export default function AddCardCard({ kind = "indexer", quote = null, compact = false, className = "", refresh = false, from = "add_card_card", resume = null, title: customTitle = "", message: customMessage = "", buttonLabel = "", model = "" }) {
  const billing = useBilling();
  const added = useAddedModels();   // the drawing models' listed prices (GET ka/added-models): the run's price, said
  // a refusal just said "no card": the shared answer is asked again, so every surface shows the card state
  useEffect(() => { if (refresh) refreshBilling(true); }, [refresh]);
  const [checking, setChecking] = useState(false);
  usePaywallShown(kind);
  const q = quoteWords(quote);
  let title, message;
  const free = firstSetWords(billing);
  const freePages = freePagesLeft(billing) || 0;
  const onUs = !!(free && q && quote && Number(quote.pages) > 0 && Number(quote.pages) <= freePages);
  const mayAdd = billing?.can_add !== false;   // unknown (an older platform): offer Add a card, the platform answers
  if (kind === "indexer") {
    title = onUs ? tx("Index these {{pages}} pages free: they are within your free pages", q)
      : q ? (q.minimum ? tx("Index these {{pages}} pages: {{price}} (the minimum)", q) : tx("Index these {{pages}} pages: {{price}}", q))
      : tx("Index this set with the Plan Indexer");
    message = tx("The Plan Indexer reads sheet titles, every schedule, legends and specs, so the set is searchable and the Assistant can answer from it. It starts once a card is on file; nothing is charged until it runs. Sheet numbers, printed scales and page text are read free on this computer meanwhile.");
    const used = usedUp(billing, "pages");
    if (used) message = `${used} ${message}`;
  } else if (kind === "model_run") {
    // a model run refused for the card (the platform's payment_required / card_required): the run, not the add-on
    const used = usedUp(billing, "model_sheets");
    title = used || tx("Add a card to use Kentucky AI models");
    const price = modelPriceWords(added.prices, model);
    message = used && price ? tx("Add a card to keep running AI takeoff: each sheet is billed at {{price}} to your company's account, with a monthly limit you set on Billing.", { price })
      : used ? tx("Add a card to keep running AI takeoff: each sheet is billed at the model's price to your company's account, with a monthly limit you set on Billing.")
      : tx("Kentucky AI models are billed per use to your company's account. Add a card, then try again; nothing is charged until it runs.");
  } else if (kind === "models") {
    title = tx("Add Kentucky AI models");
    message = assistantWords(billing);
  } else {
    const used = usedUp(billing, "questions");
    title = used || tx("The Assistant runs once a card is on file");
    message = used ? tx("Add a card to keep asking. Questions are billed by the model's tokens, usually a cent or two each, with a monthly limit you set on Billing.")
      : assistantWords(billing);
  }
  if (customTitle) title = customTitle;
  if (customMessage) message = customMessage;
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
      <FreeUseNotes billing={billing} quote={kind === "indexer" ? quote : null} pages={kind !== "models" && kind !== "model_run"} />
      {!mayAdd && <p className="pf-locked-note">{tx("Only {{who}} can add the company's card, or someone they let add paid features.", { who: billing?.owner_name || tx("your company owner") })}</p>}
      {kind !== "indexer" && <p className="pf-locked-note">{tx("Measuring on the canvas, conditions, estimates and exports work without it.")}</p>}
      {/* said before the card form, not after: the bank's $1 check shows on the statement (billing.ledger.check_card) */}
      {mayAdd && <p className="pf-locked-note" data-testid="card-hold-note">{tx("Your bank may show a $1 hold when the card is added. It is released right away; nothing is charged until something runs.")}</p>}
      <div className="pf-locked-actions">
        {kind === "models" ? <AddFeatureAction feature="hosted_models" />
          : mayAdd ? <AddCardButton from={from} resume={resume} label={buttonLabel || (free && kind !== "model_run" ? tx("Add a card, {{pages}} pages free", { pages: freePages.toLocaleString() }) : undefined)} />
          : <AskOwnerButton kind={kind === "model_run" ? "models" : kind} quote={quote} ownerName={billing?.owner_name} />}
        <button type="button" className="ot-btn" onClick={check} disabled={checking}>{checking ? tx("Checking…") : tx("Check again")}</button>
      </div>
    </section>
  );
}
