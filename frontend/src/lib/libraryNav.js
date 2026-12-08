// The Library ("the spec book", docs/ui-rewrite/redesign-v2.md §3): its numbered left index, the counts and △ marks
// beside each entry, setup-step targets and query strings. Pure, so the index (components/LibraryNav.jsx), the page and
// scripts/test_library_nav.mjs agree. Every `?tab=` key that ever existed stays a working deep link: Taxes opens inside
// Pricing rules, and the document keys (estimate, proposal, rfi, bidsheets, letterhead) open their tab in Templates.
import { tx } from "../i18n/index.js";
import { checklistWords } from "./setupModel.js";

export const LIBRARY_INDEX = [
  { id: "cost_items", number: "01", label: tx("Items") },
  { id: "labor_crews", number: "02", label: tx("Labor") },
  { id: "equipment", number: "03", label: tx("Equipment") },
  { id: "assembly", number: "04", label: tx("Assemblies") },
  { id: "conditions", number: "05", label: tx("Conditions") },
  { id: "cost_codes", number: "06", label: tx("Cost codes") },
  { id: "imports", number: "07", label: tx("Price lists & imports"), brief: "Imports" },
  { id: "pricing", number: "08", label: tx("Pricing rules") },
  { id: "templates", number: "09", label: tx("Templates") },
];
// below the index rule: the setup checklist (the dashboard has the company's; this one reads the library's steps)
export const LIBRARY_UTILITIES = [{ id: "setup", label: tx("Setup checklist"), short: "S", brief: "Setup" }];
// Templates: the documents every project's exports use
// The built-in template names and notes backend/company_library.py sends in English, listed here so they are translated.
// i18n: translate values
const BUILTIN_TEMPLATE_COPY = { estimate: "Standard estimate", proposal: "Standard proposal", rfi: "Standard RFI", assembly: "Blank assembly",
  letterhead: "Letterhead proposal", letterheadNote: "Letterhead, Base Bid, Alternates, Scope by finish tag (product and rooms), Inclusions, Exclusions and Clarifications." };
void BUILTIN_TEMPLATE_COPY;
/** A template's name as shown: the built-in ones in the app's language, a company's own as typed. */
export const templateName = (t) => (t?.builtin ? tx(t.name) : t?.name);
export const TEMPLATE_TABS = [["proposal", "Proposal"], ["estimate", "Estimate"], ["rfi", "RFI"], ["bidsheets", "Bid sheets"], ["letterhead", "Letterhead"]];
const TEMPLATE_KEYS = new Set(TEMPLATE_TABS.map(([k]) => k));

export const LIBRARY_SECTIONS = [...LIBRARY_INDEX.map((s) => s.id), "setup", "taxes", ...TEMPLATE_KEYS];
export const SECTION_LABELS = {
  ...Object.fromEntries(LIBRARY_INDEX.map((s) => [s.id, s.label])), setup: tx("Setup checklist"), taxes: tx("Pricing rules"),
  ...Object.fromEntries(TEMPLATE_TABS.map(([k, l]) => [k, `${l} template`])), bidsheets: tx("Bid sheets"), letterhead: tx("Letterhead"),
};

// The costbook kinds each rates section lists.
export const COSTBOOK_SECTIONS = {
  cost_items: ["items"], labor_crews: ["labor_classes", "crews", "productivity"],
  equipment: ["equipment"], cost_codes: ["cost_codes"], taxes: ["taxes"],
};

/** A `?tab=` value → the section key the page shows (an unknown one opens Items, the Library's home). */
export function librarySection(raw) {
  return LIBRARY_SECTIONS.includes(raw) ? raw : "cost_items";
}
/** The index entry a section key lights up: Taxes lives in Pricing rules, the document keys in Templates. */
export function indexEntry(tab) {
  if (tab === "taxes") return "pricing";
  if (TEMPLATE_KEYS.has(tab)) return "templates";
  return tab;
}
/** The Templates tab a key opens ("templates" itself opens the proposal). */
export function templateTab(tab) {
  return TEMPLATE_KEYS.has(tab) ? tab : "proposal";
}

export function setupProgress(steps) {
  const list = Array.isArray(steps) ? steps : [];
  return { done: list.filter((s) => s.done).length, total: list.length, next: list.find((s) => !s.done && !s.optional) || null };
}

const custom = (rows) => (Array.isArray(rows) ? rows.filter((r) => !r.builtin).length : 0);
const rowCount = (rows) => (Array.isArray(rows) ? rows.length : rows && typeof rows === "object" ? Object.keys(rows).length : 0);

/** Items that cannot price a bid as they stand: no price, or a starter ("sample") price. */
export function itemsNeedingYou(book) {
  const tags = book?.item_tags || {};
  return (book?.items || []).filter((r) => r.unit_cost == null || (tags[r.id] || []).includes("sample")).length;
}

// What the index shows beside a section, from data the page already loaded:
//   { count: n | null, needs: n, text, tone: "count" | "todo" | "none" | "ready" }
// null while the data behind it is still loading, so the row never flashes a wrong state. `needs` draws the amber △n.
//   lib = api.library()   book = api.costbook()   setup = api.estimatingSetup()   conditions = api.libraryConditions()
//   batches = api.costbookBatches()   products / productNeeds = the Items grid's product rows (a material item and its
//   labor twin are one product), when the page has them
export function sectionStatus(key, { lib, book, setup, conditions, batches, ...rest } = {}) {
  const make = (count, needs = 0, todo = false) => ({ count, needs, text: needs ? tx("{{needs}} need you", { needs }) : count ? String(count) : tx("Not set up"),
    tone: needs || (todo && !count) ? "todo" : count ? "count" : "none" });
  if (key === "setup") {
    if (!setup?.steps) return null;
    const { done, total, next } = setupProgress(setup.steps);
    return { count: null, needs: 0, text: done === total ? tx("Ready") : tx("{{done}} of {{total}}", { done, total }), tone: next ? "todo" : "ready" };
  }
  if (key === "pricing") return book ? make(null, 0) : null;
  if (COSTBOOK_SECTIONS[key]) {
    if (!book && !setup?.counts) return null;
    const n = COSTBOOK_SECTIONS[key].reduce((sum, kind) => sum + (book ? rowCount(book[kind]) : Number(setup.counts[kind] || 0)), 0);
    if (key === "cost_items" && book && rest.products != null) return make(rest.products, rest.productNeeds || 0, true);
    return make(n, key === "cost_items" && book ? itemsNeedingYou(book) : 0, key === "cost_items");
  }
  if (key === "conditions") return conditions ? make(rowCount(conditions.conditions)) : null;
  if (key === "imports") { const list = Array.isArray(batches) ? batches : batches?.batches; return list ? make(list.filter((b) => !b.rolled_back_at).length) : null; }
  if (!lib) return null;
  if (key === "assembly") return make(custom(lib.templates?.assembly));
  if (key === "templates") {
    const n = custom(lib.bidsheets) + ["estimate", "proposal", "rfi"].reduce((s, k) => s + custom(lib.templates?.[k]), 0);
    return make(n, letterheadNeed({ lib, setup }) ? 1 : 0);
  }
  return null;
}

/**
 * Why Templates carries an amber △: the letterhead (the setup model's letterhead item — logo AND address,
 * company_setup.py — when the server sends it). → { label, detail } or null. Templates says it in words, beside the
 * Letterhead tab, so the index mark always has a visible reason (e2e: "Templates △1 with no visible reason").
 */
export function letterheadNeed({ lib, setup } = {}) {
  const letter = setup?.steps?.find((s) => s.id === "letterhead");
  if (letter) return letter.done ? null : { label: checklistWords(letter.label) || tx("Letterhead: logo and address"), detail: checklistWords(letter.detail) || "" };
  const company = setup?.steps?.find((s) => s.id === "company");
  return company && !company.done && !lib?.letterhead?.logo ? { label: tx("Letterhead: logo and address"), detail: "" } : null;
}

// A setup step's backend href → the Library section it opens in place, or null when it leaves the Library
// (e.g. "/settings#company"). An unknown tab opens Items, as the page does.
export function stepSection(href) {
  if (typeof href !== "string" || !href.startsWith("/library")) return null;
  const query = href.split("#")[0].split("?")[1] || "";
  return librarySection(new URLSearchParams(query).get("tab"));
}

// The query string for a section, keeping every other parameter (?project=…, ?item=…) and dropping the bid-sheet
// mapping view, which belongs to one section only, and an open item, which belongs to Items.
export function sectionSearch(search, key) {
  const next = new URLSearchParams(search);
  next.set("tab", key);
  next.delete("map");
  if (key !== "cost_items") next.delete("item");
  return `?${next.toString()}`;
}
