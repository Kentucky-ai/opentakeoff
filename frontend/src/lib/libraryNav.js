// The Library ("the spec book", docs/ui-rewrite/redesign-v2.md §3): its numbered left index, the counts and △ marks
// beside each entry, setup-step targets and query strings. Pure, so the index (components/LibraryNav.jsx), the page and
// scripts/test_library_nav.mjs agree. Every `?tab=` key that ever existed stays a working deep link: Taxes opens inside
// Pricing rules, and the document keys (estimate, proposal, rfi, bidsheets, letterhead) open their tab in Templates.
//
// The Library is also where the company's and the person's settings live (the Settings page moved in): the index lists
// them in groups under the price sections, the address keeps Settings' own form (#company with ?section=<sheet>,
// #account, #account-ai, #contacts, #ai, ?focus=<card>), and every old /settings link lands on the same place here
// (settingsRedirect). libraryRoute reads an address; entryLocation writes one.
import { tx } from "../i18n/index.js";

export const LIBRARY_INDEX = [
  { id: "cost_items", number: "01", label: tx("Items") },
  { id: "labor_crews", number: "02", label: tx("Labor") },
  { id: "equipment", number: "03", label: tx("Equipment") },
  { id: "assembly", number: "04", label: tx("Assemblies") },
  { id: "conditions", number: "05", label: tx("Conditions") },
  { id: "cost_codes", number: "06", label: tx("Cost codes") },
  { id: "imports", number: "07", label: tx("Price lists & imports"), brief: tx("Imports") },
  { id: "pricing", number: "08", label: tx("Pricing rules") },
  { id: "templates", number: "09", label: tx("Templates") },
];
// below the index rule: the setup checklist (the dashboard has the company's; this one reads the library's steps)
export const LIBRARY_UTILITIES = [{ id: "setup", label: tx("Setup checklist"), short: "S", brief: tx("Setup") }];
// Templates: the documents every project's exports use
export const TEMPLATE_TABS = [["proposal", tx("Proposal")], ["estimate", tx("Estimate")], ["rfi", tx("RFI")], ["bidsheets", tx("Bid sheets")], ["letterhead", tx("Letterhead")]];
const TEMPLATE_KEYS = new Set(TEMPLATE_TABS.map(([k]) => k));

export const LIBRARY_SECTIONS = [...LIBRARY_INDEX.map((s) => s.id), "setup", "taxes", ...TEMPLATE_KEYS];
export const SECTION_LABELS = {
  ...Object.fromEntries(LIBRARY_INDEX.map((s) => [s.id, s.label])), setup: tx("Setup checklist"), taxes: tx("Pricing rules"),
  proposal: tx("Proposal template"), estimate: tx("Estimate template"), rfi: tx("RFI template"), bidsheets: tx("Bid sheets"), letterhead: tx("Letterhead"),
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
  if (key === "imports") { const list = Array.isArray(batches) ? batches : batches?.batches; return list ? make(list.filter((b) => !b.rolled_back_at && !b.grid).length) : null; }   // imports only: reviewed table edits are listed, not counted (retest 4)
  if (!lib) return null;
  if (key === "assembly") return make(custom(lib.templates?.assembly));
  if (key === "templates") {
    const n = custom(lib.bidsheets) + ["estimate", "proposal", "rfi"].reduce((s, k) => s + custom(lib.templates?.[k]), 0);
    // a brand-new company (no setup step done yet) has the whole checklist open: Templates does not single out the
    // letterhead with a △1 (retest 3); the Setup checklist and the Templates page still say it
    const started = (setup?.steps || []).some((s) => s.done && s.id !== "letterhead");
    return make(n, started && letterheadNeed({ lib, setup }) ? 1 : 0);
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
  if (letter) return letter.done ? null : { label: letter.label || tx("Letterhead: logo and address"), detail: letter.detail || "" };
  const company = setup?.steps?.find((s) => s.id === "company");
  return company && !company.done && !lib?.letterhead?.logo ? { label: tx("Letterhead: logo and address"), detail: "" } : null;
}

// A setup step's backend href → the Library price section it opens in place, or null when it opens anything else
// (a settings section such as "/settings#company", which lands on the Library's Company group). An unknown tab opens
// Items, as the page does.
export function stepSection(href) {
  if (typeof href !== "string" || !href.startsWith("/library")) return null;
  const [path, hash = ""] = href.split("#");
  const route = libraryRoute({ search: path.split("?")[1] || "", hash }, { isAdmin: true });
  return route.kind === "library" ? route.tab : null;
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

// ── the settings that live in the Library ────────────────────────────────────────────────────────────────────────────
// Entry ids: a price section's key ("cost_items"), a company sheet ("company:markups"), or a settings tab ("account").
export const ACCOUNT_ENTRIES = [
  { id: "account-ai", label: tx("Account & AI") },
  { id: "account", label: tx("My account") },
  { id: "ai", label: tx("AI & data") },
];
const SETTINGS_HASHES = ["account-ai", "account", "company", "contacts", "ai", "team", "members"];
const SETTINGS_PARAMS = ["section", "focus", "field", "mailbox", "why", "workflow", "revision"];
const LIBRARY_PARAMS = ["tab", "map", "item", "id", "view", "f", "trade", "import"];

/**
 * The index's groups. `companyItems` are the company sheets this seat may open ([{ id, label, status, count }], from
 * the setup store; empty for a seat that is not an admin). Contacts is the company's address book, open to every seat.
 */
export function libraryGroups({ companyItems = [] } = {}) {
  // tab order: Company, Prices & items, Account (owner 2026-12-11)
  return [
    { id: "company", label: tx("Company"), items: [
      ...companyItems.map((x) => ({ ...x, id: `company:${x.id}` })),
      { id: "contacts", label: "Contacts" },
    ] },
    { id: "prices", label: tx("Prices & items"), items: LIBRARY_INDEX },
    { id: "account", label: tx("Account"), items: ACCOUNT_ENTRIES },
  ];
}

/**
 * What a Library address shows. A settings hash wins over ?tab=; no hash is a price section.
 *   → { kind: "library", tab, entry }                                    tab = the ?tab= key, entry = its index entry
 *   → { kind: "settings", tab, section, entry, anchor, teamSheet }       tab = account-ai | account | company | contacts | ai
 * `section` is the company sheet (?section=), `anchor` an #aa-… heading inside Account & AI, `teamSheet` true when an
 * old #team / #members link has to open the company's Team sheet. The company's setup checklist is part of the Library's
 * one Setup checklist (the old Import and Conditions sheets send themselves to their Library sections: CompanyArea).
 */
export function libraryRoute({ search = "", hash = "" } = {}, { isAdmin = false, hosted = false } = {}) {
  const params = new URLSearchParams(search);
  const raw = String(hash || "").replace(/^#/, "");
  const lib = (tab) => ({ kind: "library", tab, entry: indexEntry(tab) });
  const anchor = /^aa-[a-z-]+$/.test(raw) ? raw : "";
  // only Settings' own hashes are settings: any other (#top) is a price section, as it always was
  if (!anchor && !SETTINGS_HASHES.includes(raw)) return lib(librarySection(params.get("tab")));
  const want0 = anchor ? "account-ai" : raw === "team" ? "members" : raw;
  const teamSheet = want0 === "members" && isAdmin && hosted;
  const want = teamSheet ? "company" : want0;
  const tabs = ["account-ai", "account", ...(isAdmin ? ["company"] : []), "contacts", "ai"];
  const tab = tabs.includes(want) ? want : "account";
  if (tab !== "company") return { kind: "settings", tab, section: "", entry: tab, anchor, teamSheet: false };
  const section = teamSheet ? "team" : params.get("section") || "company";
  if (section === "checklist") return lib("setup");
  return { kind: "settings", tab, section, entry: `company:${section}`, anchor: "", teamSheet };
}

/** The group an index entry sits in ("prices" for the price sections and the setup checklist). */
export function entryGroup(entry) {
  const head = String(entry).split(":")[0];
  return head === "company" || head === "contacts" ? "company" : ACCOUNT_ENTRIES.some((e) => e.id === head) ? "account" : "prices";
}

/** Where an index entry lives: { search, hash }. ?project (the way back to an estimate) is kept; the rest starts clean. */
export function entryLocation(search, id) {
  const next = new URLSearchParams(search);
  for (const k of SETTINGS_PARAMS) next.delete(k);
  const [head, sheet] = String(id).split(":");
  if (head === "company" || ACCOUNT_ENTRIES.some((e) => e.id === head) || head === "contacts") {
    for (const k of LIBRARY_PARAMS) next.delete(k);
    if (head === "company") next.set("section", sheet || "company");
    const q = next.toString();
    return { search: q ? `?${q}` : "", hash: `#${head}` };
  }
  return { search: sectionSearch(`?${next.toString()}`, id), hash: "" };
}

/**
 * An old Settings address → the same place in the Library: the hash and the query are kept as they are (the Library
 * reads them the way Settings did), and /settings with no hash opens Account & AI, as it did.
 *   /settings                          → /library#account-ai
 *   /settings#account | #account-ai | #company | #contacts | #ai | #team | #members | #aa-…   → /library#<the same>
 *   /settings?section=<sheet>#company  → /library?section=<sheet>#company   (?focus=, ?field=, ?mailbox=, ?workflow= kept)
 */
export function settingsRedirect({ search = "", hash = "" } = {}) {
  const raw = String(hash || "").replace(/^#/, "");
  // an unknown hash opened My account there
  return { pathname: "/library", search, hash: !raw ? "#account-ai" : /^aa-[a-z-]+$/.test(raw) || SETTINGS_HASHES.includes(raw) ? `#${raw}` : "#account" };
}

// What the index's search looks through: every section, and the named things inside them (a settings card, a
// Templates tab). [label, entry id, extra] — extra.focus is the card a settings link lands on, extra.field a
// company field, extra.anchor a heading, extra.tab a ?tab= key inside its entry.
const FIND = [
  [tx("Sales tax"), "pricing", { tab: "taxes" }],
  ...TEMPLATE_TABS.map(([k, l]) => [tx(l), "templates", { tab: k }]),
  [tx("Logo"), "company:company"], [tx("Region"), "company:company"],
  [tx("Sales tax"), "company:markups"],
  [tx("Measured units"), "company:more", { field: "m-units" }], [tx("Currency"), "company:more", { field: "m-currency" }],
  [tx("Mail and RFQs"), "company:more", { field: "m-inbox" }], [tx("Purchase order numbers"), "company:more", { field: "m-po" }],
  [tx("Time zone"), "company:more", { field: "m-tz" }], [tx("Shared mailbox"), "company:more"],
  [tx("Kentucky AI account"), "account-ai", { anchor: "aa-account" }], [tx("Connect your own AI agent"), "account-ai", { anchor: "aa-agent" }],
  [tx("Use Kentucky AI from other software"), "account-ai", { anchor: "aa-other" }], [tx("What OpenTakeoff sends"), "account-ai", { anchor: "aa-privacy" }],
  [tx("Theme"), "account", { focus: "set-theme" }], [tx("Language"), "account", { focus: "set-language" }],
  [tx("My estimating defaults"), "account", { focus: "set-waste" }], [tx("Tour and sample project"), "account", { focus: "set-tour" }],
  [tx("Notifications"), "account", { focus: "set-notify" }], [tx("My mailbox"), "account", { focus: "set-mailbox" }],
  [tx("Password"), "account", { focus: "set-pw" }],
  [tx("Backups"), "ai", { focus: "set-backup" }], [tx("Download everything"), "ai", { focus: "set-export" }],
  [tx("Back up to my own folder"), "ai", { focus: "set-folder-backup" }], [tx("Cloud Backup"), "ai", { focus: "set-cloud-backup" }],
  [tx("Restore from a backup"), "ai", { focus: "set-restore" }],
];

/**
 * The index's search: sections and the named things inside them whose words contain every word typed.
 * → [{ key, label, within, entry, location: { search, hash } }] — `within` is the section a named thing sits in.
 */
export function findInLibrary(query, groups, search = "") {
  const words = String(query || "").toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return [];
  const hit = (...texts) => { const all = texts.join(" ").toLowerCase(); return words.every((w) => all.includes(w)); };
  const entries = [...groups.flatMap((g) => g.items.map((item) => ({ ...item, group: g.label }))), ...LIBRARY_UTILITIES.map((u) => ({ ...u, group: "" }))];
  const out = [];
  for (const e of entries) if (hit(e.label)) out.push({ key: e.id, label: e.label, within: e.group, entry: e.id, location: entryLocation(search, e.id) });
  for (const [label, entry, extra = {}] of FIND) {
    const home = entries.find((e) => e.id === entry);
    if (!home || !hit(label)) continue;   // a company setting is only found by a seat that has the company's sheets
    const at = entryLocation(search, extra.tab || entry);
    const q = new URLSearchParams(at.search);
    if (extra.focus) q.set("focus", extra.focus);
    if (extra.field) q.set("field", extra.field);
    const qs = q.toString();
    out.push({ key: `${entry}/${label}`, label, within: home.label, entry, location: { search: qs ? `?${qs}` : "", hash: extra.anchor ? `#${extra.anchor}` : at.hash } });
  }
  return out;
}
