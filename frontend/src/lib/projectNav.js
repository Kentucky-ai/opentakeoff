// Project page navigation, as pure decisions the page and its node test share
// (scripts/test_project_nav.mjs): which stage a visit lands on, the checklist, where an old hash
// leads, and how the scope list presents a project that has no finish schedule.
// No React, no fetches.
import { tx } from "../i18n/index.js";

// The set index (redesign v2 §4, 2026-10-31): the project reads like a drawing index — five numbered stages in the order
// a bid is built, then three utilities below a rule. It replaced the flat tab row (Home · Docs · Scope · Estimate ·
// Decisions · Purchasing · Bid & proposal · More). Every hash the page ever linked still opens where that content lives
// now (LEGACY_HASHES): bookmarks, alert emails, the tour, the readiness gate's fix links and the backend's workflow hrefs.
// A hash is `#stage` or `#stage/section` (e.g. `#questions/rfis`, `#estimate/placeholder`, `#proposal/send`).
export const STAGES = Object.freeze([
  { id: "overview", number: "00", label: tx("Overview"), purpose: "Where the bid stands, what changed, and the next thing to do." },
  { id: "documents", number: "01", label: tx("Documents"), purpose: "The plan set by discipline, addenda, specifications and other files." },
  { id: "takeoff", number: "02", label: tx("Takeoff"), purpose: "Measure on the canvas; the scope and its quantities, by trade." },
  { id: "estimate", number: "03", label: tx("Estimate"), purpose: "Price every line, review it, and set the markups." },
  { id: "proposal", number: "04", label: tx("Proposal"), purpose: "What the client reads, the readiness check, sending and tracking." },
]);
export const UTILITIES = Object.freeze([
  { id: "questions", label: tx("Questions"), purpose: "Calls the documents leave open, RFIs to the GC, and the answers that change lines." },
  { id: "purchasing", label: tx("Purchasing"), purpose: "Vendor quotes before the bid; purchase orders, buyout and change orders after award." },
  { id: "settings", label: tx("Settings"), purpose: "Trades in this bid, the team, this project's markups, and the project record." },
]);
export const STAGE_IDS = Object.freeze([...STAGES, ...UTILITIES].map((s) => s.id));
export const stageMeta = (id) => [...STAGES, ...UTILITIES].find((s) => s.id === id) || null;
// "#canvas" is the takeoff canvas itself (its own full-screen route), never a panel.
export const CANVAS_TAB = "canvas";
// The old tab row's hashes → [stage, section]. "#takeoff" used to mean the canvas; it is now the Takeoff stage, whose
// first action opens the canvas.
export const LEGACY_HASHES = Object.freeze({
  home: ["overview"], overview: ["overview"], walkthrough: ["overview"], sitewalk: ["overview"], compliance: ["overview"],
  activity: ["overview", "activity"], comments: ["overview", "comments"], qa: ["overview", "qa"],
  docs: ["documents"], addenda: ["documents", "addenda"], specs: ["documents", "specs"],
  scope: ["takeoff", "scope"], materials: ["takeoff", "materials"], schedule: ["takeoff", "scope"],
  "estimate-review": ["estimate", "review"],
  decisions: ["questions"], rfis: ["questions", "rfis"],
  rfq: ["purchasing", "rfq"], changes: ["purchasing", "changes"],
  bid: ["proposal"], "bid-build": ["proposal", "compose"], "bid-preview": ["proposal", "compose"], "bid-send": ["proposal", "send"],
  audit: ["proposal", "track"], exports: ["proposal", "track"], versions: ["proposal", "track"],
  team: ["settings", "team"], trades: ["settings", "trades"],
});
// the old names of the stages (older callers)
export const RENAMED_TABS = Object.freeze(Object.fromEntries(Object.entries(LEGACY_HASHES).map(([k, [stage]]) => [k, stage])));
export const PRIMARY_TABS = STAGES.map((s) => s.id);
export const MORE_TABS = UTILITIES.map((s) => s.id);
export const HASH_TABS = [...STAGE_IDS, CANVAS_TAB];

/** "#questions/rfis" → { stage: "questions", section: "rfis" }; "#rfis" → the same; "#canvas" → { stage: "canvas" }; unknown → null. */
export function stageFromHash(hash) {
  let h = String(hash || "").replace(/^#/, "");
  try { h = decodeURIComponent(h); } catch { /* keep it as typed */ }
  if (!h) return null;
  const [head, ...rest] = h.split("/");
  if (head === CANVAS_TAB) return { stage: CANVAS_TAB, section: "" };
  if (STAGE_IDS.includes(head)) return { stage: head, section: rest.join("/") };
  const legacy = LEGACY_HASHES[head];
  if (legacy) return { stage: legacy[0], section: rest.length ? rest.join("/") : legacy[1] || "" };
  return null;
}
/** The stage a hash opens (null when it names none). */
export function tabFromHash(hash) {
  return stageFromHash(hash)?.stage ?? null;
}
export const stageHash = (stage, section = "") => `#${stage}${section ? `/${section}` : ""}`;

// Something on this project has been measured: a scope row with a quantity, or an
// estimate line. Reading alone (scope rows without quantities) is not a takeoff.
export function hasMeasuredWork(model) {
  if (!model) return false;
  if ((model.estimate_lines || []).length) return true;
  return (model.scope_items || []).some((si) => !si.excluded
    && ["area_sf", "perimeter_lf", "wall_sf", "count"].some((k) => Number(si.measure?.[k]) > 0));
}

// The stage a visit opens on: a hash wins (deep links, the canvas's way back); otherwise Overview, the project's front
// page with its checklist.
export function landingTab({ hash } = {}) {
  const t = tabFromHash(hash);
  return t && t !== CANVAS_TAB ? t : "overview";
}

// Home's checklist: the steps of a bid, each read from the project's own data (never ticked by hand), with the tab
// that does it. `next` is the first step not done. Purchase orders join the list once the job is won.
// workflow: GET /estimating-workflow's steps; orders: GET /purchase-orders' orders; indexReady: the plan index is read.
const SENT_STATUSES = ["submitted", "won", "lost"];
const PO_SENT = ["sent", "acknowledged", "partially_received", "received"];
// takeoff: lib/estimateReviewQueue.takeoffStep for the canvas — when given, "Take off the quantities" is done only
// when nothing waits as a suggestion and every condition has a kept quantity, and its detail says what is left
// ("74 suggestions to review on 2 sheets", with a link to review them). Audit #29: the step read Done while 74
// suggestions were unkept.
export function homeChecklist({ project = {}, model = null, docs = 0, indexReady = false, workflow = [], orders = [], takeoff = null } = {}) {
  const scope = (model?.scope_items || []).filter((si) => !si.excluded);
  const priced = !!(workflow || []).find((st) => st.id === "pricing")?.done;
  const measured = hasMeasuredWork(model);
  const steps = [
    { id: "docs", label: tx("Upload the plans and specs"), done: docs > 0, tab: "documents" },
    { id: "read", label: tx("Read the plan set"), detail: tx("Every page indexed: sheets, scales, schedules"), done: docs > 0 && !!indexReady, tab: "documents" },
    { id: "scope", label: tx("Review the scope"), detail: tx("What you bid, from the documents and your trades"), done: scope.length > 0 && scope.every((si) => si.reviewed), tab: "takeoff", section: "scope" },
    { id: "takeoff", label: tx("Take off the quantities"), done: takeoff ? measured && takeoff.done : measured, tab: "takeoff",
      ...(takeoff && !takeoff.done ? { detail: takeoff.detail, href: takeoff.href || "" } : {}) },
    { id: "price", label: tx("Price the estimate"), done: priced, tab: "estimate" },
    { id: "rfq", label: tx("Send RFQs to vendors"), detail: tx("Quotes that come back become prices"), done: (project.rfq_sent || []).length > 0, tab: "purchasing", section: "rfq" },
    { id: "proposal", label: tx("Send the proposal to the GC"), done: (project.proposal_sent || []).length > 0, tab: "proposal", section: "send" },
    { id: "submitted", label: tx("Record the bid as submitted"), done: SENT_STATUSES.includes(project.status), tab: "proposal", section: "send" },
  ];
  if (project.status === "won") steps.push({ id: "po", label: tx("Send purchase orders"), done: (orders || []).some((o) => PO_SENT.includes(o.status)), tab: "purchasing", section: "orders" });
  const next = steps.find((st) => !st.done) || null;
  return { steps, next, done: steps.filter((st) => st.done).length, total: steps.length };
}

// RFIs are a person's (2026-10-21): an engine's question is a Decision. An engine RFI written before then that
// nobody sent or answered is an old suggestion: listed apart, never counted (backend model.rfi_suggested).
const AUTO_RFI_SOURCES = new Set(["missing_spec", "conflict", "risk", "verification", "reconciliation"]);
export function rfiSuggested(r) {
  return AUTO_RFI_SOURCES.has(r?.source || "") && !r.sent_at && !r.drafted_at && r.status !== "resolved" && !r.answer;
}
export function personRfis(model) {
  return (model?.rfis || []).filter((r) => !rfiSuggested(r));
}
// Where an RFI stands: answered, sent, a draft waiting in the person's mailbox, or a draft here. A draft resolved with no
// answer and never sent is closed, not answered (retest W12b: it read ANSWERED beside the question's "Carrying: Included"):
// nobody was asked, so nobody answered. RFIStatus has no draft-only state to refuse it with, and an RFI mailed from the
// person's own mail app carries no sent_at, so resolving stays allowed; it only invents no answer.
export function rfiStage(r) {
  if (r.status === "resolved") return r.sent_at || r.drafted_at || String(r.answer || "").trim() ? "answered" : "closed";
  if (r.sent_at) return "sent";
  if (r.drafted_at) return "drafted";
  return "draft";
}

// What a question sent as an RFI says about it (components/CanvasQuestionsPanel.jsx): "out · waiting" only once the RFI
// went to the GC (live test r30, item 13a: it said so while the RFI was still a draft). `stage`: the question's
// rfi_stage from GET /questions (answered | closed | sent | drafted | draft).
export function questionRfiLabel(stage) {
  if (stage === "sent") return tx("RFI out · waiting");
  if (stage === "answered") return tx("RFI answered");
  if (stage === "closed") return tx("RFI closed · never sent");
  if (stage === "drafted") return tx("RFI drafted in your mail · not sent");
  return tx("RFI draft · not sent");
}

// The canvas Questions panel's tab for a question (components/CanvasQuestionsPanel.jsx): Answered once decided; "Sent as
// RFI" only once its RFI went to the GC (sent, or answered back and waiting on the option to pick); a draft here, a draft
// in the person's mailbox or an RFI closed without being sent stays Open (retest W12d: the tab counted drafts).
export function questionPanelTab(q) {
  if (q?.status === "decided") return "answered";
  return q?.rfi_id && (q.rfi_stage === "sent" || q.rfi_stage === "answered") ? "rfi" : "open";
}

// The "More" tab's badge: the open RFIs behind it. Nothing is a blocker, so it never turns red.
export function moreAlerts(model) {
  const rfis = personRfis(model).filter((r) => (r.status || "open") !== "resolved");
  return { count: rfis.length, alert: false };
}

// Where a backend step href leads on this page: a tab (and, for the review step, the
// review card on it) or the takeoff canvas.
export function hrefTarget(href) {
  const url = String(href || "");
  const hash = url.includes("#") ? url.slice(url.indexOf("#")) : "";
  if (/\/canvas(\?|#|$)/.test(url)) return { canvas: true, tab: null, anchor: null };
  return { canvas: false, tab: tabFromHash(hash), anchor: hash === "#estimate-review" ? "estimate-review" : null };
}

// Scope check presentation. A cross-reference with no parsed schedule rows has nothing
// to check the canvas against, so it is not a table of "not on schedule" alarms: the
// canvas conditions ARE the scope. Only a real schedule can be missing something.
// Scope the documents named WITHOUT a schedule table (a legend, a finish plan) is
// "documents": still a list to check the canvas against, so it is never called canvas-only.
export function schedulePresentation(crossref) {
  const tags = crossref?.tags || [];
  const scheduled = Number(crossref?.counts?.scheduled) || 0;
  if (!tags.length && !(crossref?.canvas_only || []).length) return { mode: "empty" };
  if (!scheduled) {
    const kind = crossref?.basis?.kind;
    return { mode: kind === "legend" || kind === "documents" ? "documents" : "canvas-only",
      conditions: tags.filter((t) => t.status !== "removed" && t.status !== "other_trade") };
  }
  return { mode: "schedule" };
}

// ── a drawing page in the set's own words ──────────────────────────────────────────────────────────────────────────
// Everywhere in the workspace a source reads as the sheet the estimator knows — "A121 · Roof plan", from the plan-set
// index (GET /plan-index?sheets=true: sheet_id, sheet_no, title) — and only falls back to "file.pdf p.15" when the index
// has not named that page. Sheet keys follow the canvas: page 1 is the bare file name, page n is "file.pdf#n".
export const sheetKeyOf = (file, page) => { const n = Number(page) || 1; return n > 1 ? `${file}#${n}` : String(file || ""); };
const titleWords = (t) => { const s = String(t || "").trim(); return s && s === s.toUpperCase() && /[A-Z]/.test(s) ? s[0] + s.slice(1).toLowerCase() : s; };
/** The index's sheets keyed by sheet key ("file.pdf", "file.pdf#15"): { no, title }. */
export function sheetsByKey(sheets) {
  const m = new Map();
  for (const s of sheets || []) {
    if (!s?.sheet_id) continue;
    const key = String(s.sheet_id).replace(/#1$/, "");
    m.set(key, { no: String(s.sheet_no || "").trim(), title: s.named_from_file ? String(s.title || "").trim() : titleWords(s.title) });   // a file-and-page name stays as the file spells it
  }
  return m;
}
/** "A121 · Roof plan" for a sheet key, else the number or title alone, else "file.pdf p.15" (p.1 for a bare file). */
export function sheetLabelForKey(key, byKey) {
  const k = String(key || "").replace(/#1$/, "");
  const hit = byKey?.get?.(k);
  const named = [hit?.no, hit?.title].filter(Boolean).join(" · ");
  if (named) return named;
  return k.replace(/#(\d+)$/, " p.$1").replace(/^([^#]+\.pdf)$/i, "$1 p.1");
}
/** A scope item's (or estimate line's scope item's) source sheet in words; "" when it names no page. */
export function sourceSheetLabel(si, byKey) {
  const file = String(si?.source_file || "").replace(/\s*\(.*\)\s*$/, "").trim();
  const single = file && !file.includes(",");
  const hit = single ? byKey?.get?.(sheetKeyOf(file, si?.source_page)) : null;
  const no = hit?.no || String(si?.source_sheet || "").trim();
  const named = [no, hit?.title].filter(Boolean).join(" · ");
  if (named) return named;
  if (!file) return "";
  return `${file}${si?.source_page ? ` p.${si.source_page}` : ""}`;
}
/** The file and page behind a source, for a tooltip under the sheet's name ("county-eoc-bidset.pdf, page 15"). */
export function sourceFileLine(si) {
  const file = String(si?.source_file || "").trim();
  return file ? `${file}${si?.source_page ? tx(", page {{source_page}}", { source_page: si.source_page }) : ""}` : "";
}

// The one line above the Scope list that says what it was read from — only what the
// cross-reference proves (backend crossref `basis`). "" for a real schedule table, which
// speaks through its own rows. `schedules` is the plan-set index's count of schedules read (the same number Documents
// shows): with none of them naming this scope's tags the line says so, instead of claiming no schedule was read.
export function scopeBasisLine(basis, { sheets = null, schedules = null } = {}) {
  const pages = (basis?.pages || []).map((k) => sheetLabelForKey(k, sheets));
  const where = pages.length > 3 ? `${pages.slice(0, 3).join(", ")} and ${pages.length - 3} more` : pages.join(", ");
  const n = Number(schedules) || 0;
  const tables = n ? `None of the ${n === 1 ? "schedule" : `${n.toLocaleString("en-US")} schedules`} read from the documents lists these tags` : "No schedule table was read";
  if (basis?.kind === "legend") return tx("Scope read from the legend{{v1}}. {{tables}}, so the canvas is checked against this list.", { v1: where ? ` on ${where}` : "", tables });
  if (basis?.kind === "documents") return tx("Scope read from the documents{{v1}}. {{tables}}, so the canvas is checked against this list.", { v1: where ? ` on ${where}` : "", tables });
  if (basis?.kind === "canvas") return n
    ? tx("{{n2}} {{v1}} read from the documents (see Documents); none of them lists this scope's tags. Your canvas conditions are your scope.", { n2: n.toLocaleString("en-US"), v1: n === 1 ? tx("schedule was") : tx("schedules were") })
    : tx("No schedule or legend was read from the documents. Your canvas conditions are your scope.");
  return "";
}

const fmt = (n) => Number(n).toLocaleString("en-US", { maximumFractionDigits: 1 });
const MEASURE_FROM = { canvas: "from canvas", takeoff: "from takeoff", manual: "typed", extracted: "read from the documents", assumed: "assumed" };

// A scope row's quantity: the scope item's OWN committed measure (what the estimate prices),
// never re-summed from shapes. "" when nothing is measured. Wall SF already rides area_sf
// on a canvas commit, so it is shown only when there is no area.
export function scopeQuantity(si) {
  const m = si?.measure || {};
  const parts = [[m.area_sf, "SF"], [Number(m.area_sf) > 0 ? 0 : m.wall_sf, "SF wall"], [m.perimeter_lf, "LF"], [m.count, "EA"]]
    .filter(([v]) => Number(v) > 0).map(([v, u]) => `${fmt(v)} ${u}`);
  if (!parts.length) return "";
  const from = MEASURE_FROM[m.source];
  return `${parts.join(" · ")}${from ? ` ${from}` : ""}`;
}

// The Quantity cell of a scope row. An item drawn on the canvas whose measure has not reached the estimate says so in
// words a person reads ("Drawn · not sent" read as a mail problem) and offers Bring in (drywall trade test, 2026-11-21).
export function scopeQuantityCell(si, xtag) {
  const qty = scopeQuantity(si);
  const drawn = !qty && Number(xtag?.canvas?.shape_count) > 0;
  return { text: qty || (drawn ? tx("Measured, not in the estimate yet") : "—"), bringIn: drawn, drawn };
}

// The Status a scope row shows. It agrees with the row's document check: a tag no
// document names reads "Canvas only", never "On plans". "Nothing measured" stays the
// item's own status (it IS on the plans). Display only; the stored status is untouched.
export function scopeStatusKey(si, xtag) {
  if (!si?.excluded && xtag?.check === "not_in_documents") return "canvas_only";
  return si?.status || "present";
}

// A scope row's rooms: the document's rooms when it placed the tag, else the rooms the
// canvas commit bucketed this item's shapes into (measure_by), else — when this item is
// the only one on its tag — the labelled rooms its canvas conditions cover.
export function scopeRooms(si, xtag) {
  if (si?.room_ids?.length) return { n: si.room_ids.length, from: "documents" };
  const labelled = new Set((si?.measure_by || []).map((b) => b.room).filter((r) => r && r !== "Unassigned"));
  if (labelled.size) return { n: labelled.size, from: "canvas" };
  const sole = (xtag?.active_item_ids || []).length === 1 && xtag.active_item_ids[0] === si?.id;
  if (sole && xtag?.canvas?.room_count) return { n: xtag.canvas.room_count, from: "canvas" };
  return { n: 0, from: "" };
}

// The last tab per project, for the canvas's "← Project" link and the project list and Bids board, whose rows reopen
// the tab last used (audit #44). Kept in localStorage so it outlives the browser tab; storage can be missing or throw
// (private windows, blocked storage) and the page works without it.
const KEY = (id) => `otp:project-tab:${id}`;
const store = (s) => { try { return s === undefined ? globalThis.localStorage : s; } catch { return null; } };
export function rememberTab(projectId, tab, storage) {
  const stage = tabFromHash(tab);
  if (!projectId || !stage || stage === CANVAS_TAB) return;
  try { store(storage)?.setItem(KEY(projectId), stage); } catch { /* storage blocked */ }
}
export function lastTabHash(projectId, storage) {
  try {
    const tab = tabFromHash(store(storage)?.getItem(KEY(projectId)));
    return tab && tab !== CANVAS_TAB ? `#${tab}` : "";
  } catch { return ""; }
}

// ── canvas first (2026-12-09) ────────────────────────────────────────────────────────────────────────────────────
// A project opens on its canvas. Every other page of the project (Estimate, Proposal, Documents, Questions, Purchasing,
// Settings, Overview's checks and activity, Scope) opens over the canvas on the same route, named by the hash:
// `/projects/<id>/canvas#estimate`, `/projects/<id>/canvas#proposal/send`. No hash is the canvas itself.
// The old project page's addresses (`/projects/<id>`, `/projects/<id>#docs`, `#bid-send`, …) lead to the same places
// (projectAddress below; pages/ProjectWorkspace.jsx redirects them), so emails, notifications, Foreman's steps and
// bookmarks keep working.
export const projectPath = (id, stage = "", section = "") =>
  `/projects/${encodeURIComponent(id)}/canvas${stage && stage !== CANVAS_TAB ? stageHash(stage, section) : ""}`;
/**
 * Where a page open as a sheet closes to (live test r30, item 12): a page asked for from the canvas (Questions, Settings,
 * Proposal from the project menu) opens on the Estimate, where its drawer lives, and closes back to the canvas; one
 * opened from the Estimate, or arriving by address, closes to the Estimate. `prev` is { base, sheet } as last seen
 * (null on the first look), `next` the same now; `origin` is what this returned last time. "canvas" | "estimate" | "".
 */
export function sheetOrigin(origin, prev, next) {
  if (!next?.sheet) return "";
  if (!prev) return "estimate";
  if (prev.sheet) return origin || "estimate";        // one page to another keeps where the first was opened from
  return prev.base === "canvas" ? "canvas" : "estimate";
}
/** What the Estimate's row of tabs asks for when the open page's own tab is pressed again: the page slides away to where it
 *  was opened from (sheetCloseStage), as its close button and Esc do. It went to the Estimate even for a page asked for
 *  from the canvas (retest G11). */
export const CLOSE_SHEET = "close-sheet";
/** The stage a sheet's close goes to ("" is the canvas). */
export const sheetCloseStage = (origin) => (origin === "canvas" ? "" : "estimate");

/** What Esc does on a project page's drawer (the Proposal over the canvas): "close"; "leave-field-and-close" from a
 *  field (its blur saves what was typed, W23: Esc in a field did nothing); null when a field used Esc itself (it
 *  prevented the default) or a drawer, menu or dialog over the page closes first. */
export function sheetEscape({ key, defaultPrevented = false, otherOpen = false, inField = false } = {}) {
  if (key !== "Escape" || defaultPrevented || otherOpen) return null;
  return inField ? "leave-field-and-close" : "close";
}
/** The page of the project a hash names, or null for the canvas. */
export function panelFromHash(hash) {
  const t = stageFromHash(hash);
  return t && t.stage !== CANVAS_TAB ? t : null;
}
/** Where an address of the old project page lives now: { pathname, search, hash }. `#canvas` and no hash are the canvas. */
export function projectAddress(id, { search = "", hash = "" } = {}) {
  const t = stageFromHash(hash);
  // a hash the project never used (an in-page anchor) is kept as typed
  const next = !hash || t?.stage === CANVAS_TAB ? "" : t ? stageHash(t.stage, t.section) : hash;
  return { pathname: `/projects/${encodeURIComponent(id)}/canvas`, search, hash: next };
}
