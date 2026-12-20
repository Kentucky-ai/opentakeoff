// The Stack Shelf's decisions, pure (no React, no fetch) so scripts/test_stack_shelf.mjs runs them under Node.
// A stack is a bundle of Marketplace items the platform curates (GET /api/marketplace/stacks, backend/ka_stacks.py); the
// shelf only decides what to show for the account's state and how a price reads.
import { appLocale, formatCurrency, tx } from "../i18n/index.js";
import { formatMoney } from "./displayFormat.js";

/** "0.05" -> 5 (cents); null when it is not an amount. */
export function usdToCents(usd) {
  const n = Number(usd);
  return usd !== "" && usd != null && Number.isFinite(n) && n >= 0 ? Math.round(n * 100) : null;
}

/** Cents as the app writes small prices: 5 -> "5¢", 200 -> "$2", 436 -> "$4.36". */
export function money(cents) {
  if (cents == null) return "";
  if (cents < 100) return `${cents}¢`;
  const d = cents / 100;
  return Number.isInteger(d) ? formatCurrency(d, "USD", { maximumFractionDigits: 0 }) : formatMoney(d);
}

/** A small dollar amount as words: 0.0062 -> "0.6¢", 0.055 -> "5.5¢", 0.4 -> "40¢", 1.2 -> "$1.20"; "" when not an amount. */
export function smallMoney(usd) {
  const n = Number(usd);
  if (usd === "" || usd == null || !Number.isFinite(n) || n < 0) return "";
  if (n >= 1) return formatMoney(n);
  const c = n * 100;
  return c >= 10 ? `${Math.round(c)}¢` : `${(Math.round(c * 10) / 10).toLocaleString(appLocale())}¢`;
}

/** What one question on a stack's model costs, from its item's own rates (backend ka_stacks question_usd):
 *  "about 0.6¢ a question"; "" when the platform listed no rates for it. */
export function questionWords(stack) {
  const m = (stack?.items || []).find((i) => i.kind === "model");
  const q = smallMoney(m?.question_usd);
  return q ? tx("about {{price}} a question", { price: q }) : "";
}

/** The ask before a stack is added (live test 2026-12-14: Add was one click, with no price and no confirm). It names what is
 *  added and what it costs; switching from the stack in use to a pricier one says how much more a bid package costs.
 *  `current`: the stack in use, if any. {title, message, more, button}. */
export function addConfirm(stack, current = null) {
  const switching = !!(current && current.key !== stack?.key);
  const job = usdToCents(stack?.job_usd), was = switching ? usdToCents(current.job_usd) : null;
  const more = job != null && was != null && job > was ? money(job - was) : "";
  const items = (stack?.items || []).map((i) => i.name).join(" + ");
  const parts = [];
  const model = (stack?.items || []).find((i) => i.kind === "model");
  const q = questionWords(stack);
  if (q && model) parts.push(tx("{{model}}: {{price}}", { model: model.name, price: q }));
  const ix = indexerPrices([stack]);
  if (ix) parts.push(tx("Plan Indexer: {{drawing}} a drawing page, {{spec}} a spec page, {{min}} minimum per upload", ix));
  const lead = job != null ? tx("About {{price}} for a typical bid package.", { price: money(job) }) : tx("Pay as you go.");
  const diff = more ? " " + tx("That is about {{more}} more per bid package than {{current}}.", { more, current: current.name }) : "";
  return {
    title: switching ? tx("Switch to {{name}}?", { name: stack?.name }) : tx("Add {{name}}?", { name: stack?.name }),
    message: `${tx("Adds {{items}} to your company's Kentucky AI account, billed per use.", { items })} ${lead}${diff}${parts.length ? ` ${parts.join(". ")}.` : ""} ${tx("Nothing is charged until you use it.")}`,
    more,
    button: tx("Add {{name}}", { name: stack?.name }),
  };
}

/** The Plan Indexer's prices out of a shelf (its item, in any stack), as short strings; null when no stack carries it. */
export function indexerPrices(stacks) {
  for (const s of stacks || []) {
    for (const i of s.items || []) {
      if (i.id === "plan-indexer" && i.drawing_page_usd) {
        return { drawing: money(usdToCents(i.drawing_page_usd)), spec: money(usdToCents(i.spec_page_usd)), min: money(usdToCents(i.min_job_usd)) };
      }
    }
  }
  return null;
}

/** The stack the "Using" band names: the first active one, the recommended one preferred. */
export function activeStack(stacks) {
  const on = (stacks || []).filter((s) => s.active);
  return on.find((s) => s.featured) || on[0] || null;
}

/** Something of a stack is on the company's account already (a stack, or one of its items: the Plan Indexer added from a
 *  project, a model from Account & AI; backend ka_stacks.mark_active). The shelf says "Start here" only before that. */
export function anyAdded(stacks) {
  return (stacks || []).some((s) => s?.active || (s?.items || []).some((i) => i?.added));
}

/**
 * What the shelf shows:
 *   hidden  signed out, no stacks, or the answer has not come yet
 *   offer   no stack is on yet: the stacks, side by side, each with one Add
 *   using   a stack is on: one slim line saying what is on and what it unlocked (dismissible)
 *   both    "using" with the other stacks opened underneath (the person asked to switch)
 */
export function shelfMode({ signedIn, stacks, dismissedKey, expanded }) {
  if (!signedIn || !stacks || !stacks.length) return "hidden";
  const on = activeStack(stacks);
  if (!on) return "offer";
  if (expanded) return "both";
  return dismissedKey === on.key ? "hidden" : "using";
}

/**
 * What Add does for a stack: "none" (it is on, or nobody here may add), "card" (the platform says there is no card: take it
 * first, then add), or "add" (add now; a 402 from the platform still sends the person to the card step).
 */
/** The free Plan Indexer pages the platform says are left, or null when it said nothing. The platform sends the starter
 *  allowance (billing.starter.pages {granted, left}); an older platform sent billing.first_set_free.pages. Never a built-in
 *  number: a count nobody sent is not shown (the guide said 500 from the data while this card said a hard-coded 50). */
export function freePagesLeft(billing) {
  const st = billing?.starter?.pages;
  if (st && Number.isInteger(st.left) && st.left >= 0 && (st.granted > 0 || st.left > 0)) return st.left;
  const n = billing?.first_set_free?.pages;
  return Number.isInteger(n) && n > 0 ? n : null;
}

/** The free-pages line for a billing answer ("" when the platform sent no count). With a set bigger than the pages left
 *  (`quote.pages`) it says the set needs a card; with the starter allowance no card is needed; else (first_set_free) the
 *  free pages come once a card is on file. */
export function freePagesWords(billing, quote = null) {
  const n = freePagesLeft(billing);
  if (!n) return "";
  const pages = n.toLocaleString(), set = Number(quote?.pages) || 0;
  const starter = !!billing?.starter?.pages;
  if (starter && set > n) return tx("{{pages}} of these {{set}} pages are free. The set is bigger than your free pages left, so it needs a card on file; the free pages still come off first.", { pages, set: set.toLocaleString() });
  return starter ? tx("{{pages}} free Plan Indexer pages left, no card needed.", { pages })
    : tx("Your first {{pages}} Plan Indexer pages are free once a card is on file. One time per company.", { pages });
}

/** Anything of the starter allowance left (billing.starter; lib/billing.js freeLeft, kept here pure for the Node tests). */
const anyFree = (billing) => ["pages", "model_sheets", "questions"].some((k) => (billing?.starter?.[k]?.left || 0) > 0);

// The kinds of the starter allowance, in the order every surface names them, and the parts of the app each one runs.
export const FREE_KINDS = ["pages", "model_sheets", "questions"];
export const AI_KINDS = ["model_sheets", "questions"];

/** The rule for a company with no card (the platform's billing.starter, owner 2026-12-10; backend ka_account.free_left and
 *  plan_indexer_client._no_card enforce it): what is left of each kind of the starter allowance runs with no card; a kind
 *  asks for a card only once its own part is used up, and the rest keep working. [{kind, left}] for the `kinds` with
 *  something left; [] with a card on file, while not known, or on a platform that sends no starter allowance (then a card
 *  comes first, as before). */
export function freeParts(billing, kinds = FREE_KINDS) {
  if (billing?.card_on_file !== false) return [];
  return kinds.map((kind) => ({ kind, left: billing?.starter?.[kind]?.left })).filter((p) => Number.isInteger(p.left) && p.left > 0);
}

/** One part as words: "500 Plan Indexer pages", "1 AI takeoff run", "20 Assistant questions" (the canvas's free pill's words). */
function freePartWords({ kind, left }) {
  const one = left === 1;
  const count = { count: left };   // Polish and Russian pick their form ("20 pytań do asystenta"), as lib/vocabulary.js plural
  const noun = kind === "pages" ? (one ? tx("Plan Indexer page") : tx("Plan Indexer pages", count))
    : kind === "model_sheets" ? (one ? tx("AI takeoff run") : tx("AI takeoff runs", count))
    : (one ? tx("Assistant question") : tx("Assistant questions", count));
  return `${left.toLocaleString(appLocale())} ${noun}`;
}

function listWords(items) {
  try { return new Intl.ListFormat(appLocale(), { style: "long", type: "conjunction" }).format(items); }
  catch { return items.join(", "); }
}

/** The free allowance and the card rule in one line, the same on every surface (tester 2026-12-15: the canvas said 500 pages,
 *  2 AI takeoff runs and 20 questions were free with no card while the Marketplace, Account & AI and Company setup said a card
 *  was needed first): "Free to start, no card needed: 500 Plan Indexer pages, 2 AI takeoff runs and 20 Assistant questions.
 *  When one runs out, that one asks for a card. The rest keep working." "" when nothing of `kinds` is free (see freeParts). */
export function freeRuleWords(billing, kinds = FREE_KINDS) {
  const parts = freeParts(billing, kinds);
  if (!parts.length) return "";
  const then = kinds.length > 1 ? tx("When one runs out, that one asks for a card. The rest keep working.") : tx("Once they are used, it asks for a card.");
  return `${tx("Free to start, no card needed: {{list}}.", { list: listWords(parts.map(freePartWords)) })} ${then}`;
}

/** What a surface says about something the company added that runs on `kinds` of the starter allowance: "on" (a card is on
 *  file, or the platform did not say), "free" (no card, but its free part is left: it runs), "needs_card" (no card and nothing
 *  of its free part left, or no starter allowance: nothing runs until a card is on file). */
export function cardState(billing, kinds = FREE_KINDS) {
  if (billing?.card_on_file !== false) return "on";
  return freeParts(billing, kinds).length ? "free" : "needs_card";
}

export function addStep({ stack, billing, canAdd }) {
  if (!stack || stack.active) return "none";
  if (canAdd === false) return "none";
  // no card but the starter allowance has something left: add now, it runs free until that runs out
  return billing && billing.card_on_file === false && !anyFree(billing) ? "card" : "add";
}

/** The ids a stack unlocks (backend ka_stacks.unlocks_of), only those the app knows how to word. */
export const KNOWN_UNLOCKS = ["assistant", "schedules", "find_doors", "search", "shared_projects"];
export const unlocksOf = (stack) => (stack?.unlocks || []).filter((u) => KNOWN_UNLOCKS.includes(u));

/**
 * What a surface says about something in My models (item 5 of the launch fixes): "on" (added and a card is on file, or the
 * platform did not say), "needs_card" (added, but the platform says no card is on file: nothing will run yet), "off".
 */
export function addedState(added, billing) {
  if (!added) return "off";
  return billing && billing.card_on_file === false && !anyFree(billing) ? "needs_card" : "on";
}

/** The Plan Indexer's quote for a set (backend ka_stacks.indexer_quote) in short strings: {pages, price, drawing, min, minimum}. */
export function quoteWords(quote) {
  if (!quote || !Number.isFinite(Number(quote.pages))) return null;
  return { pages: Number(quote.pages), price: money(usdToCents(quote.usd)), drawing: money(usdToCents(quote.drawing_page_usd)),
    min: money(usdToCents(quote.min_job_usd)), minimum: !!quote.minimum };
}

/** What the Plan Indexer's read of an upload costs, said as it starts (backend plan_index summary ``read_quote``; QA 2026-12-15:
 *  a 1-page upload was read at once and billed the $2.00 minimum with no price on screen): "uses 1 free page" when the free
 *  pages the platform says are left cover it, "uses your 3 free pages, then 5¢ a drawing page" when they cover part, else
 *  "$2.00, the minimum per upload" or "$3.20 for 64 pages". "" when there is no quote or no page to bill. */
export function readPriceWords(quote) {
  const q = quoteWords(quote);
  if (!q || q.pages <= 0) return "";
  const free = Number.isInteger(quote.free_pages_left) && quote.free_pages_left > 0 ? quote.free_pages_left : 0;
  if (free >= q.pages) return q.pages === 1 ? tx("uses 1 free page") : tx("uses {{n}} free pages", { n: q.pages });
  if (free > 0) return free === 1 ? tx("uses your last free page, then {{drawing}} a drawing page", q) : tx("uses your {{n}} free pages, then {{drawing}} a drawing page", { ...q, n: free });
  if (!q.price) return "";
  return q.minimum ? tx("{{price}}, the minimum per upload", q) : tx("{{price}} for {{pages}} pages", q);
}

/** The Plan Indexer's rates in one sentence from the billing answer's prices (backend ka_account.billing ``indexer``), for the
 *  drop screen before anything is uploaded; "" when no prices are known. */
export function indexerRateWords(indexer) {
  const drawing = money(usdToCents(indexer?.drawing_page_usd)), spec = money(usdToCents(indexer?.spec_page_usd)), min = money(usdToCents(indexer?.min_job_usd));
  return drawing && spec && min ? tx("{{drawing}} a drawing page, {{spec}} a spec page, {{min}} minimum per upload", { drawing, spec, min }) : "";
}

/** What "Read this set" offers on a project's Documents when the Plan Indexer did not run for it (live test 2026-12-14: nothing
 *  offered to run it once it was stopped, refused, or waiting on the price or a card). From the plan-index summary:
 *    {kind: "cost_ok", detail}  it waits for the person's OK to its price (POST .../plan-index/cost-ok)
 *    {kind: "card", quote}      it waits for a card (the add-a-card card, with this set's price)
 *    {kind: "rebuild", quote, label, note}  it was stopped or failed: read it again (POST .../plan-index/rebuild)
 *  null when it is reading, read, or not on the account (the Add Plan Indexer line covers that). */
export function readSetStep(index) {
  if (!index || !index.files?.length) return null;
  const d = index.locked && typeof index.locked === "object" ? index.locked : null;
  if (index.state === "locked" && d?.code === "cost_ok_required") return { kind: "cost_ok", detail: d };
  if (index.state === "locked" && d?.code === "card_required") return { kind: "card", quote: d.quote || null };
  if (index.state !== "stopped" && index.state !== "error") return null;
  const q = quoteWords(index.quote);
  const label = q && q.price ? tx("Read this set: {{price}}", q) : tx("Read this set");
  const note = index.state === "stopped"
    ? tx("The Plan Indexer was stopped before it read this set; nothing was charged.")
    : tx("The Plan Indexer did not finish reading this set.");
  const rate = q && q.price ? ` ${q.minimum ? tx("{{pages}} pages, the {{min}} minimum per upload.", q) : tx("{{pages}} pages at {{drawing}} a drawing page.", q)}` : "";
  return { kind: "rebuild", quote: index.quote || null, label, note: `${note}${rate}` };
}

/** The ask before the first paid Plan Indexer read (backend plan_index._cost_ok_detail, code cost_ok_required): what THIS
 *  set costs, in words, before anything is sent. {title, message, button}; asked only for a read over $10 with a card on
 *  file (backend plan_indexer_client.WARN_USD), per set (POST .../plan-index/cost-ok). */
export function costOkWords(quote) {
  const q = quoteWords(quote);
  const title = q && q.price
    ? (q.minimum ? tx("Index these {{pages}} pages: {{price}} (the minimum)", q) : tx("Index these {{pages}} pages: {{price}}", q))
    : tx("Read this set with the Plan Indexer?");
  const rate = q && q.drawing ? tx("{{drawing}} a drawing page, {{min}} minimum per upload", q) : "";
  const message = `${tx("The Plan Indexer is billed per page to your company's Kentucky AI account.")}${rate ? ` (${rate})` : ""} ${tx("Reads over $10 wait for your OK; nothing is read or charged until you click.")}`;
  return { title, message, button: q && q.price ? tx("Read it: {{price}}", q) : tx("Read it") };
}
