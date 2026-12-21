// What an AI takeoff costs, said before it runs (the canvas's Run models / AI takeoff menu). Pure: no React, no API.
import { appLocale, tx } from "../i18n/index.js";
import { formatMoney } from "./displayFormat.js";

// What one sheet costs, said before the click ("1 sheet · $1.00"), from the model's listed price; "" when the platform lists none.
// A company with free model sheets left (billing.first_model_sheets, a newer platform) sees "1 sheet · free" and what is left.
export function sheetPrice(usd, free) {
  const n = Number(usd);
  if (usd === undefined || usd === null || usd === "" || !Number.isFinite(n) || n < 0) return "";
  return free || n === 0 ? tx("1 sheet · free") : tx("1 sheet · {{price}}", { price: formatMoney(n) });
}

/** A drawing model's listed price per sheet in words ("$1.00 per sheet"), from GET ka/added-models ``prices`` (what the
 *  platform lists; never a price written here). `model` names the model refused (floors, hvac…); with none, the one price
 *  every listed model shares, else "from" the lowest. "" when no price is listed. Retest 2026-12-16: the add-a-card card
 *  said "billed at the model's price" without the price. */
export function modelPriceWords(prices, model = "") {
  const ok = (v) => v !== undefined && v !== null && v !== "" && Number.isFinite(Number(v)) && Number(v) > 0;
  const p = prices && typeof prices === "object" ? prices : {};
  if (model && ok(p[model])) return tx("{{price}} per sheet", { price: formatMoney(Number(p[model])) });
  const listed = [...new Set(Object.values(p).filter(ok).map((v) => Number(v)))].sort((a, b) => a - b);
  if (!listed.length) return "";
  return listed.length === 1 ? tx("{{price}} per sheet", { price: formatMoney(listed[0]) })
    : tx("from {{price}} per sheet", { price: formatMoney(listed[0]) });
}

// The free sheets left: billing.first_model_sheets, or the starter allowance's model_sheets (billing.starter, what the platform
// now sends; live e2e: the menu said nothing was free while the starter runs were left)
export function freeModelSheets(billing) {
  const fm = billing?.first_model_sheets;
  if (fm && fm.left > 0) return { granted: fm.granted, left: fm.left };
  // billing.js freeLeft(billing, "model_sheets"): only without a card on file
  const n = billing?.card_on_file === false ? billing?.starter?.model_sheets?.left : 0;
  const left = Number.isInteger(n) && n > 0 ? n : 0;
  return left > 0 ? { granted: billing?.starter?.model_sheets?.granted || left, left } : null;
}

/** What an AI page read costs, said before it runs, from GET parse-estimate's ``price`` (the reading model's own listed
 *  per-1M-token prices: backend pipeline.read_price). {known, text, button}: "about 2¢ for 1 page" and "Read 1 page · about
 *  2¢"; with no listed price it says so ("price not listed") and never $0.00 (live test 2026-12-14: "est. $0.00"). */
export function readPriceWords(estimate, pages = null) {
  const n = Number.isFinite(Number(pages)) && pages != null ? Number(pages) : Number(estimate?.pages) || 0;
  const pl = n === 1 ? tx("1 page") : tx("{{n}} pages", { n });
  const p = estimate?.price;
  const usd = p?.known ? Number(p.usd) : NaN;
  if (p?.known && Number.isFinite(usd) && usd >= 0) {
    const price = usd > 0 && usd < 0.01 ? tx("under 1¢") : tx("about {{price}}", { price: usdWords(usd) });
    return { known: true, text: tx("{{price}} for {{pages}}", { price, pages: pl }), button: tx("Read {{pages}} · {{price}}", { pages: pl, price }) };
  }
  return { known: false, text: tx("price per page not listed for this model; each read shows on Billing"), button: tx("Read {{pages}}", { pages: pl }) };
}

/** Dollars as words for small prices: 0.004 -> "under 1¢", 0.023 -> "2¢", 0.4 -> "40¢", 3.1 -> "$3.10". */
export function usdWords(usd) {
  const n = Number(usd);
  if (!Number.isFinite(n) || n < 0) return "";
  if (n >= 1) return formatMoney(n);
  if (n > 0 && n < 0.01) return tx("under 1¢");
  return `${Math.round(n * 100)}¢`;
}

/** What one run of a drawing model costs, for its own panel (Floors & Rooms, HVAC): the same words as the AI takeoff menu,
 *  else that no price is listed (never just "billed per use"). */
export function modelRunWords(usd, fm) {
  const line = freeLeftLine(fm);
  return sheetPrice(usd, !!line) || line || tx("No price is listed for this model yet; each run shows on Billing.");
}

/** The AI takeoff menu's line for a model already run on this sheet (its own status answer: Floors & Rooms, HVAC), in
 *  place of the price: opening it shows the finished run again and charges nothing (retest 2026-12-16: "1 sheet · $1.00"
 *  on a sheet whose Floors run was done). "" when the sheet has no run of it. */
export function sheetRunWords(status) {
  const st = status?.state;
  if (st === "done") return tx("Already run on this sheet · free to open");
  if (st === "running" || st === "queued" || st === "submitting") return tx("Running on this sheet · free to open");
  return "";
}

export function freeLeftLine(fm) {
  return fm && fm.left > 0 ? tx("First {{granted}} sheets free: {{left}} left.", { granted: fm.granted, left: fm.left }) : "";
}

// The drawing models a company can add (GET ka/added-models: hooks/useKentuckyExtensions.js reads them by these ids). The
// free AI takeoff runs work on any of them (billing.starter.model_sheets is one allowance for every model).
export const DRAWING_MODELS = ["doors", "windows", "walls", "floors", "hvac", "sprinklers"];
const MODEL_WORDS = () => ({ doors: tx("doors"), windows: tx("windows"), walls: tx("walls"), floors: tx("floors"), hvac: tx("HVAC ductwork"), sprinklers: tx("fire sprinklers") });

/** What a free AI takeoff run finds, named from the added-models data: the models the company added, else every drawing
 *  model (live test 2026-12-15: the "Free to start" popover listed doors, windows, walls or floors and left HVAC out). */
export function freeRunModelsLine(added) {
  const have = added?.loaded ? DRAWING_MODELS.filter((id) => added[id]) : [];
  const ids = have.length ? have : DRAWING_MODELS;
  const words = MODEL_WORDS();
  const list = ids.map((id) => words[id]);
  let models;
  try { models = new Intl.ListFormat(appLocale(), { type: "disjunction" }).format(list); } catch { models = list.join(", "); }
  return tx("One sheet each: {{models}} found for you.", { models });
}

/** The "Free to start" rows ([count, name, what it does, short word]) for what is left of the starter allowance, each
 *  only while some is left. The short word is the chip's ("Free · 1 AI takeoff · 20 pages"), singular for one (retest
 *  2026-12-16: "1 AI takeoffs"). */
export function freebiesRows({ pages = 0, runs = 0, questions = 0 } = {}, added = null) {
  return [
    pages > 0 && [pages.toLocaleString(), pages === 1 ? tx("Plan Indexer page") : tx("Plan Indexer pages", { count: pages }), tx("Sheet titles, scales and schedules read for you."), pages === 1 ? tx("page") : tx("pages", { count: pages })],
    runs > 0 && [runs, runs === 1 ? tx("AI takeoff run") : tx("AI takeoff runs", { count: runs }), freeRunModelsLine(added), runs === 1 ? tx("AI takeoff") : tx("AI takeoffs", { count: runs })],
    questions > 0 && [questions, questions === 1 ? tx("Assistant question") : tx("Assistant questions", { count: questions }), tx("Ask about the drawings; answers cite the sheet."), questions === 1 ? tx("question") : tx("questions", { count: questions })],
  ].filter(Boolean);
}
