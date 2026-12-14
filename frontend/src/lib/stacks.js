// The Stack Shelf's decisions, pure (no React, no fetch) so scripts/test_stack_shelf.mjs runs them under Node.
// A stack is a bundle of Marketplace items the platform curates (GET /api/marketplace/stacks, backend/ka_stacks.py); the
// shelf only decides what to show for the account's state and how a price reads.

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
  return `$${Number.isInteger(d) ? d : d.toFixed(2)}`;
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
export function addStep({ stack, billing, canAdd }) {
  if (!stack || stack.active) return "none";
  if (canAdd === false) return "none";
  return billing && billing.card_on_file === false ? "card" : "add";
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
  return billing && billing.card_on_file === false ? "needs_card" : "on";
}

/** The Plan Indexer's quote for a set (backend ka_stacks.indexer_quote) in short strings: {pages, price, drawing, min, minimum}. */
export function quoteWords(quote) {
  if (!quote || !Number.isFinite(Number(quote.pages))) return null;
  return { pages: Number(quote.pages), price: money(usdToCents(quote.usd)), drawing: money(usdToCents(quote.drawing_page_usd)),
    min: money(usdToCents(quote.min_job_usd)), minimum: !!quote.minimum };
}
