// Display helpers only. The server checks suite, project and action authority. A project's trades are its work packages,
// chosen as chips (TradeChips): New Project starts from the company's trades (GET /api/company/trade-packages) and the
// Scope tab adds or removes them (one Scope, 2026-10-21). Plumbing and Electrical ride with General (#539).
import { tx } from "../i18n/index.js";

// The package a new project opens on: the first trade suite ticked (Flooring before Drywall), else the first package.
// Live 2026-10-18 (Multi-Trade: General + Flooring + Drywall ticked opened on General, and the estimator switched to
// Flooring by hand). Suite tools follow every enabled package on the server; the active one sets condition defaults and
// which package the assistant's candidate proposals book to.
// Since 2026-10-31 the first of the company's own trades in the bid (the order the company picked them), else General:
// a roofing + electrical bid opens on Roofing, not on whichever trade happens to have a suite.
// `preferredId` (GET /company/trade-packages company_active_package_id: the company's primary trade) wins when it is in
// the bid (tester 2026-12-15: a new project opened on General, not on the company's trade).
export function defaultActivePackageId(packages, preferredId) {
  if (preferredId && packages.some(package_ => package_.id === preferredId)) return preferredId;
  return (packages.find(package_ => package_.trade !== 'general' && package_.id !== 'general') || packages[0])?.id;
}

// The Scope tab's rows by trade (2026-10-21, one Scope): each item goes to its own package, else the package of its trade
// (a blank trade is flooring, the document-built path). An item whose trade is not in the bid lands in "By others".
export function groupScopeByTrade(items, packages) {
  const groups = (packages || []).map(p => ({ key: p.id, label: p.label, inBid: true, items: [] }));
  const byId = new Map(groups.map(g => [g.key, g]));
  const byTrade = new Map((packages || []).map(p => [p.trade, byId.get(p.id)]));
  const others = { key: '__by_others', label: tx("By others (not in this bid)"), inBid: false, items: [] };
  for (const item of items || []) {
    // a blank trade is the document-built flooring path only when Flooring is in the bid; else it is General's
    const trade = (item.trade || (byTrade.has('flooring') ? 'flooring' : 'general')).toLowerCase();
    // a trade item booked to another trade's package shows under its own trade (as it prices: packageForTrade)
    const booked = (packages || []).find(p => p.id === (item.work_package_id || ''));
    const own = booked && item.trade && !servesTrade(booked, item.trade)
      ? (packages || []).find(p => p.trade !== 'general' && servesTrade(p, item.trade)) || (packages || []).find(p => p.trade === 'general')
      : null;
    const group = byId.get(own?.id || item.work_package_id || '') || byTrade.get(trade) || others;
    group.items.push(item);
  }
  return [...groups.filter(g => g.items.length), ...(others.items.length ? [others] : [])];
}

// A trade package removed from or added to the bid, as the PUT /work-packages body. The active package stays unless it
// is the one removed, then the first remaining trade suite (else the first package) takes over.
export function packagesWithout(capabilities, id) {
  const work_packages = capabilities.work_packages.filter(p => p.id !== id);
  if (!work_packages.length) throw new Error('A bid needs at least one trade.');
  const active = capabilities.active_work_package_id === id ? defaultActivePackageId(work_packages) : capabilities.active_work_package_id;
  return { work_packages, active_work_package_id: active, base_version: capabilities.version };
}

export function packagesWith(capabilities, package_) {
  if (capabilities.work_packages.some(p => p.id === package_.id || p.trade === package_.trade)) throw new Error(`${package_.label} is already in this bid.`);
  return { work_packages: [...capabilities.work_packages, package_], active_work_package_id: capabilities.active_work_package_id,
    base_version: capabilities.version };
}

export function activePackage(capabilities) {
  return capabilities?.work_packages?.find(package_ => package_.id === capabilities.active_work_package_id) || null;
}

export function addedWorkPackage(packages, { id, label, trade, scope_ownership = 'contractor' }) {
  const name = String(label || '').trim(), kind = String(trade || '').trim().toLowerCase();
  if (!name || name.length > 120 || !kind || kind.length > 80) throw new Error('Enter a package name and trade.');
  if (typeof id !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$/.test(id) || packages.some(p => p.id === id)) throw new Error('Choose a unique package ID.');
  if (!['contractor', 'by_others', 'owner_furnished', 'unresolved'].includes(scope_ownership)) throw new Error('Choose the package responsibility.');
  return [...packages, { id, label: name, trade: kind, suite_id: null, scope_ownership }];
}

export function conditionDefaults(capabilities) {
  const package_ = activePackage(capabilities);
  if (!package_) return {};
  return { trade: package_.trade === 'flooring' ? '' : package_.trade,
    work_package_id: capabilities.legacy_defaults ? '' : package_.id };
}

// The package a new trade condition books to: its own trade's package (by trade, label or suite — "doors and windows" is
// the Doors & Windows package), else General, else the active one. Booking every condition to the active suite left a
// ceiling or roofing condition drawn while Flooring was active unpriced (trade check 2026-10-30). Mirrors the server's
// package_cost_policy._serves. A legacy project (no packages of its own) books nothing.
const tradeKey = (text) => String(text || '').toLowerCase().replace(/&/g, ' and ').replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '');
// The package owns this trade: its own trade (by trade, label or suite), any trade for General, a general item anywhere.
function servesTrade(package_, trade) {
  const key = tradeKey(trade);
  return key === 'general' || package_.trade === 'general'
    || [package_.trade, package_.label, package_.suite_id].some(v => v && tradeKey(v) === key);
}
// A "general" condition goes to the project's General package (else the active one): G-1, typed General with the picker
// on Doors, was filed under Doors (trades tester 2026-12-16).
export function packageForTrade(capabilities, trade) {
  const fallback = conditionDefaults(capabilities).work_package_id || '';
  const key = tradeKey(trade);
  if (!fallback || !key) return fallback;
  const packages = capabilities.work_packages || [];
  if (key === 'general') return packages.find(p => p.id === 'general' || p.trade === 'general')?.id || fallback;
  const own = packages.find(p => p.trade !== 'general' && servesTrade(p, trade));
  return (own || packages.find(p => p.trade === 'general' || p.id === 'general'))?.id || fallback;
}

// A trade the estimator names that no package of the project serves (a Flooring-only project gets an electrical
// count): the project gains a General package, which owns any trade (package_cost_policy._serves). Without it the
// trade's lines read "Who supplies? — choose" at $0 with nothing to choose (trade check 2026-10-30). Returns the
// packages to save, or null when one already serves the trade or the project predates work packages.
// A General condition is project-wide work: it needs the General package itself (every package "serves" a general item,
// so without this a project with no General trade filed G-1 under the trade on screen, Doors: coordinator check of
// 21de6f280).
export function packagesServingTrade(capabilities, trade) {
  const packages = capabilities?.work_packages || [];
  const key = tradeKey(trade);
  if (!packages.length || !key || capabilities?.legacy_defaults) return null;
  if (key === 'general' ? packages.some(p => p.trade === 'general') : packages.some(p => servesTrade(p, trade))) return null;
  if (packages.some(p => p.id === 'general')) return null;
  return [...packages, { id: 'general', label: tx("General"), trade: 'general', suite_id: null, scope_ownership: 'contractor' }];
}

// The package a condition minted on the canvas is filed in (TakeoffCanvas mintCondition): the package of the trade of
// its type, never the trade on screen because it was on screen. A trade condition goes to its trade's package (General
// when the project gains one for it, packagesServingTrade); a Flooring condition (no trade: the Add condition dialog's
// Flooring kind, a flooring tag) to the project's Flooring package, the active one when it is a Flooring package itself,
// else General. Trades tester 2026-12-16: F-1, a Flooring area drawn with the picker on Paint, was filed in Paint's
// package, which cannot supply flooring: "Who supplies this is not set", no price box, left out of the bid.
// `generic`: the condition's input after conditionInput (null for a Flooring condition). '' on a legacy project.
// An input that names its package keeps it only when that package is the trade's own (a doors count booked to the active
// Doors package, a condition made "like" one in a second Flooring package): the Add condition dialog sent the active
// package's id with every "Another trade…" pick, and G-1 (General) landed in Doors (coordinator check of 16d16de23).
const ownsTrade = (package_, trade) => (tradeKey(trade) === 'general' ? package_.trade === 'general'
  : package_.trade !== 'general' && servesTrade(package_, trade));
export function newConditionPackageId(capabilities, generic = null) {
  const fallback = conditionDefaults(capabilities).work_package_id || '';
  if (!fallback) return '';
  const trade = generic?.trade || 'flooring';
  const named = generic?.work_package_id && (capabilities.work_packages || []).find(p => p.id === generic.work_package_id);
  if (named && ownsTrade(named, trade)) return named.id;
  if (generic?.trade && packagesServingTrade(capabilities, trade)) return 'general';
  const active = activePackage(capabilities);
  if (tradeKey(trade) !== 'general' && active && active.trade !== 'general' && servesTrade(active, trade)) return active.id;
  return packageForTrade(capabilities, trade);
}

// Exact package scope wins before an explicitly adoptable legacy record.
export function flooringPackageRows(rows, packageId = '', includeLegacy = false) {
  const flooring = (rows || []).filter(row => !row.trade);
  return [...flooring.filter(row => (row.work_package_id || '') === packageId),
    ...(includeLegacy && packageId ? flooring.filter(row => !row.work_package_id) : [])];
}

// The condition picker can explicitly choose an opened suite without changing
// the project's active work package. The marker is UI input, never saved data.
export function conditionInput(capabilities, input) {
  if (input?.suite_id === 'flooring') return null;
  if (input) return input;
  const defaults = conditionDefaults(capabilities);
  return defaults.trade ? { ...defaults, measure_kind: 'area', params: {}, buildup: [] } : null;
}

// A suite's tools on THIS project: any enabled package uses it (or it was opened), as the server decides
// (backend suites.is_available, Multi-Trade 2026-10-18), not only the active package. A General-only project never has
// Flooring, so its canvas and estimate show no flooring tools (live 2026-10-19, tester).
export function suiteOn(capabilities, id) {
  return !!capabilities?.suites?.some((s) => s.id === id && (s.enabled || s.selected || s.opened)
    && !['off', 'unavailable', 'not_selected'].includes(s.state));
}

// ── the trade on one person's canvas ──────────────────────────────────────────────────────────────────────────────
// The trade a canvas shows and books new conditions to is a VIEW choice per person (three-user run 2026-11-01: Sam
// opening M1.01 switched the PROJECT's active package to HVAC, so tester on A121 saw "Conditions · A121 / HVAC", and
// the canvases raced on the package version with silent 409s). It never writes the project; only an explicit change
// to the project's trades (Scope, Manage trades & suites) does. `capabilities` as the canvas reads it: the project's,
// with this person's trade as the active one when it is one of the project's packages.
export function viewCapabilities(capabilities, viewPackageId) {
  if (!capabilities || !viewPackageId || viewPackageId === capabilities.active_work_package_id) return capabilities;
  if (!(capabilities.work_packages || []).some(p => p.id === viewPackageId)) return capabilities;
  return { ...capabilities, active_work_package_id: viewPackageId, project_active_work_package_id: capabilities.active_work_package_id };
}

// The project's own active package, whatever this canvas shows (what a PUT /work-packages keeps).
export function projectActivePackageId(capabilities) {
  return capabilities?.project_active_work_package_id || capabilities?.active_work_package_id;
}

// The package of the trade a sheet's discipline plainly names ("electrical" for E/EP sheets), else null.
/** The discipline a sheet's canvas follows: its number's letters (E/EP, P, M, FP …), else a roof plan's title → roofing
 *  (A121 "Roof plan" opened on Flooring, FINAL3 run). "" when neither says. */
export function sheetFollowDiscipline(discipline, title = "") {
  if (discipline) return discipline;
  return /\broof\b/i.test(String(title || "")) ? "roofing" : "";
}

export function sheetTradePackage(packages, discipline) {
  if (!discipline) return null;
  const key = (v) => String(v || '').toLowerCase().replace(/[^a-z]+/g, '');
  return (packages || []).find(p => p.trade !== 'general' && [p.trade, p.label, p.suite_id].some(v => v && key(v) === discipline)) || null;
}

// Where a person's own pick is remembered (this browser): per project, per person.
export const viewTradeKey = (projectId, userId) => `otp-canvas-trade:${projectId || ''}:${userId || ''}`;

// A trade typed under "+ Add trade" is the catalog trade it names (its id, label or an alias, the way backend
// trade_catalog.find reads it): "Concrete", "flatwork" or "rebar" is the Concrete package, not a package of its own
// (concrete trade check 2026-11-21: a typed "concrete" kept a lowercase label and an alias made a trade with no volume).
const catalogKey = (text) => String(text ?? "").toLowerCase().replace(/&/g, " and ").replace(/[_/-]/g, " ").split(/\s+/).filter(Boolean).join(" ");
export function typedTradeChoice(text, catalog, choices) {
  const key = catalogKey(text);
  if (!key) return null;
  const known = (catalog || []).find((t) => [t.id, t.trade, t.package, t.label, ...(t.aliases || [])].some((n) => catalogKey(n) === key));
  return known ? (choices || []).find((c) => c.id === known.package) || null : null;
}
