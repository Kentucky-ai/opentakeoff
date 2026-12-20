// Company setup — the setup sheets' pure model (redesign v2 §2, "the cover sheet"). No React, no DOM, no fetch, so
// scripts/test_setup_model.mjs pins it in node. The server decides what is DONE (backend/company_setup.py: only real
// data ticks a sheet or a checklist item); this file says what each sheet is, its number and words, the order, the
// region presets, and the arithmetic the sheets show live (loaded labor rate, margin ↔ markup).
//
// The same sheets serve the first run (/setup/:sheet, pages/Setup/SetupFlow.jsx) and Settings › Company
// (pages/Setup/CompanyArea.jsx): company setup lives in one place.
import { tradeForCode } from "./costCodes.js";
import { normTag } from "./tags.js";
import { tx, appLocale } from "../i18n/index.js";
import { stepName } from "./estimateGrid.js";

/** How long a proposal is valid: a whole number of days from 1 to 365 (backend settings.valid_days, the same rule; W10 g:
 *  0, 45.5 and 1,000,000 were saved and -5 dropped with no word). → { days, error }: blank is no number and no error. */
export function validDays(text) {
  const t = String(text ?? "").trim();
  if (!t) return { days: null, error: "" };
  const n = Number(t);
  if (!/^\d+$/.test(t) || !(n >= 1 && n <= 365)) return { days: null, error: tx("Enter a whole number of days from 1 to 365.") };
  return { days: n, error: "" };
}

/** The days the Proposal sheet's preview prints: the typed value while it is valid, else the saved one (the field
 *  refused 2.5 and the preview read "valid 2.5 days"). null when neither is a valid number of days. */
export function previewDays(draft, saved) {
  const typed = validDays(draft).days;
  if (typed != null) return typed;
  const n = Number(saved);
  return saved != null && saved !== "" && Number.isFinite(n) ? validDays(String(Math.round(n))).days : null;
}

// The sheets, in order. `skippable: false` = the maths needs it (company region → currency; markups → every bid).
// backend/settings.py SETUP_STEPS and company_setup.SHEETS list the same ids (tests/test_setup_wizard.py pins it).
export const SHEETS = [
  { id: "company", number: "G-001", label: tx("Company"), title: tx("Your company"),
    lead: tx("Your name and where you work. The region sets your currency, units and how tax shows on a bid.") },
  { id: "trades", number: "G-002", label: tx("Trades"), title: tx("The trades you bid"),
    lead: tx("Pick every trade you bid. Each brings its own measures, conditions and AI takeoffs; a trade you do not pick never shows up in your projects.") },
  { id: "cost_data", number: "G-003", label: tx("Cost data"), title: tx("Where your prices come from"),
    lead: tx("Estimates price each line from your cost library. Bring in your own list, or start from labeled sample prices and replace them as you go.") },
  { id: "import", number: "G-004", label: tx("Import"), title: tx("Bring in your prices"),
    lead: tx("Drop the files you price from. They are read, sorted into your trades and shown to you; nothing is saved until you accept. Then build your assemblies from them.") },
  { id: "conditions", number: "G-005", label: tx("Conditions"), title: tx("Make conditions from your items"),
    lead: tx("A condition is what you measure on the plans, already priced from your items. One click per trade; every project's Add condition lists them.") },
  { id: "labor", number: "G-006", label: tx("Labor"), title: tx("Labor rates"),
    lead: tx("A wage with burden gives the loaded rate your crews price at. A small shop can use one blended rate.") },
  { id: "markups", number: "G-007", label: tx("Markups & tax"), title: tx("Markups and tax"),
    lead: tx("One ordered stack, the way every new estimate applies it. An estimate already started keeps its own numbers.") },
  { id: "proposal", number: "G-008", label: tx("Proposal"), title: tx("Your proposal"),
    lead: tx("Letterhead, terms and the inclusions and exclusions printed on every proposal. A project can change its own.") },
  { id: "team", number: "G-009", label: tx("Team"), title: tx("Your team"),
    lead: tx("Estimators price and send bids; reviewers check them; admins also set up the company.") },
  { id: "first_bid", number: "G-010", label: tx("First bid"), title: tx("Start your first bid"),
    lead: tx("Upload a plan set, look around the sample project, or re-bid a job you already know the number for.") },
];
export const SHEET_IDS = SHEETS.map((s) => s.id);
export const sheetById = (id) => SHEETS.find((s) => s.id === id) || null;
export const isSheet = (id) => SHEET_IDS.includes(id);

// Sheets a hosted workspace only offers (backend company_setup.HOSTED_ONLY, hosted_workspace.py): the Team sheet (seats,
// roles, "Invite your team") is kept for hosted workspaces and is not shown in the app on someone's own computer. The
// server's setup view says which this is (view.hosted_workspace); until it has, the sheet stays hidden.
export const HOSTED_ONLY_SHEETS = ["team"];
/** The sheets this workspace does not offer, as a `skip` list for nextSheet / prevSheet. */
export const hiddenSheets = (view) => (view?.hosted_workspace === true ? [] : HOSTED_ONLY_SHEETS);
/** Whether `id` is a sheet this workspace offers. */
export const sheetShown = (id, view) => isSheet(id) && !hiddenSheets(view).includes(id);

/**
 * Where /setup goes. A bare /setup waited for the server's setup view before choosing a sheet, so opening it directly
 * showed an untitled page (the progress line and a skeleton) until — or unless — the view arrived (live test
 * 2026-12-14 #78). It now goes at once to the sheet to resume (the first sheet while the view is still loading) and,
 * once the view is in, on to the sheet the server remembers. → a path to replace the URL with, or null to stay.
 * `resumeAsked`: this visit came from a bare /setup before the view had loaded.
 */
export function setupRedirect({ sheet, view = null, resumeAsked = false } = {}) {
  if (!isSheet(sheet)) return `/setup/${isSheet(view?.resume) ? view.resume : SHEET_IDS[0]}`;
  if (resumeAsked && view && isSheet(view.resume) && view.resume !== sheet) return `/setup/${view.resume}`;
  return null;
}

/** The sheet after / before `id` in the flow; `skip` lists sheets that do not apply now (import when no list). */
export function nextSheet(id, skip = []) {
  const at = SHEET_IDS.indexOf(id);
  for (let i = at + 1; i < SHEET_IDS.length; i++) if (!skip.includes(SHEET_IDS[i])) return SHEET_IDS[i];
  return null;
}
export function prevSheet(id, skip = []) {
  const at = SHEET_IDS.indexOf(id);
  for (let i = at - 1; i >= 0; i--) if (!skip.includes(SHEET_IDS[i])) return SHEET_IDS[i];
  return null;
}

/** Where Cost data goes on, by the path chosen: Import for your files; otherwise Conditions (the next sheet the flow has,
 *  where Back from Labor lands too). Skipping prices used to jump to Labor, past Conditions (W19). */
export function costDataNext(path) {
  return path === "import" ? "import" : "conditions";
}

/**
 * The sheet index (components/set/SheetIndex items): number, label, status mark and count from the server view.
 * Cost data and Import are ONE step in the setup count (both tick "Bring in your prices"), so they are ONE row here:
 * the list shows the steps the count counts (novice pass, coordinator decision 6). Numbers run 01…N down the list.
 */
const MARK_RANK = { needs: 4, done: 3, progress: 2, none: 1 };
export const indexIdFor = (id) => (id === "import" ? "cost_data" : id);
export function sheetIndexItems(view, { hrefFor } = {}) {
  const byId = Object.fromEntries((view?.sheets || []).map((s) => [s.id, s]));
  const hidden = hiddenSheets(view);
  const rows = SHEETS.filter((s) => s.id !== "import" && !hidden.includes(s.id)).map((s) => {
    const v = byId[s.id] || {};
    let status = v.skipped && (v.status || "none") === "none" ? "none" : v.status || "none";
    let count = v.count || undefined;
    let label = s.label;
    if (s.id === "cost_data") {
      const w = byId.import || {};
      const ws = w.status || "none";
      if ((MARK_RANK[ws] || 0) > (MARK_RANK[status] || 0)) status = ws;
      count = count || w.count || undefined;
      label = tx("Cost data & import");
    }
    return { id: s.id, label, status, count, ...(hrefFor ? { href: hrefFor(s.id) } : {}) };
  });
  return rows.map((r, i) => ({ ...r, number: String(i + 1).padStart(2, "0") }));
}

/**
 * The ONE setup count, said honestly against the ten sheets: the server counts checklist STEPS (company_setup.view
 * progress — the same number as the sidebar, the dashboard and Library › Setup), and two sheets share one step: Cost
 * data and Import both tick "Bring in your prices". Sample prices still in use are a step of their own. Returns
 * { text, note } or null before the view loads.
 */
export function setupProgress(view) {
  const p = view?.progress;
  if (!p || !p.total) return null;
  const samples = (view.checklist || []).some((it) => it.id === "samples");
  // the count is the checklist's: its AI steps (sign in, card, plan reading, models) are not sheets in this list, so the
  // note says so; without them it says how the list's sheets map onto the count
  const ai = (view.checklist || []).filter((it) => /^ai_/.test(it.id)).length;
  return {
    text: tx("{{done}} of {{total}} steps done", { done: p.done, total: p.total }),
    note: ai ? tx("{{n}} of them set up AI, outside these sheets", { n: ai })
      : samples ? tx("Cost data and Import are one step; replacing sample prices is another") : tx("Cost data and Import are one step"),
  };
}

// ── regions ───────────────────────────────────────────────────────────────────────────────────────────────────────
// What a region sets: the currency new projects price in, the units they measure in, and how tax reads. No tax rate is
// supplied (they differ by state, province and job); the admin types theirs on Markups & tax.
export const REGIONS = [
  { id: "us", label: tx("United States"), currency: "USD", units: "imperial", tax: tx("Sales tax on materials"),
    taxNote: tx("Estimates add your sales tax rate to the marked-up materials.") },
  { id: "ca", label: tx("Canada"), currency: "CAD", units: "metric", tax: "GST / HST / PST",
    taxNote: tx("Estimates add the tax line to materials. If yours applies to labour too, add a tax jurisdiction in Library › Pricing rules and choose it on the project.") },
  { id: "uk", label: tx("United Kingdom"), currency: "GBP", units: "metric", tax: "VAT",
    taxNote: tx("Estimates add the tax line to materials. For VAT on the whole bid, add a tax jurisdiction in Library › Pricing rules covering every cost type.") },
  { id: "ie", label: tx("Ireland"), currency: "EUR", units: "metric", tax: "VAT",
    taxNote: tx("Estimates add the tax line to materials. For VAT on the whole bid, add a tax jurisdiction in Library › Pricing rules covering every cost type.") },
  { id: "eu", label: tx("European Union (other)"), currency: "EUR", units: "metric", tax: "VAT",
    taxNote: tx("Estimates add the tax line to materials. For VAT on the whole bid, add a tax jurisdiction in Library › Pricing rules covering every cost type.") },
  { id: "au", label: tx("Australia"), currency: "AUD", units: "metric", tax: "GST",
    taxNote: tx("Estimates add the tax line to materials. For GST on the whole bid, add a tax jurisdiction in Library › Pricing rules covering every cost type.") },
  { id: "nz", label: tx("New Zealand"), currency: "NZD", units: "metric", tax: "GST",
    taxNote: tx("Estimates add the tax line to materials. For GST on the whole bid, add a tax jurisdiction in Library › Pricing rules covering every cost type.") },
  { id: "other", label: tx("Somewhere else"), currency: "", units: "metric", tax: tx("Tax"),
    taxNote: tx("Type your currency code below. Estimates add the tax line to materials.") },
];
export const regionById = (id) => REGIONS.find((r) => r.id === id) || null;

// The time zones Setup › More settings offers, and the one a region settles. A region spanning several zones (Canada,
// Australia, the EU) presets none: no province or state is on file, so the person picks one (tester W24: Canada stayed
// Eastern). The US keeps Eastern, the app's default since it shipped.
export const TIME_ZONES = [["America/New_York", "Eastern"], ["America/Chicago", "Central"], ["America/Denver", "Mountain"],
  ["America/Phoenix", "Arizona"], ["America/Los_Angeles", "Pacific"], ["America/Anchorage", "Alaska"], ["Pacific/Honolulu", "Hawaii"],
  ["America/Toronto", "Toronto"], ["America/Vancouver", "Vancouver"], ["Europe/London", "London"], ["Europe/Dublin", "Dublin"],
  ["Australia/Sydney", "Sydney"], ["Pacific/Auckland", "Auckland"]];
const REGION_ZONE = { us: "America/New_York", uk: "Europe/London", ie: "Europe/Dublin", nz: "Pacific/Auckland" };
/** The time zone More settings opens on: the company's own when it saved one (`saved`, the setup view's time_zone_saved),
 *  else the one its region settles, "" when the region spans several; with no region yet, the saved setting as before. */
export function timeZoneFor(settings = {}, saved = true) {
  if (saved && settings.time_zone) return settings.time_zone;
  if (!saved && settings.company_region) return REGION_ZONE[settings.company_region] ?? "";
  return settings.time_zone || "America/New_York";
}

/** The settings a region choice writes. A currency typed by hand for "other" wins; known regions set their own. */
export function regionPatch(regionId, typedCurrency = "") {
  const r = regionById(regionId);
  if (!r) return {};
  const currency = r.currency || String(typedCurrency || "").trim().toUpperCase().slice(0, 3);
  return { company_region: r.id, units_system: r.units, ...(currency ? { currency } : {}) };
}

// ── labor ─────────────────────────────────────────────────────────────────────────────────────────────────────────
const num = (v) => { const n = Number(v); return Number.isFinite(n) && n > 0 ? n : 0; };
/** The loaded hourly rate, exactly as backend costbook.loaded_rate: wage × (1 + burden) × overtime + fringe. */
export function loadedRate({ base_wage, burden_pct, fringe, overtime_multiplier } = {}) {
  const ot = Number(overtime_multiplier) > 0 ? Number(overtime_multiplier) : 1;
  return Math.round((num(base_wage) * (1 + num(burden_pct) / 100) * ot + num(fringe)) * 100) / 100;
}

// One rule for a labor rate, read by Company setup › Labor and the Library's labor class drawer (W4: the drawer saved a
// wage of 0, 1e9 and a 400 % burden the setup sheet refused). A figure is a plain number (6.5, never 1e9); the wage is
// above 0 and at most MAX_HOURLY an hour, burden 0 to 300 %, fringe 0 to MAX_HOURLY an hour, overtime 1 to 3 times.
export const MAX_HOURLY = 1000;
const PLAIN = /^\s*\d+(?:\.\d+)?\s*$|^\s*\.\d+\s*$/;
const blankish = (v) => v == null || String(v).trim() === "";
const plain = (v) => (typeof v === "number" ? (Number.isFinite(v) && v >= 0 && Math.abs(v) < 1e15 && !/e/i.test(String(v)) ? v : null)
  : PLAIN.test(String(v ?? "")) ? Number(v) : null);
/** What is wrong with a labor rate, by field ({} when it saves): name, base_wage, burden_pct, fringe, overtime_multiplier. */
export function laborClassProblems({ name, base_wage, burden_pct, fringe, overtime_multiplier } = {}) {
  const out = {};
  const money = (n) => n.toLocaleString(appLocale());
  if (!String(name ?? "").trim()) out.name = tx("Name this rate.");
  const wage = plain(base_wage);
  if (wage == null || !(wage > 0)) out.base_wage = tx("Enter the hourly wage.");
  else if (wage > MAX_HOURLY) out.base_wage = tx("An hourly wage is at most {{max}}.", { max: money(MAX_HOURLY) });
  if (!blankish(burden_pct)) { const b = plain(burden_pct); if (b == null || b > 300) out.burden_pct = tx("0 to 300 %."); }
  if (!blankish(fringe)) { const f = plain(fringe); if (f == null || f > MAX_HOURLY) out.fringe = tx("Fringe is 0 to {{max}} an hour.", { max: money(MAX_HOURLY) }); }
  if (!blankish(overtime_multiplier)) { const o = plain(overtime_multiplier); if (o == null || o < 1 || o > 3) out.overtime_multiplier = tx("Overtime is 1 to 3 times the wage."); }
  return out;
}
/** The loaded rate of a labor rate whose figures pass the rule, else null: an invalid figure is never computed (a rate
 *  still to be named computes while it is typed). */
export function checkedLoadedRate(row = {}) {
  return Object.keys(laborClassProblems({ ...row, name: "x" })).length ? null : loadedRate(row);
}

/** What prices from a labor class (tester W18: editing or deleting one did not say): the crews it is a member of and
 *  the Library items priced from its rate (hours × it), by name. `book` is the Library summary (lists or id maps). */
export function laborClassUses(book = {}, classId = "") {
  const list = (v) => (Array.isArray(v) ? v : Object.values(v || {}));
  if (!classId) return { crews: [], items: [] };
  const names = (rows) => [...new Set(rows.map((r) => String(r.name || r.id || "").trim()).filter(Boolean))].sort((a, b) => a.localeCompare(b));
  return {
    crews: names(list(book.crews).filter((c) => (c.members || []).some((m) => m?.labor_class_id === classId))),
    items: names(list(book.items).filter((i) => i?.labor_class_id === classId)),
  };
}
/** laborClassUses in one line: "Floor crew (crew); Carpet tile labor and 4 more Library items", or "" when nothing uses it. */
export function laborClassUseWords(uses = {}) {
  const few = (names) => (names.length <= 3 ? names.join(", ") : tx("{{names}} and {{n}} more", { names: names.slice(0, 3).join(", "), n: names.length - 3 }));
  const parts = [];
  if (uses.crews?.length) parts.push(tx("crews: {{names}}", { names: few(uses.crews) }));
  if (uses.items?.length) parts.push(tx("Library items: {{names}}", { names: few(uses.items) }));
  return parts.join("; ");
}

// ── margins ───────────────────────────────────────────────────────────────────────────────────────────────────────
// The estimate stores labor and material as a gross MARGIN (bid = cost ÷ (1 − m)); people often think in MARKUP
// (bid = cost × (1 + k)). Typed as a markup, a value is saved as the margin it equals.
export const marginToMarkup = (m) => (Number(m) >= 100 ? Infinity : Math.round((10000 * Number(m)) / (100 - Number(m))) / 100);
export const markupToMargin = (k) => Math.round((10000 * Number(k)) / (100 + Number(k))) / 100;
// Saved unrounded: a 15 % markup is a 13.043478… % margin, and 13.04 sells 685.00 of cost at 787.72, not 787.75.
const exactMargin = (k) => (100 * Number(k)) / (100 + Number(k));
/** A saved percent as people read it: at most two decimals (13.043478… reads 13.04). Display only — never saved back. */
/** What a stored margin reads as a markup, and — for an estimate stored before margins were saved exactly (13.04 for a
 *  typed 15 % markup) — the exact margin that markup is: { markup, exactFor, exact } or null. Offered only when the
 *  margin is within a hundredth of a round markup (a half point), never for a margin typed as a margin (owner
 *  decision 2026-11-21: stored margins are never migrated silently; the estimate shows it and offers one click). */
export function marginAsMarkup(m) {
  const v = Number(m);
  if (!Number.isFinite(v) || v <= 0 || v >= 100) return null;
  const k = (100 * v) / (100 - v);
  const round = Math.round(k * 2) / 2;
  const exact = exactMargin(round);
  const near = Math.abs(k - round) < 0.01 && Math.abs(v - exact) > 1e-9;
  return { markup: Math.round(k * 100) / 100, ...(near ? { exactFor: round, exact } : {}) };
}
/** Does a project's markup differ from the company's as people read them (two places)? 13.04 against the 13.043478…
 *  a 15 % markup saves read "13.04 % / 13.04 % Overridden" (trade check, electrical). */
export const pctDiffers = (a, b) => a != null && b != null && pctLabel(a) !== pctLabel(b);
export const pctLabel = (v) => (v == null || v === "" || !Number.isFinite(Number(v)) ? v : String(Math.round(Number(v) * 100) / 100));

// The stack every new estimate applies, in order (backend markup.default_stack): the rows the Markups sheet lists.
// `key` is the settings key; `where` names the sheet a row is set on when it is not set here.
export const STACK = [
  { id: "waste", label: tx("Waste"), key: "default_waste_pct", unit: "%", note: tx("On quantities, before any price. A condition's own waste wins.") },
  { id: "burden", label: tx("Labor burden"), where: "labor", note: tx("Inside the loaded labor rate (Labor).") },
  { id: "freight", label: tx("Materials handling"), key: "default_freight_rate_pct", unit: "%", note: tx("Freight on material cost, marked up with it.") },
  { id: "labor_margin", label: tx("Labor"), key: "default_labor_margin_pct", unit: "%", margin: true },
  { id: "material_margin", label: tx("Material"), key: "default_material_margin_pct", unit: "%", margin: true },
  { id: "tax", label: tx("Sales tax"), key: "default_tax_rate_pct", unit: "%", note: tx("On the marked-up materials.") },
  { id: "overhead", label: tx("Overhead"), key: "default_overhead_pct", unit: "%", note: tx("A share of labor plus material cost.") },
  { id: "contingency", label: tx("Contingency"), key: "default_contingency_pct", unit: "%", note: tx("A share of labor plus material cost.") },
  { id: "profit", label: tx("Profit"), key: "default_profit_pct", unit: "%", note: tx("On the running total.") },
  { id: "bond", label: tx("Bond"), key: "default_bond_pct", unit: "%", note: tx("On everything before it.") },
  { id: "round", label: tx("Round the bid up to"), key: "default_round_to", unit: "money", note: tx("Up to the next multiple. 0 turns it off.") },
];
export const MARKUP_KEYS = STACK.filter((r) => r.key).map((r) => r.key);
const MAX = { default_labor_margin_pct: 95, default_material_margin_pct: 95, default_round_to: 1000000 };

/** Problems with typed markups, keyed by settings key ({} = fine). `basis` is how labor / material were typed. */
export function markupErrors(values = {}, basis = "margin", minMargin = "") {
  const out = {};
  for (const row of STACK.filter((r) => r.key)) {
    const raw = values[row.key];
    if (raw === "" || raw == null) continue;
    const v = Number(raw);
    if (!Number.isFinite(v) || v < 0) { out[row.key] = "Enter 0 or more."; continue; }
    const asMargin = row.margin && basis === "markup" ? markupToMargin(v) : v;
    const max = MAX[row.key] ?? 100;
    // a margin's cap is the 95 % the engine takes (backend markup.normalize_stack), said as such: 96 to 99 were refused
    // with "must be under 100 %" (tester W17)
    if (asMargin > max) out[row.key] = row.margin ? tx("A margin is at most {{max}} %.", { max: max.toLocaleString(appLocale()) }) : `At most ${max.toLocaleString(appLocale())}${row.unit === "%" ? " %" : ""}.`;
  }
  if (minMargin !== "" && minMargin != null) {
    const m = Number(minMargin);
    if (!Number.isFinite(m) || m < 0 || m > 95) out.min_margin_pct = "Between 0 and 95 %.";
  }
  return out;
}

/** The basis the Markups sheet reopens in, and a saved value as it reads there: margins are stored, a markup typed as
 * 20 % reads 20 % markup again (it showed as a 16.67 % margin — trade check 2026-11-21). */
export function savedMarkupBasis(settings = {}) {
  if (settings.markup_basis === "markup" || settings.markup_basis === "margin") return settings.markup_basis;
  // saved before the basis was stored: a margin that is not a 2-place number but is exactly a 2-place markup (13.0434…
  // is 15 %) was typed as that markup (concrete trade check 2026-11-21: a 15 % markup kept as 13.04 % sold $6,000 of
  // material for $6,899.72, not $6,900.00)
  const clean = (x) => Math.abs(x * 100 - Math.round(x * 100)) < 1e-6;
  return STACK.filter((r) => r.margin).some((r) => {
    const m = Number(settings[r.key]);
    return Number.isFinite(m) && m > 0 && m < 100 && !clean(m) && Math.abs(exactMargin(marginToMarkup(m)) - m) < 1e-9;
  }) ? "markup" : "margin";
}
export function savedMarkupValue(key, stored, basis) {
  if (stored === "" || stored == null) return "";
  const row = STACK.find((r) => r.key === key);
  return String(row?.margin && basis === "markup" ? marginToMarkup(stored) : stored);
}

/** The margins the labor and material figures stand for, as a sheet opened on saved settings shows them: a saved
 *  30 % margin reads 42.86 as a markup, and saving that 42.86 untouched keeps 30 (markupPatch's `exact`). */
export function savedMarkupExact(settings = {}, basis = "margin") {
  const out = {};
  for (const row of STACK.filter((r) => r.margin)) {
    const m = Number(settings[row.key]);
    if (settings[row.key] === "" || settings[row.key] == null || !Number.isFinite(m)) continue;
    out[row.key] = { shown: savedMarkupValue(row.key, settings[row.key], basis), margin: m };
  }
  return out;
}

/** Switch how labor and material are typed (margin ↔ markup): { values, exact }. The figures shown are rounded to two
 *  places; `exact` keeps the margin each stands for, so switching and saving never moves the bid (tester W17). */
export function markupBasisSwitch(values = {}, from = "margin", to = "markup", exact = {}) {
  const next = { ...values }, kept = {};
  if (from === to) return { values: next, exact: { ...exact } };
  for (const row of STACK.filter((r) => r.margin)) {
    const raw = values[row.key];
    if (raw === "" || raw == null) continue;
    const x = Number(raw);
    if (!Number.isFinite(x)) continue;
    const prior = exact?.[row.key];
    const margin = prior && prior.shown === String(raw) && Number.isFinite(prior.margin) ? prior.margin
      : from === "markup" ? exactMargin(x) : x;
    next[row.key] = String(to === "markup" ? marginToMarkup(margin) : Math.round(margin * 100) / 100);
    kept[row.key] = { shown: next[row.key], margin };
  }
  return { values: next, exact: kept };
}

/** A live-example step as the estimator typed it: with markups, "Labor markup 25 %" rather than "Labor margin 20 %". */
export function exampleStepLabel(step = {}, basis = "margin") {
  const rate = Number(step.rate_pct);
  if (basis === "markup" && ["labor_margin", "material_margin"].includes(step.id) && rate > 0 && rate < 100) {
    return `${step.id === "labor_margin" ? tx("Labor markup") : tx("Material markup")} ${+marginToMarkup(rate).toFixed(2)} %`;
  }
  // the engine's own step names print in the app's language, as the Estimate's (estimateGrid stepName)
  return `${step.name ? stepName(step) : ""}${rate ? ` ${+rate.toFixed(2)} %` : ""}`;
}

/** The settings patch the Markups sheet saves: numbers, labor/material converted to margins when typed as markups.
 *  `exact` ({ key: { shown, margin } }, from markupBasisSwitch / savedMarkupExact): a labor or material figure still
 *  as the switch or the saved settings showed it is saved as the margin it stands for, not as that figure converted
 *  back — a 30 % margin shown as a 42.86 % markup was saved as 30.0014 % and moved the bid (tester W17). */
export function markupPatch(values = {}, basis = "margin", exact = {}) {
  const out = {};
  for (const row of STACK.filter((r) => r.key)) {
    const raw = values[row.key];
    if (raw === "" || raw == null) continue;
    const v = Number(raw);
    const kept = row.margin ? exact?.[row.key] : null;
    out[row.key] = kept && kept.shown === String(raw) && Number.isFinite(kept.margin) ? kept.margin
      : row.margin && basis === "markup" ? exactMargin(v) : v;
  }
  out.markup_basis = basis === "markup" ? "markup" : "margin";
  return out;
}

// ── the dashboard checklist ───────────────────────────────────────────────────────────────────────────────────────
// Where each server checklist item is fixed. Prices and labor live in the Library once setup is done; the rest open
// their sheet. Items come from the server (company_setup.checklist) so the dashboard, the sidebar and Library agree.
const LIBRARY_HREF = { samples: "/library?tab=cost_items", conditions: "/library?tab=conditions" };
// The AI steps (company_setup.checklist, only when Kentucky AI is offered) are not setup sheets: each links straight to
// where it is done (it.link from the server); "Add a card" carries action "add_card": the caller opens the card page
// itself (lib/billing.js openAddCard), and the link is the fallback.
export const AI_STEPS = ["ai_signin", "ai_card", "ai_index", "ai_models"];
// The markups a company never set, said where its "Set markups and tax" check is (backend company_setup default_markups:
// { field: percent }): they price every estimate all the same (retest 2026-12-16: the check read To do while 30% / 30% /
// 2% applied in the bid total). "Using the default markups: 30% labor margin, 30% material margin, 2% freight, no sales tax".
// i18n: translate values
const MARKUP_WORDS = { labor_margin_pct: "{{v}}% labor margin", material_margin_pct: "{{v}}% material margin",
  overhead_pct: "{{v}}% overhead", profit_pct: "{{v}}% profit", contingency_pct: "{{v}}% contingency",
  bond_pct: "{{v}}% bond", freight_rate_pct: "{{v}}% freight", tax_rate_pct: "{{v}}% sales tax" };
export function defaultMarkupsWords(d) {
  if (!d || typeof d !== "object") return "";
  const parts = Object.entries(MARKUP_WORDS).filter(([f]) => f in d).map(([f, words]) => (Number(d[f])
    ? tx(words, { v: Math.round(Number(d[f]) * 100) / 100 }) : f === "tax_rate_pct" ? tx("no sales tax") : "")).filter(Boolean);
  return parts.length ? tx("Using the default markups: {{list}}", { list: parts.join(", ") }) : "";
}

export function checklistItems(view, { firstRun = false } = {}) {
  return (view?.checklist || []).map((it) => {
    const detail = it.id === "markups" && it.defaults ? defaultMarkupsWords(it.defaults) || it.detail : it.detail;
    const base = { id: it.id, label: it.label, done: !!it.done, count: it.count, detail: it.done ? undefined : detail };
    if (AI_STEPS.includes(it.id)) return { ...base, href: it.link || "/marketplace", ...(it.action && !it.done ? { action: it.action } : {}) };
    return { ...base, href: (!firstRun && LIBRARY_HREF[it.id]) || `/setup/${it.sheet}` };
  });
}

// The sidebar's "Finish setup" list labels (components/Shell.jsx reads STEP_NEED[id] through CompanySetup.jsx).
export const CHECKLIST_LABELS = {
  company: tx("Company and region"), trades: tx("Pick the trades you bid"), prices: tx("Bring in your prices"), samples: tx("Replace sample prices"),
  conditions: tx("Make conditions from your items"), labor: tx("Set labor rates"), markups: tx("Set markups and tax"),
  letterhead: tx("Letterhead: logo and address"), team: tx("Invite your team"), first_bid: tx("Start your first bid"),
  ai_signin: tx("Sign in to Kentucky AI"), ai_card: tx("Add a card"), ai_index: tx("Index a plan set"), ai_models: tx("Run a drawing model"),
};
export const CHECKLIST_SHEET = {
  company: "company", trades: "trades", prices: "cost_data", samples: "cost_data", conditions: "conditions", labor: "labor",
  markups: "markups", letterhead: "proposal", team: "team", first_bid: "first_bid",
};

// ── proposal language seeded per trade ────────────────────────────────────────────────────────────────────────────
// Common exclusions a sub in each trade states, offered as suggestions (never added on their own). Plain wording, no
// vendor or code references; the admin keeps, edits or ignores each.
export const COMMON_EXCLUSIONS = [
  "Permits, fees and bonds unless listed", "Work outside normal business hours", "Hazardous material testing or abatement",
];
export const TRADE_EXCLUSIONS = {
  flooring: ["Moisture testing and mitigation beyond the stated allowance", "Floor preparation beyond minor patching", "Furniture moving"],
  drywall: ["Fire-rated assemblies not shown on the drawings", "Blocking and backing by others", "Level 5 finish unless specified"],
  paint: ["Wall repair beyond minor patching", "Painting of factory-finished items", "Exterior painting unless listed"],
  "acoustical ceiling": ["Ceiling access panels for other trades", "Seismic bracing unless specified"],
  "wall covering": ["Wall preparation beyond primer", "Removal of existing wall covering"],
  "doors and windows": ["Door hardware keying and access control wiring", "Final adjustment after other trades"],
  casework: ["Appliances and plumbing fixtures", "Countertop cut-outs not on the shop drawings"],
  "wood base": ["Wall repair after base removal", "Site finishing unless specified"],
  roofing: ["Roof deck repair", "Rooftop equipment curbs by others"],
  waterproofing: ["Testing and inspection fees", "Repair of substrate defects"],
  concrete: ["Winter protection and heating", "Testing and inspection"],
  masonry: ["Steel lintels supply", "Cleaning of other trades' work"],
  "structural steel": ["Field touch-up painting", "Fireproofing"],
  carpentry: ["Finish carpentry", "Engineered design not on the drawings"],
  electrical: ["Utility company charges", "Low-voltage and data cabling unless listed", "Temporary power beyond the job trailer"],
  "low voltage": ["Conduit and back boxes by the electrician", "Owner-furnished equipment programming"],
  "fire alarm": ["Monitoring contract", "Conduit by others unless listed"],
  plumbing: ["Utility tap and meter fees", "Fixtures not on the schedule"],
  mechanical: ["Controls wiring unless listed", "Test and balance by others"],
  "fire sprinkler": ["Fire pump and backflow unless listed", "Water flow test fees"],
  sitework: ["Rock excavation", "Unsuitable soil removal"],
  landscaping: ["Maintenance beyond the warranty period", "Irrigation tap fees"],
  glazing: ["Window treatments", "Structural steel for openings"],
  specialties: ["Blocking in walls", "Owner-furnished items installation unless listed"],
};
export function exclusionSuggestions(trades = [], existing = []) {
  const have = new Set((existing || []).map((x) => String(x).trim().toLowerCase()));
  const all = [...(trades || []).flatMap((t) => (TRADE_EXCLUSIONS[t] || []).map((text) => ({ trade: t, text }))),
    ...COMMON_EXCLUSIONS.map((text) => ({ trade: "", text }))];
  return all.filter((x) => !have.has(x.text.toLowerCase()));
}

// ── which trade an imported item belongs to ───────────────────────────────────────────────────────────────────────
// For "Make conditions from your items", in this order: the item's own trade (its cost code in Library › Cost codes),
// its cost code's division (26 27 26 → electrical, lib/costCodes.js), a sample kit's code, the words of its name
// (receptacle, GFCI, conduit, THHN, troffer → electrical; membrane, shingle, flashing → roofing …), its code's prefix
// (E-100 / EL-1 → electrical, R-130 / RF-1 → roofing, P- → plumbing, M- → mechanical …), the company's only trade, and
// finally the trade of another item with the same code prefix (PT-3 goes with PT-1). Name words and prefixes only ever
// pick one of the COMPANY's trades (nothing from a trade it did not pick); a cost code names its trade outright.
// Anything left is "" and the sheet asks. Each answer says how it was found, so a guess is shown as one.
const codePrefix = (tag) => String(tag || "").split(/[-\s.]/)[0].toUpperCase();
const words = (s) => ` ${String(s || "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim()} `;

/** Words in an item's name that say its trade (matched as whole words). */
export const TRADE_KEYWORDS = {
  electrical: ["receptacle", "receptacles", "gfci", "gfi", "duplex", "conduit", "emt", "imc", "rigid conduit", "thhn", "thwn", "mc cable",
    "wire", "wiring", "troffer", "luminaire", "light fixture", "lighting", "led", "breaker", "panelboard", "switchboard", "disconnect",
    "transformer", "junction box", "j box", "device box", "toggle switch", "dimmer", "occupancy sensor", "feeder", "branch circuit"],
  roofing: ["membrane", "tpo", "epdm", "pvc roofing", "modified bitumen", "shingle", "shingles", "flashing", "drip edge", "underlayment",
    "coping", "scupper", "roof drain", "roof", "roofing", "cricket", "ridge vent", "gutter", "downspout", "polyiso", "cover board", "walkway pad"],
  plumbing: ["water closet", "lavatory", "urinal", "faucet", "sink", "pex", "copper pipe", "cast iron", "cleanout", "water heater",
    "floor drain", "hose bibb", "backflow", "sanitary", "vent pipe"],
  mechanical: ["duct", "ductwork", "diffuser", "grille", "register", "vav", "rtu", "ahu", "damper", "exhaust fan", "thermostat",
    "refrigerant", "condensing unit", "split system"],
  flooring: ["carpet", "carpet tile", "lvt", "lvp", "vct", "vinyl tile", "sheet vinyl", "resilient", "rubber base", "porcelain tile",
    "ceramic tile", "terrazzo", "epoxy floor"],
  drywall: ["gypsum", "gwb", "drywall", "metal stud", "metal studs", "steel stud", "steel studs", "track", "furring", "shaft wall",
    "tape and finish", "joint compound", "corner bead", "sound attenuation"],
  paint: ["paint", "primer", "eggshell", "semi gloss", "coating"],
  "acoustical ceiling": ["ceiling tile", "acoustical", "act", "grid", "suspended ceiling", "wall angle", "hanger wire"],
  "fire alarm": ["smoke detector", "heat detector", "horn strobe", "pull station", "facp", "fire alarm"],
  "fire sprinkler": ["sprinkler", "sprinkler head", "standpipe"],
  "low voltage": ["cat 6", "cat6", "cat 5e", "data drop", "card reader", "fiber", "wap", "camera"],
  concrete: ["concrete", "rebar", "slab", "footing", "ready mix", "formwork"],
  masonry: ["cmu", "brick", "block", "grout", "mortar", "stone veneer"],
  "structural steel": ["steel beam", "steel column", "joist", "deck", "lintel", "w8", "w10", "w12", "hss"],
  carpentry: ["stud wall", "plywood", "osb", "sheathing", "blocking", "lumber", "2x4", "2x6", "2x8"],
  glazing: ["storefront", "curtain wall", "glazing", "glass", "igu", "window film"],
  "doors and windows": ["door", "frame", "hardware", "hinge", "closer", "lockset", "window"],
  waterproofing: ["waterproofing", "dampproofing", "air barrier", "vapor barrier", "sealant", "insulation", "batt"],
  sitework: ["asphalt", "paving", "curb", "excavation", "backfill", "aggregate base", "storm pipe"],
  landscaping: ["sod", "shrub", "tree", "mulch", "irrigation", "seed"],
  specialties: ["toilet partition", "grab bar", "fire extinguisher", "mirror", "locker", "signage"],
  casework: ["cabinet", "casework", "countertop", "millwork"],
};

/** Code prefixes that say a trade (E-100, EL-1, R-130, RF-1, P-2 …). */
export const TRADE_PREFIXES = {
  electrical: ["E", "EL", "ELEC", "ELE", "LT", "LTG"], roofing: ["R", "RF", "ROOF", "RFG"], plumbing: ["P", "PL", "PLB", "PLMB"],
  mechanical: ["M", "MC", "MECH", "HVAC", "H"], flooring: ["F", "FL", "FLR", "CPT", "LVT", "VCT", "RB"], drywall: ["GWB", "DRY", "GB"],
  paint: ["PT", "PNT"], "acoustical ceiling": ["ACT", "AC"], "fire alarm": ["FA"], "fire sprinkler": ["FS", "FP"], "low voltage": ["LV", "T", "TC"],
  concrete: ["C", "CN", "CONC"], masonry: ["MS", "MAS"], "structural steel": ["S", "ST", "STL"], carpentry: ["RC", "CARP"],
  glazing: ["GL"], "doors and windows": ["DR", "D", "W"], waterproofing: ["WP"], sitework: ["SW", "CIV"], landscaping: ["LS", "L"],
  specialties: ["SP"], casework: ["CW", "MW"], "wood base": ["FC", "WB"], "wall covering": ["WC"],
};

// A CSI-style cost code (26 27 26, 07.54.00, 0954): only one of these names a division. A cost code's library id
// ("d7fd7e83194f") is not a code, and reading its digits as a division filed items under random trades.
const CSI_CODE = /^\d{2}(?:[\s.-]?\d{2}){0,3}(?:[\s.-]?\d{1,2})?$/;

/** A trade as the catalog names it: its id, its label or an alias, any case → the catalog id ("Roofing" → "roofing"). */
export function canonicalTrade(trade, catalog = []) {
  const t = String(trade || "").trim().toLowerCase();
  if (!t) return "";
  const hit = (catalog || []).find((c) => [c.id, c.label, ...(c.aliases || [])].some((w) => String(w || "").trim().toLowerCase() === t));
  return hit ? hit.id : t;
}

export function guessTrades(rows = [], { company = [], catalog = [], kitCodes = {} } = {}) {
  const out = {};
  const companyIds = (company || []).filter(Boolean);
  const mine = (catalog || []).filter((t) => companyIds.includes(t.id));
  const has = (name, w) => { const k = words(w).trim(); return k.length > 1 && name.includes(` ${k} `); };
  for (const x of rows || []) {
    // the item's own trade, as the catalog names it: a cost code saying "Roofing" and the company's "roofing" are ONE
    // trade (one group on the sheet, never two)
    if (x.trade) { out[x.item_id] = { trade: canonicalTrade(x.trade, catalog), how: "code" }; continue; }
    // a division or a sample kit only ever names one of the company's trades (a roofer's F-100 fascia is not flooring)
    const code = String(x.cost_code || "").trim();
    const byCode = CSI_CODE.test(code) ? tradeForCode(code, companyIds.length ? companyIds : null) : "";
    if (byCode) { out[x.item_id] = { trade: byCode, how: "code" }; continue; }
    const kit = kitCodes[codePrefix(x.tag)];
    if (kit && (!companyIds.length || companyIds.includes(kit))) { out[x.item_id] = { trade: kit, how: "sample" }; continue; }
    const name = words(x.name);
    // the company's trade whose words the name uses most (a "roof drain" is roofing, not plumbing, for a roofer)
    let best = null, bestHits = 0;
    for (const id of companyIds) {
      const t = mine.find((c) => c.id === id) || { id };
      const vocab = [...(TRADE_KEYWORDS[id] || []), ...[t.label, ...(t.aliases || [])].filter((w) => words(w).trim().length > 2), id];
      const hits = vocab.filter((w) => has(name, w)).length;
      if (hits > bestHits) { best = id; bestHits = hits; }
    }
    if (best) { out[x.item_id] = { trade: best, how: "name" }; continue; }
    const prefix = codePrefix(x.tag);
    const pre = companyIds.find((id) => (TRADE_PREFIXES[id] || []).includes(prefix));
    if (pre) { out[x.item_id] = { trade: pre, how: "prefix" }; continue; }
    if (companyIds.length === 1) { out[x.item_id] = { trade: companyIds[0], how: "only" }; continue; }
    out[x.item_id] = { trade: "", how: "" };
  }
  // an unmatched item takes the trade its code prefix already names, only when every matched item of that prefix is
  // in ONE trade: a supplier's prefix (SBS-GWB58X, SBS-ACT22 …) spans trades, and its first match filed every other
  // item, studs and joint compound under Acoustical ceiling (drywall trade check 2026-11-21)
  const byPrefix = {};
  for (const x of rows || []) {
    if (!out[x.item_id].trade || !x.tag) continue;
    const key = codePrefix(x.tag), trade = out[x.item_id].trade;
    byPrefix[key] = key in byPrefix && byPrefix[key] !== trade ? "" : trade;
  }
  for (const x of rows || []) if (!out[x.item_id].trade && byPrefix[codePrefix(x.tag)]) out[x.item_id] = { trade: byPrefix[codePrefix(x.tag)], how: "prefix" };
  return out;
}

/**
 * The company condition an item would update when filed under `trade` ("" when it would make a new one): the
 * library's own identity, trade + the tag's identity (backend condition_library.entry_key; RF-1 == rf 1). The server
 * marks `existing_id` only for an item whose cost code names its trade, so an item filed by its name or prefix read as
 * new on every visit after its condition was made; the library list answers for every item.
 */
export function savedCondition(x, trade, conditions = []) {
  const want = String(trade || "").trim().toLowerCase();
  if (!want || !x) return "";
  const tag = normTag(x.tag);
  const hit = (conditions || []).find((c) => String(c?.trade || "").trim().toLowerCase() === want && normTag(c?.tag) === tag);
  if (hit) return hit.id || "saved";
  return x.existing_id && String(x.trade || "").trim().toLowerCase() === want ? x.existing_id : "";
}

/**
 * The sheet's split of one trade's items: the new ones (the group's tick-all covers these) and the already-saved ones,
 * which sit in the same group with a quiet Saved mark and are updated only when ticked. `savedOf(x)` → id or "".
 */
export function splitSaved(list = [], savedOf = () => "") {
  const fresh = [], saved = [];
  for (const x of list || []) (savedOf(x) ? saved : fresh).push(x);
  return { fresh, saved };
}

/** Lines of a textarea → a clean list (and back). */
export const toLines = (t) => String(t || "").split("\n").map((x) => x.trim()).filter(Boolean);
