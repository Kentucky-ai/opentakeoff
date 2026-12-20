// The project workspace's decisions (redesign v2 §4, 2026-10-31) — pure, no React, no fetches, so
// scripts/test_project_workspace.mjs pins them: the readiness checklist the title block counts and the drawer steps
// through, each stage's status mark, the bid-due countdown, the bid total as the title block shows it (a placeholder
// total never reads as a bid), plan-vs-project address conflicts, the estimate lines an answered question flags, a
// question's stage, the plan set by discipline, and the estimate grid's line state and grouping.
//
// Every check reads the project's own data; nothing ticks by hand. The server's client-document gate
// (backend/bid_gate.py, GET /client-readiness) decides what BLOCKS a client document; this module only arranges it into
// the ten checks the spec names, and keeps any other gate item as its own row so nothing the server reports is hidden.

import { statusOf } from "./projectStatus.js";
import { tx } from "../i18n/index.js";
import { namesRecord } from "./addendaAck.js";
import { amountGaps, amountGapWords, lineNeedsQty } from "./estimateGrid.js";
import { rfiStage } from "./projectNav.js";

const SENT = ["submitted", "won", "lost"];
const norm = (s) => String(s || "").toUpperCase().replace(/[\s\-._]+/g, "");
const pl = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

// ── bid due ─────────────────────────────────────────────────────────────────────────────────────────────────────────
/** "2026-11-20" → { days, text: "in 20 days" | "tomorrow" | "today" | "2 days ago", tone: "" | "needs" | "error" }. */
export function countdown(dueISO, today = new Date()) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(dueISO || ""));
  if (!m) return null;
  const due = Date.UTC(+m[1], +m[2] - 1, +m[3]);
  const now = Date.UTC(today.getFullYear(), today.getMonth(), today.getDate());
  const days = Math.round((due - now) / 86400000);
  const text = days === 0 ? "today" : days === 1 ? "tomorrow" : days === -1 ? "yesterday" : days > 0 ? tx("in {{days}} days", { days }) : tx("{{v1}} days ago", { v1: -days });
  return { days, text, tone: days < 0 ? "error" : days <= 3 ? "needs" : "" };
}

// ── the bid total, honestly ─────────────────────────────────────────────────────────────────────────────────────────
/**
 * What the title block's Bid total cell says. A total that still carries $1 placeholders or unpriced lines is not a
 * bid: it reads "Not priced" with the draft figure as a quiet note, everywhere the workspace shows the total.
 * → { priced: bool, total: number|null, placeholders, unpriced, state: "none" | "draft" | "priced" }
 */
export function bidTotalState(pricing) {
  if (!pricing?.totals) return { priced: false, total: null, placeholders: 0, unpriced: 0, noPrice: 0, noQty: 0, noOwner: 0, state: "none" };
  const lines = pricing.lines || [];
  const placeholders = (pricing.placeholder_lines || lines.filter((l) => l.matched_by === "stub")).length;
  // a line without an amount, split by why (lib/estimateGrid.js lineAmountGap, the Estimate's own split); `unpriced` is both
  // `noOwner`: left out of the bid because who supplies it is not set — no price either (trades tester 2026-12-16)
  const { noPrice, noQty, noOwner } = amountGaps(lines);
  const unpriced = noPrice + noQty;
  const total = Number(pricing.totals.bid_total) || 0;
  const clean = !placeholders && !unpriced && !noOwner && total > 0;
  return { priced: clean, total, placeholders, unpriced, noPrice, noQty, noOwner, state: clean ? "priced" : "draft" };
}

// ── address conflicts between the plans and the project ────────────────────────────────────────────────────────────
const STATE_RE = /\b(A[KLRZ]|C[AOT]|D[CE]|FL|GA|HI|I[ADLN]|K[SY]|LA|M[ADEINOST]|N[CDEHJMVY]|O[HKR]|PA|RI|S[CD]|T[NX]|UT|V[AT]|W[AIVY])\b(?:\s+\d{5})?\s*$/;
const stateOf = (s) => (STATE_RE.exec(String(s || "").toUpperCase().replace(/[.,]/g, " ").replace(/\s+/g, " ").trim()) || [])[1] || "";
/**
 * The plans' title-block address against what the project says (its jobsite address, else its market "City, ST").
 * A different state is a conflict worth stopping for. → null | { plans, project, sheet, message }
 */
// a street address as the server keys an office (title_block._street_key): letters and digits, upper case
const streetKey = (s) => String(s || "").toUpperCase().replace(/[^A-Z0-9]/g, "");
/**
 * The address the plans state, as a jobsite: never one of the offices the plans print (the server's
 * title_block.office_addresses, sent as `offices`: the architect's, an engineer's), and with `sure`, only a read under the
 * project's own label or project block (`strong`), the one the proposal prints. An unlabeled cover address is as often
 * the architect's office in the title block: Compose offered "The plans state 3765 S Higuera St…" one click from the
 * Jobsite field (retest 2026-12-16, item 4). → the found row, or null.
 */
export function plansJobsite(fromPlans, { sure = false } = {}) {
  const hit = fromPlans?.found?.address;
  if (!hit?.value || (sure && !hit.strong)) return null;
  const key = streetKey(hit.value);
  return (fromPlans?.offices || []).some((o) => o && key.startsWith(String(o))) ? null : hit;
}

export function addressConflict(project, fromPlans) {
  const plans = plansJobsite(fromPlans)?.value || "";
  if (!plans) return null;
  const mine = project?.address || project?.market || "";
  const a = stateOf(plans), b = stateOf(mine);
  if (!a || !b || a === b) return null;
  return { plans, project: mine, sheet: fromPlans.found.address.sheet || "", field: project?.address ? "address" : "market",
    message: tx("The plans put the job in {{a}} ({{plans}}); this project says {{b}} ({{mine}}). Check which is right before the proposal goes out.", { a, plans, b, mine }) };
}

// ── questions ───────────────────────────────────────────────────────────────────────────────────────────────────────
/** Open → Sent → Answered → Resolved. Sent: it went to the GC as an RFI; Resolved: answered and every line it touches
 *  was reviewed after the answer (or its RFI was resolved). */
export function questionStage(q, { rfis = [], lines = [] } = {}) {
  const rfi = q?.rfi_id ? rfis.find((r) => r.id === q.rfi_id) : null;
  if (q?.status === "decided") {
    const flagged = linesForQuestion(q, lines).some((l) => lineNeedsAnswerReview(l, q));
    return flagged ? "answered" : "resolved";
  }
  // an RFI closed without being sent or answered (rfiStage "closed") answered nothing: the question stays open (W12b)
  if (rfi?.status === "resolved") return rfiStage(rfi) === "answered" ? "answered" : "open";
  // Sent only once it went to the GC: a draft saved in the person's mailbox is not sent yet (W12d)
  if (rfi?.sent_at) return "sent";
  return "open";
}
/** The questions waiting on an answer and how many there are in all, ONE count for every place that says it: the project
 *  panel's Questions row, the readiness check, the workspace stage and the canvas's Questions button (live test
 *  2026-12-15, item 35b: the chip said 1 beside a list of 12; one place counted status "open", another "not decided"). */
export function questionCounts(questions = []) {
  const list = questions || [];
  return { open: list.filter((q) => q && q.status !== "decided").length, total: list.length };
}

export const QUESTION_STAGES = Object.freeze([["open", "Open"], ["sent", "Sent"], ["answered", "Answered"], ["resolved", "Resolved"]]);

/** The estimate lines a question touches: the finish tags (conditions) it relates to. */
export function linesForQuestion(q, lines = []) {
  const tags = new Set((q?.relates_to?.finish_tags || []).map(norm).filter(Boolean));
  if (!tags.size) return [];
  return lines.filter((l) => tags.has(norm(l.finish_tag)));
}
// a line still owes a look after the answer: never reviewed, or reviewed before it was answered
function lineNeedsAnswerReview(line, q) {
  if (!line?.review?.current) return true;
  const at = String(line.review.at || ""), answered = String(q.answered_at || "");
  return !!answered && (!at || at < answered);
}
/**
 * Lines an ANSWERED question flags for review: Map(lineId → [{ id, title, answer }]). The flag clears once the line is
 * reviewed after the answer.
 */
export function questionLineFlags(questions = [], lines = []) {
  const out = new Map();
  for (const q of questions || []) {
    if (q?.status !== "decided") continue;
    const answer = (q.options || []).find((o) => o.key === q.choice)?.label || q.choice || "";
    for (const l of linesForQuestion(q, lines)) {
      if (!lineNeedsAnswerReview(l, q)) continue;
      if (!out.has(l.id)) out.set(l.id, []);
      out.get(l.id).push({ id: q.id, title: q.title, answer });
    }
  }
  return out;
}

// ── estimate lines ──────────────────────────────────────────────────────────────────────────────────────────────────
/**
 * A line's review state: "reviewed" (marked and nothing moved since), "needs" (changed since review, a problem to fix,
 * or an answered question touches it), or "draft" (not looked at yet). `attention` is lib/estimateGrid lineStatus's.
 */
export function lineState(row, { attention = false, flagged = false } = {}) {
  // a line with no amount yet (no quantity or no price) is never "reviewed": there is nothing priced to review
  // (a priced line at quantity 0 has $0.00, not an amount: lib/estimateGrid.js lineNeedsQty, R6)
  const empty = !!row && "extended" in row && (row.extended == null || lineNeedsQty(row)) && !row.by_others && !row.by_owner;
  if (row?.review?.current && !flagged && !empty) return "reviewed";
  if (empty && row?.review?.current) return "needs";
  if (flagged || attention || (row?.review && !row.review.current)) return "needs";
  return "draft";
}

/** The trade a line belongs to, in words. */
export const lineTrade = (row) => row.package_label || (row.trade ? row.trade[0].toUpperCase() + row.trade.slice(1) : "") || tx("Project costs");

/**
 * Group estimate rows: by "trade" (default), "code" (cost code), "area" (the rooms its scope item covers), "sheet"
 * (where its scope item was read) or "condition" (finish tag). scopeById: Map(scope item id → scope item).
 * Each group: { key, label, rows }. Groups keep first-seen order, so the grid does not reshuffle while editing.
 */
export function groupRows(rows = [], by = "trade", { scopeById = new Map(), codeLabel = (c) => c, sheetLabel = null } = {}) {
  const keyOf = (r) => {
    const si = scopeById.get(r.scope_item_ref);
    if (by === "code") return r.cost_code ? codeLabel(r.cost_code) : tx("No cost code");
    if (by === "condition") return r.finish_tag || (r.addon ? tx("Add-ons") : tx("Project costs"));
    // `sheetLabel(si)` names the sheet as the set does ("A121 · Roof plan", lib/projectNav.js sourceSheetLabel)
    if (by === "sheet") return (si && sheetLabel?.(si)) || si?.source_sheet || (si?.source_file ? `${si.source_file}${si.source_page ? ` p.${si.source_page}` : ""}` : tx("No sheet"));
    if (by === "area") {
      const rooms = [...new Set((si?.measure_by || []).map((b) => b.room).filter((x) => x && x !== "Unassigned"))];
      return rooms.length === 1 ? rooms[0] : rooms.length > 1 ? `${rooms.length} areas` : tx("Whole job");
    }
    return lineTrade(r);
  };
  const groups = new Map();
  for (const r of rows) {
    const key = keyOf(r);
    if (!groups.has(key)) groups.set(key, { key, label: key, rows: [] });
    groups.get(key).rows.push(r);
  }
  return [...groups.values()];
}

// ── the plan set by discipline ─────────────────────────────────────────────────────────────────────────────────────
const DISCIPLINES = [
  ["G", "General"], ["H", "Hazardous materials"], ["V", "Survey"], ["B", "Geotechnical"], ["C", "Civil"], ["L", "Landscape"],
  ["S", "Structural"], ["A", "Architectural"], ["I", "Interiors"], ["Q", "Equipment"], ["F", "Fire protection"], ["P", "Plumbing"],
  ["D", "Process"], ["M", "Mechanical"], ["E", "Electrical"], ["W", "Distributed energy"], ["T", "Telecommunications"],
  ["R", "Resource"], ["X", "Other disciplines"], ["Z", "Contractor / shop drawings"], ["O", "Operations"],
];
const DISC = new Map(DISCIPLINES);
const ORDER = new Map(DISCIPLINES.map(([k], i) => [k, i]));
/** "A-101" → "Architectural", "FP1.1" → "Fire protection", "" → "Unnumbered". (US National CAD Standard letters.)
 *  The sheet title settles prefixes the letters alone misfile (e2e round 4): ESC / EC sheets are civil erosion and
 *  sediment control, not Electrical; an R sheet titled as a roof plan is the roof (Architectural), not "Resource".
 *  Mirrors backend project_record/sheets.py parse_number. */
export function disciplineOf(sheetNo, title = "") {
  const s = String(sheetNo || "").toUpperCase().trim();
  const t = String(title || "").toUpperCase();
  if (!s) return "Unnumbered";
  // Title 24 energy-compliance sheets (T24-1, T-24.2): energy forms, not telecommunications (a telecom number's second
  // character is its sheet-type digit: T-101, T1.01, TN-001)
  if (/^T[-. ]?24(?![0-9])/.test(s)) return "General";
  if (/^(ESC|EC)(?![A-Z])/.test(s) || (/^E/.test(s) && /\b(EROSION|SEDIMENT|SWPPP|STORM\s*WATER POLLUTION)\b/.test(t))) return "Civil";
  if (/^FP/.test(s)) return tx("Fire protection");
  if (/^(FA)/.test(s)) return tx("Fire alarm");
  if (/^(ID)/.test(s)) return "Interiors";
  if (/^(EL|LT)/.test(s)) return "Electrical";
  if (/^R(?![A-Z])/.test(s) && /\bROOF/.test(t)) return "Architectural";
  const k = s[0];
  return DISC.get(k) || "Other";
}
/** How many sheets the Plan set shows: every page of the current issue (a revised-away sheet is kept, not listed). */
export const currentSheetCount = (sheets = []) => (sheets || []).filter((sh) => sh && !sh.superseded_by).length;
/** The number and title a sheet is filed by. A sheet a person renamed shows their name with no number, and its row keeps
 *  the number and title it showed before as sheet_no_before_name / title_before_name (backend/sheet_names.py
 *  apply_to_rows), so it stays in its discipline: the name is a label, not the title the title rules read (an R sheet
 *  titled ROOF PLAN stays Architectural). A sheet that keeps its number ("Add a title") is filed by the title given. */
const fileNumber = (sh) => sh?.sheet_no || sh?.sheet_no_before_name || "";
const fileTitle = (sh) => (sh?.sheet_no ? sh.title : sh?.title_before_name ?? sh?.title) || "";
/** Sheets (plan index rows) grouped by discipline in drawing-set order, sheets in number order within each. */
export function sheetsByDiscipline(sheets = []) {
  const groups = new Map();
  for (const sh of sheets || []) {
    if (sh?.superseded_by) continue;
    const d = disciplineOf(fileNumber(sh), fileTitle(sh));
    if (!groups.has(d)) groups.set(d, []);
    groups.get(d).push(sh);
  }
  const rank = (d) => {
    const hit = DISCIPLINES.find(([, name]) => name === d);
    return hit ? ORDER.get(hit[0]) : d === tx("Fire protection") || d === tx("Fire alarm") ? ORDER.get("F") : d === "Unnumbered" ? 99 : 90;
  };
  // unnumbered sheets keep their file together: by file, then page (they were interleaved "big p.1, other p.1, big p.2…",
  // trade check 2026-11-21)
  const cmp = (a, b) => fileNumber(a).localeCompare(fileNumber(b), undefined, { numeric: true })
    || String(a.file || "").localeCompare(String(b.file || ""), undefined, { numeric: true }) || (a.page || 0) - (b.page || 0);
  return [...groups.entries()].map(([name, list]) => ({ name, sheets: list.sort(cmp) })).sort((a, b) => rank(a.name) - rank(b.name));
}

// ── readiness: the checks before a client bid ───────────────────────────────────────────────────────────────────────
// The gate keys each check absorbs (bid_gate / readiness / proposal_export issue keys).
const ABSORBS = {
  quantities: ["estimate", "scope", "quantities", "unmeasured", "takeoff_committed"],
  priced: ["placeholder_prices", "unpriced", "responsibility", "no_buildup", "pricing_stub", "price_tbd", "zero_priced", "measured_zero", "included_at_zero"],
  sample: ["sample_prices"],
  suggestions: ["pending_suggestions"],
  questions: ["partial", "rfis_open"],
  addenda: ["addenda_unacknowledged", "addenda_numbering"],
  markups: ["margin"],
  contact: ["gc_contact"],
  header: ["header_fields"],
};
// Checks that pass with nothing to judge while the estimate has no lines ("No sample prices" with no prices, "Markups set"
// with nothing to mark up): until the first line they are NOT YET APPLICABLE — shown, never counted in done or total.
// (e2e round 3: an empty project read "6 of 10 done".) A vacuous check that fails (an unacknowledged addendum, an open
// question) is a real open item and stays counted.
const VACUOUS = new Set(["sample", "suggestions", "questions", "addenda", "markups", "terms"]);
// the proposal header fields (backend bid_gate.HEADER_FIELDS), for the check before the server's gate has answered
const HEADER_FIELDS = [["gc", "General contractor"], ["gc_email", "GC email"], ["address", "Jobsite address"], ["architect", "Architect"],
  ["building_owner", "Building owner"], ["plan_date", "Date of the plans"]];
const ABSORBED = new Map(Object.entries(ABSORBS).flatMap(([id, keys]) => keys.map((k) => [k, id])));
// where a gate item is fixed, as a workspace target
function gateTarget(item) {
  const fix = item?.fix || {};
  // the proposal header's blank fields are typed in Compose › Project, on the first blank one
  if (item?.key === "header_fields") {
    const first = (item.fields || []).find((f) => HEADER_FIELD_ID[f]);
    return { stage: "proposal", section: first === "gc" || first === "gc_email" ? "compose/recipient" : "compose/project", ...(first ? { focus: HEADER_FIELD_ID[first] } : {}) };
  }
  // a priced condition no item names (owner, W10 d: it blocks the client copy) is named on its estimate line: the line's
  // inspector opens on "Description on the proposal" (EstimateWorkbench, #estimate/line/<id>)
  if (item?.key === "unnamed_scope" && item.lines?.[0]?.id) return { stage: "estimate", section: `line/${item.lines[0].id}`, focus: "eg-line-description" };
  // the possible double counts open the canvas in review mode; the QA queue is on the Overview
  if (fix.route === "canvas" && fix.anchor === "overlaps") return { canvas: true, review: "overlaps", stage: "takeoff" };
  if (fix.anchor === "qa") return { stage: "overview", section: "qa" };
  if (fix.route === "canvas") return { canvas: true, stage: "takeoff" };
  if (fix.route === "library") return { href: "/library" };
  if (fix.anchor === "estimate-review") return { stage: "proposal", section: "send/review" };   // the AI review and sign-off live on Send
  const stage = { scope: "takeoff", bid: "proposal", rfis: "questions", docs: "documents", audit: "proposal" }[fix.tab] || fix.tab || "estimate";
  return { stage, section: fix.tab === "rfis" ? "rfis" : fix.tab === "bid" ? "compose" : "" };
}

/**
 * Whether the readiness figures and the Overview's tiles are still waiting on a source they read. While true the
 * page shows a calm loading state and no figure at all (three-user run 2026-11-01: "READY TO SEND 6 of 12 · 1
 * blocking", "ESTIMATE No lines yet" and "QUESTIONS None open" for 6–15 s while 30 lines and 10 questions existed,
 * then "5 of 13 · 3 blocking"). A source that failed counts as arrived — its check says so — so nothing waits forever.
 *   modelKnown: the estimate model has loaded (or the project has none); questionsKnown: the question list has loaded;
 *   gate/gateError: the client-readiness check; pricing/priceError: the priced estimate (needed once there are lines).
 */
export function figuresPending({ modelKnown = false, model = null, questionsKnown = false, gate = null, gateError = "", pricing = null, priceError = "" } = {}) {
  if (!modelKnown) return true;
  if (!gate && !gateError) return true;
  if (model && !questionsKnown) return true;
  if (model?.estimate_lines?.length && !pricing && !priceError) return true;
  return false;
}

/**
 * The readiness checklist: the ten checks of redesign v2 §4, plus the AI suggestions and the proposal header, then any
 * other open gate item as its own row. The twelve are always there, whatever the gate says: a check's STATE changes,
 * never its existence (e2e round 3: the total read 10 → 11 as the plans were read and 11 → 10 once the header was
 * filled, because the header was a gate row that came and went). A check that passes vacuously while the estimate has no
 * lines is `na` (not yet applicable): listed, never counted (readinessSummary).
 * Each: { id, label, done, na?, blocking, count?, detail, target: { stage, section?, canvas?, href? }, gate?: [keys] }
 *   project, model, pricing (priced estimate), gate (client-readiness), questions (list), addenda (recorded addenda
 *   list), settings (company settings).
 */
/** One spelling per trade for matching work to a package: "Doors & windows", "doors_windows", "doors" -> "doors". */
const TRADE_SYNONYMS = { doorswindows: "doors", doorsandwindows: "doors", doorsframes: "doors", doorsframeshardware: "doors",
  doorshardware: "doors", openings: "doors", windowsdoors: "doors", drywallframing: "drywall", framingdrywall: "drywall",
  painting: "paint", flooring: "floors", floor: "floors", roofing: "roof", electric: "electrical", hvac: "mechanical" };
export function tradeKey(t) {
  const k = String(t || "").toLowerCase().replace(/&/g, "and").replace(/[^a-z]/g, "");
  return TRADE_SYNONYMS[k] || k;
}

/** The gate's offer to leave its unpriced lines out of the client copy as work by others: { kind, keys, count } | null. */
export function leaveOutOffer(items = [], key = "unpriced", kind = "leave_out_unpriced") {
  const a = (items || []).find((g) => g?.key === key && g.action?.kind === kind)?.action;
  const keys = Array.isArray(a?.keys) ? a.keys.filter((k) => typeof k === "string" && k) : [];
  return keys.length ? { kind, keys, count: keys.length } : null;
}
/** The lines the bid already leaves out as work by others (the gate's `left_out`): { keys, items } | null. */
export function leftOutLines(gate) {
  const keys = Array.isArray(gate?.left_out?.keys) ? gate.left_out.keys.filter((k) => typeof k === "string" && k) : [];
  return keys.length ? { keys, items: Array.isArray(gate.left_out.items) ? gate.left_out.items.map(String) : [] } : null;
}
/** The one edit that leaves `keys` out of the bid as work by others (`out` true) or puts them back (false): the Undo of
 *  the click is the same edit with false, so a line returns exactly as it was. */
export function leaveOutEdit(keys = [], out = true) {
  return { target: "lines_by_others", fields: { keys: Object.fromEntries((keys || []).map((k) => [k, !!out])) } };
}

export function readinessChecks({ project = {}, model = null, pricing = null, gate = null, questions = [], addenda = [], settings = null } = {}) {
  const lines = pricing?.lines || [];
  const gateItems = [...(gate?.blockers || []), ...(gate?.warnings || [])];
  const gateFor = (id) => gateItems.filter((g) => ABSORBED.get(g.key) === id);
  const blockedBy = (id) => gateFor(id).some((g) => g.severity === "block");
  const total = bidTotalState(pricing);
  const scope = (model?.scope_items || []).filter((si) => !si.excluded);
  const trades = (project.work_packages || []).filter((p) => p.trade !== "general" && p.id !== "general");
  // a package matches its work by id, else by trade under one spelling (demo 2026-11-21: 18 kept, priced door counts
  // booked by the agent as "doors_windows" read as "No quantities yet for Doors & windows" against a "doors" package)
  const samePkg = (x, p) => x && (x.work_package_id === p.id || (tradeKey(x.trade) && tradeKey(x.trade) === tradeKey(p.trade)));
  const tradeHas = (p) => scope.some((si) => samePkg(si, p)
      && ["area_sf", "perimeter_lf", "wall_sf", "count", "volume_cy"].some((k) => Number(si.measure?.[k]) > 0))
    || lines.some((l) => samePkg(l, p) && l.qty != null && !l.needs_qty);
  const missingTrades = trades.filter((p) => !tradeHas(p)).map((p) => p.label || p.trade);
  const reviewable = lines.filter((l) => l.line_key);
  const unreviewed = reviewable.filter((l) => !l.review?.current).length;
  const sample = lines.filter((l) => /\b(sample|starter)\b/i.test(`${l.library_source || ""} ${l.price_source || ""}`)).length;
  const openQ = questionCounts(questions).open;
  // every addendum received while bidding needs the bidder's acknowledgement (an ASI after award does not); matched by
  // whole token on the proposal's lines, so "Addendum 10" never acknowledges Addendum 1 (lib/addendaAck.js, plan 0.2)
  const recorded = (addenda || []).filter((a) => a && a.ack !== "not_required" && !["asi", "sketch"].includes(a.kind));
  const unacked = recorded.filter((a) => !(project.addenda || []).some((line) => namesRecord(line, a))).length;
  const t = pricing?.totals || {};
  // Markups are judged from what the estimate carries once it has a cost, and before that from the project's and the
  // company's rates — an empty estimate is not "no margin" (e2e 2026-10-31: "carries no margin" before any line).
  const priceable = !!pricing && (Number(t.cost) || 0) > 0;
  const markupsSet = priceable ? (Number(t.bid_total) || 0) > (Number(t.cost) || 0) : markupRatesSet(model, settings);
  const terms = !!(settings?.terms_text || project.terms_text);
  const sentOrPricedOut = SENT.includes(project.status);
  // the proposal header: the server's gate says which blank fields would print blank (a field the plans state prints
  // from them); before it has answered, the project's own blank fields
  const headerGate = gateFor("header")[0] || null;
  const headerBlank = gate ? (headerGate ? (headerGate.fields || []) : [])
    : HEADER_FIELDS.filter(([f]) => !String(project[f] || "").trim()).map(([f]) => f);
  const headerItem = headerGate || { key: "header_fields", fields: headerBlank };
  const pending = gateFor("suggestions")[0] || null;
  const checks = [
    // any open server item it absorbs keeps it open, a warning too: "changed on the canvas since sent" was dropped here
    // and a client copy went out without the change (concrete trade check 2026-11-21)
    { id: "quantities", label: tx("Every trade in scope has quantities"), done: (!!model && !missingTrades.length && hasAnyQuantity(scope, lines)) && !gateFor("quantities").length,
      detail: !model ? tx("Nothing is measured yet.") : missingTrades.length ? tx("No quantities yet for {{missingTrades2}}.", { missingTrades2: missingTrades.join(", ") }) : gateFor("quantities")[0]?.detail || "",
      target: { stage: "takeoff", section: "scope" } },
    // a line out of the bid because who supplies it is not set is not priced either: the check said done beside it, with
    // the server's "Who furnishes it" as a second blocker for the same line (trades tester 2026-12-16)
    { id: "priced", label: tx("No unpriced or placeholder lines"), done: !!pricing && !total.placeholders && !total.unpriced && !total.noOwner && !blockedBy("priced"),
      count: total.placeholders + total.unpriced + total.noOwner,
      detail: !pricing ? tx("The estimate is not priced yet.") : [total.placeholders && tx("{{pl}} at the $1 placeholder", { pl: pl(total.placeholders, "line") }), amountGapWords(total)].filter(Boolean).join(" · "),
      target: { stage: "estimate", section: total.placeholders ? "placeholder" : "attention" }, blockingDefault: true },
    { id: "sample", label: tx("No sample prices"), done: !sample && !blockedBy("sample") && !gateFor("sample").length, count: sample,
      detail: sample ? tx("{{pl}} priced from a sample or starter list.", { pl: pl(sample, "line") }) : gateFor("sample")[0]?.detail || "", target: { stage: "estimate", section: "sample" } },
    { id: "reviewed", label: tx("Every line reviewed"), done: !!reviewable.length && !unreviewed, count: unreviewed,
      detail: !reviewable.length ? tx("No lines to review yet.") : unreviewed ? tx("{{unreviewed}} of {{length}} lines not reviewed.", { unreviewed, length: reviewable.length }) : "", target: { stage: "estimate", section: "unreviewed" } },
    { id: "questions", label: tx("No open questions affecting price"), done: !openQ && !gateFor("questions").length, count: openQ,
      detail: openQ ? tx("{{pl}} still open; the estimate carries a default for each.", { pl: pl(openQ, "question") }) : gateFor("questions")[0]?.detail || "",
      target: { stage: "questions", section: gateFor("questions").length && !openQ ? "rfis" : "" } },
    { id: "addenda", label: tx("Addenda acknowledged"), done: !unacked && !gateFor("addenda").some((g) => g.key === "addenda_numbering"), count: unacked || undefined,
      detail: unacked ? tx("{{pl}} recorded but not acknowledged on the proposal.", { pl: pl(unacked, "addendum", "addenda") })
        : gateFor("addenda").find((g) => g.key === "addenda_numbering")?.detail || (recorded.length ? "" : tx("No addenda recorded.")),
      target: { stage: "proposal", section: "compose/addenda" } },
    { id: "markups", label: tx("Markups set"), done: markupsSet && !blockedBy("markups"),
      detail: markupsSet ? "" : priceable ? tx("The bid total carries no margin, overhead or profit.") : tx("No margin, overhead or profit is set for this company or project."),
      target: model ? { stage: "estimate", section: "markups" } : { href: "/library?section=markups#company" } },
    // the terms are the company's (setup › Proposal); the link lands on that one field, highlighted (e2e: it opened sheet 01)
    { id: "terms", label: tx("Proposal terms set"), done: terms,
      detail: terms ? "" : tx("No terms and conditions print on the proposal yet. They are set once for the company."),
      target: terms ? { stage: "proposal", section: "compose/company" } : { href: TERMS_HREF } },
    { id: "contact", label: tx("Client contact"), done: !!(project.gc && project.gc_email) && !blockedBy("contact"),
      detail: !project.gc ? tx("Who the bid goes to is not set.") : !project.gc_email ? tx("The GC's email is missing.") : "",
      target: { stage: "proposal", section: "compose/recipient", focus: !project.gc ? "pp-gc" : "pp-gc_email" } },
    { id: "due", label: tx("Due date"), done: !!project.bid_due_date, detail: project.bid_due_date ? "" : tx("Set when the bid is due."), target: { stage: "settings", section: "project" } },
    { id: "suggestions", label: tx("Suggestions kept or dismissed"), done: !pending, count: pending?.count,
      detail: pending?.detail || "", target: pending ? gateTarget(pending) : { canvas: true, stage: "takeoff" } },
    { id: "header", label: tx("Proposal header"), done: !headerBlank.length, count: headerBlank.length || undefined,
      // the count is the badge; the detail names the fields, never the number again (e2e4: "Proposal header 3 · 3 header fields")
      detail: String(headerGate?.detail || (headerBlank.length ? `${pl(headerBlank.length, "header field")} would print blank: ${headerBlank.map((f) => HEADER_FIELDS.find(([k]) => k === f)?.[1] || f).join(", ")}.` : "")).replace(/^\d+ header fields? would print blank:/, tx("Would print blank:")),
      target: gateTarget(headerItem) },
  ];
  // unpriced lines: the server offers one click that leaves them out of the client copy as work by others (never applied
  // by itself; backend proposal_export, the "unpriced" item's action), and names what it already left out (Put back)
  {
    const priced = checks.find((c) => c.id === "priced");
    const offer = leaveOutOffer(gateFor("priced")) || leaveOutOffer(gateFor("priced"), "no_buildup", "leave_out_no_quantity");
    if (offer && !priced.done) priced.quick = offer;
    // an in-scope line with no quantity blocks the client copy: the same one click leaves it out as by others
    const q = checks.find((c) => c.id === "quantities");
    const qOffer = leaveOutOffer(gateFor("quantities"), "unmeasured", "leave_out_no_quantity");
    if (q && qOffer && !q.done) q.quick = qOffer;
    const out = leftOutLines(gate);
    if (out) priced.leftOut = out;
  }
  // measured, but the canvas holds work the estimate has not got (the server's takeoff_committed warning): the action
  // brings it in from the Overview, not "measure" (concrete trade check 2026-11-21)
  {
    const q = checks.find((c) => c.id === "quantities");
    if (q && !q.done && model && !missingTrades.length && hasAnyQuantity(scope, lines)
      && gateFor("quantities").some((g) => g.key === "takeoff_committed")) {
      q.bringIn = true;
      q.target = { stage: "overview" };
    }
  }
  // Before the estimate has a line, a check that passes with nothing to judge is not yet applicable (VACUOUS).
  const hasLines = lines.length > 0;
  for (const c of checks) {
    c.gate = gateFor(c.id).map((g) => g.key);
    c.blocking = !c.done && (blockedBy(c.id) || (!!c.blockingDefault && !!pricing));
    // the server blocks on it itself, so an Internal draft's banner already names it in the server's words
    if (!c.done && blockedBy(c.id)) c.serverNamed = true;
    delete c.blockingDefault;
    if (!hasLines && c.done && VACUOUS.has(c.id)) {
      c.done = false;
      c.na = true;
      c.detail = NA_DETAIL[c.id]?.({ markups: markupsSet, terms }) || tx("Applies once the estimate has lines.");
    }
  }
  // every other gate item, so nothing the server reports is hidden
  for (const g of gateItems) {
    if (ABSORBED.has(g.key)) continue;
    checks.push({ id: `gate:${g.key}`, label: gateLabel(g), done: false, blocking: g.severity === "block", ...(g.severity === "block" ? { serverNamed: true } : {}), count: g.count, detail: g.detail, target: gateTarget(g), gate: [g.key],
      ...(g.action && typeof g.action === "object" ? { quick: g.action } : {}),   // a one-click fix the server offers (labor_unpriced: the setup rate)
      ...(Array.isArray(g.hours) ? { hours: g.hours } : {}),   // labor_unpriced: each line's hours, for the offer on the line
      // labor_unpriced with several worker rates and no blended one: the rates to choose from (readiness.worker_labor_rates)
      ...(g.choose && typeof g.choose === "object" ? { choose: g.choose } : {}) });
  }
  if (sentOrPricedOut) for (const c of checks) c.after = true;   // the bid went out: the list is a record, not a gate
  // each open check's next action, as a verb the button can say
  for (const c of checks) c.action = checkAction(c);
  return checks;
}
// what a not-yet-applicable check says about itself
const NA_DETAIL = {
  sample: () => tx("Checked once the estimate has priced lines."),
  suggestions: () => tx("Checked once the estimate has lines."),
  questions: () => tx("Checked once the estimate has lines: an open question then affects a price."),
  addenda: () => tx("Checked once the estimate has lines. No addenda recorded."),
  markups: ({ markups }) => (markups ? tx("Your margins are set; checked on the estimate once it has a cost.") : tx("Checked once the estimate has a cost.")),
  terms: ({ terms }) => (terms ? tx("Your terms are set; checked once the estimate has lines.") : tx("Checked once the estimate has lines.")),
};
const ACTIONS = {
  quantities: (c) => (c.bringIn ? tx("Bring them in") : tx("Measure the missing quantities")),
  priced: (c) => (c.count ? tx("Price {{pl}}", { pl: pl(c.count, "open line") }) : tx("Price the estimate")),
  sample: (c) => tx("Replace {{pl}}", { pl: pl(c.count || 0, "sample price") }),
  reviewed: () => tx("Review the lines"),   // the detail says how many (e2e4: "17" three times on one row)
  questions: (c) => (c.count ? tx("Answer {{pl}}", { pl: pl(c.count, "question") }) : tx("Check the RFIs")),
  addenda: () => tx("Acknowledge the addenda"),
  markups: () => tx("Set the markups"),
  terms: () => tx("Set the proposal terms"),
  contact: () => tx("Add the client contact"),
  due: () => tx("Set the due date"),
  header: () => tx("Fill in the header"),
  suggestions: (c) => (c.count ? tx("Review {{pl}}", { pl: pl(c.count, "suggestion") }) : tx("Review the suggestions")),
};
/** "Price 4 open lines", "Answer 10 questions", "Review 75 suggestions" … */
export function checkAction(c) {
  if (!c) return "";
  if (ACTIONS[c.id]) return ACTIONS[c.id](c);
  if (c.id === "gate:pending_suggestions") return tx("Review {{pl}}", { pl: pl(c.count || 0, "suggestion") });
  if (c.id === "gate:header_fields") return tx("Fill in the header");
  if (c.id === "gate:double_counts") return tx("Review the double counts");
  if (c.id === "gate:qa_review") return tx("Open the QA flags");
  if (c.id === "gate:labor_unpriced") return tx("Price the labor");
  if (c.id === "gate:unnamed_scope" && c.blocking) return tx("Name the item");
  return tx("Fix: {{what}}", { what: String(c.label || "").toLowerCase() });
}
// The server's gate items (backend/bid_gate.py, readiness.py, addenda_ack.py) carry English labels: the fixed ones are
// said in the person's language here, by key and only while the label is the one listed (retest I4: the Send tab's
// gate read English). Their details are the server's sentences and stay as sent.
// i18n: translate values
const GATE_LABELS = {
  estimate: "Estimate", pending_suggestions: "Suggestions not reviewed", ai_review_stale: "AI review is out of date",
  ai_review_open: "Review findings open", header_fields: "Proposal header", addenda_unpaired: "Addendum pages not paired",
  takeoff_on_superseded: "Takeoff on replaced sheets", addenda_unacknowledged: "Addenda not acknowledged", rfis_open: "RFIs out",
  price_tbd: "Products specified", quantities: "Quantities entered", same_material_twice: "Same material priced twice",
  concrete_unpriced: "Concrete priced", scope: "Scope captured", labor_unpriced: "Labor priced", voided_excluded: "Items on voided sheets, not counted",
  unnamed_scope: "Scope with no item named", unnamed_scope_unpriced: "Scope with no item named",
};
/** A gate item's label as shown: a fixed one in the person's language, any other as the server sent it. */
export function gateLabel(g) {
  const en = GATE_LABELS[g?.key];
  return en && g.label === en ? tx(en) : String(g?.label ?? "");
}
// The company's terms field (setup › Proposal, in Settings › Company): the link focuses and highlights it.
export const TERMS_HREF = "/library?section=proposal&field=g8-terms#company";
// proposal header field → its input on Proposal › Compose (BidTab's `pp-<field>` ids)
const HEADER_FIELD_ID = { gc: "pp-gc", gc_email: "pp-gc_email", address: "pp-address", architect: "pp-architect", building_owner: "pp-building_owner", plan_date: "pp-plan_date" };
const RATE_KEYS = ["labor_margin_pct", "material_margin_pct", "equipment_margin_pct", "subcontract_margin_pct", "overhead_pct", "contingency_pct", "profit_pct"];
/** Whether the project (its own rates or markup stack) or the company (its default rates) carries any margin. */
export function markupRatesSet(model, settings) {
  const pos = (v) => Number(v) > 0;
  if (model && (RATE_KEYS.some((k) => pos(model[k])) || (model.markup_stack || []).some((s) => ["margin", "sell"].includes(s?.kind) && pos(s.rate_pct)))) return true;
  return !!settings && RATE_KEYS.some((k) => pos(settings[`default_${k}`]));
}
function hasAnyQuantity(scope, lines) {
  return scope.some((si) => ["area_sf", "perimeter_lf", "wall_sf", "count"].some((k) => Number(si.measure?.[k]) > 0)) || lines.some((l) => l.qty != null && !l.needs_qty);
}

/** The checks that count: every check but the not-yet-applicable ones. */
export const applicable = (checks = []) => (checks || []).filter((c) => !c.na);
/** The open checks: applicable and not done. */
export const openChecks = (checks = []) => applicable(checks).filter((c) => !c.done);

/** { done, total, blocking, warnings, next, na } over a readiness list. A not-yet-applicable check is in neither done
 *  nor total (`na` counts them). */
export function readinessSummary(checks = []) {
  const counted = applicable(checks);
  const open = counted.filter((c) => !c.done);
  return { done: counted.length - open.length, total: counted.length, blocking: open.filter((c) => c.blocking).length,
    warnings: open.filter((c) => !c.blocking).length, next: open.find((c) => c.blocking) || open[0] || null,
    na: (checks || []).length - counted.length };
}

/** The one way every surface says the readiness count: "8 of 12 checks done" (overview, header, Send; the same
 *  readinessSummary behind all three). Novice pass, coordinator decision 2. */
export const checksDoneText = (sum) => tx("{{done}} of {{total}} checks done", { done: sum.done, total: sum.total });
/** Send/Record with open problems still ticked: asked in the page, never silent, never blocked (decision 3). */
export const sendAnywayText = (n) => tx("{{n}} {{v1}}. Send anyway?", { n, v1: n === 1 ? tx("item still has a problem") : tx("items still have problems") });

// ── each stage's status mark ────────────────────────────────────────────────────────────────────────────────────────
/**
 * { [stageId]: { status: "none" | "progress" | "done" | "needs", count? } } from the project's own state.
 *   docs: source files; index: plan index; pending: suggestions waiting on the canvas; unsent: canvas conditions not
 *   sent to the estimate; flags: lines questions flag; rfq: RFQ drafts.
 */
/**
 * The estimate lines that need you, each counted once: at the $1 placeholder, without a price or amount, changed since
 * reviewed, or touched by an answered question (`flagged`: a Set/Map of line ids). The Estimate tab's △ count and the
 * estimate's own "need you" chip are this one number (e2e4: tab △2 beside a filter saying "1 blocking").
 */
export function estimateNeeds(lines = [], flagged = new Set()) {
  return (lines || []).filter((l) => l.matched_by === "stub"
    || (!l.by_owner && !l.by_others && (l.responsibility_pending || l.extended == null || l.unit_price == null || lineNeedsQty(l)))
    || (l.line_key && l.review && !l.review.current)
    || (flagged && flagged.has && flagged.has(l.id))).length;
}

export function stageStatuses({ project = {}, model = null, docs = 0, index = null, pending = 0, unsent = 0, pricing = null,
  checks = [], questions = [], flags = 0, flagged = null, rfqDrafts = 0, addendaOpen = 0 } = {}) {
  const lines = pricing?.lines || model?.estimate_lines || [];
  const total = bidTotalState(pricing);
  const reviewable = lines.filter((l) => l.line_key);
  const changed = reviewable.filter((l) => l.review && !l.review.current).length;
  const sum = readinessSummary(checks);
  const sent = SENT.includes(project.status);
  const scope = (model?.scope_items || []).filter((si) => !si.excluded);
  const measured = scope.some((si) => ["area_sf", "perimeter_lf", "wall_sf", "count"].some((k) => Number(si.measure?.[k]) > 0)) || lines.length > 0;
  const indexBusy = ["indexing", "stale", "reconnecting"].includes(index?.state);
  const unread = (index?.scanned_pages || []).length + (index?.files || []).filter((f) => f.error).length;
  const openQ = questionCounts(questions).open;
  const s = (status, count) => (count ? { status, count } : { status });
  // with the flagged line ids, each line counts once (estimateNeeds); a bare number keeps the older sum
  const needs = !flagged ? total.placeholders + total.unpriced + total.noOwner + changed + flags
    : pricing ? estimateNeeds(lines, flagged) : changed + (flagged.size || 0);
  return {
    overview: sent ? s("done") : s(sum.done ? "progress" : "none"),
    documents: !docs ? s("none") : unread + addendaOpen ? s("needs", unread + addendaOpen) : indexBusy || index?.state !== "ready" ? s("progress") : s("done"),
    takeoff: pending + unsent ? s("needs", pending + unsent) : !measured ? s("none") : scope.length && scope.every((si) => si.reviewed) ? s("done") : s("progress"),
    estimate: !lines.length ? s("none") : sent ? s("done")   // a sent bid's estimate is locked: finished, nothing to flag (e2e4)
      : needs ? s("needs", needs)
      : reviewable.length && reviewable.every((l) => l.review?.current) ? s("done") : s("progress"),
    proposal: sent ? s("done") : sum.blocking && lines.length ? s("needs", sum.blocking) : project.gc || (project.proposal_sent || []).length ? s("progress") : s("none"),
    questions: openQ ? s("needs", openQ) : (questions || []).length ? s("done") : s("none"),
    purchasing: (project.rfq_sent || []).length ? s("done") : rfqDrafts ? s("progress") : s("none"),
    settings: (project.work_packages || []).length ? s("done") : s("needs", 1),
  };
}

/** The bid's lifecycle in one word, for the title block's Stage cell — the same word the project lists show for the
 *  project's status (lib/projectStatus.js), so a stage never reads two ways (e2e: "Bidding" here, "New" there). */
export function lifecycle(project = {}) {
  const st = project.status || "";
  if (st === "won") return { word: "Won", stamp: "won" };
  if (st === "lost") return { word: "Lost", stamp: "lost" };
  if (st === "submitted") return { word: "Submitted", stamp: "sent" };
  if (project.archived) return { word: "Archived", stamp: null };
  return { word: statusOf(st || "intake")[0], stamp: null };
}

// ── one verdict for every client-document surface ──────────────────────────────────────────────────────────────────
// The title block, the drawer, Overview, the Estimate's "Before you bid" block, Proposal › Send and the pre-download
// dialog all read readinessChecks(); these turn that one list into what each surface says and offers, so they can
// never disagree (scripts/test_readiness_agreement.mjs).

/** What an acknowledgement of a warning vouches for: the check and its detail. A changed detail asks again. */
/** The open checks an Internal draft names, each with its detail ("Every line reviewed::12 of 12 lines not reviewed."),
 *  so every review note on the draft says what is open (backend proposal_export.as_internal). */
// A check the server itself blocks on is left out: the draft's banner names the server's item already, and the check's
// goal-worded label beside it contradicted it ("Open items: Unpriced lines; No unpriced or placeholder lines", tester).
export const openForDraft = (checks = []) => checks.filter((c) => !c.serverNamed)
  .map((c) => (c.detail ? `${c.label}::${c.detail}` : c.label));
export const ackKey = (c) => `${c?.id || ""}|${c?.detail || ""}|${c?.count ?? ""}`;

// The acknowledgements a person ticked, kept per project in this browser (retest 2026-12-16, item 10: the Download PDF
// dialog's ticks read "0 of 7" on the Send tab after a reload; they lived in memory only). A tick is for a check as it
// read (ackKey holds its detail and count), so a check that changed comes back unticked. Storage may be missing or
// refuse (a private window): the ticks then last as long as the page, as before.
const ACK_STORE = (projectId) => `otp:readiness-acks:${projectId}`;
const ACK_MAX = 200;
const storageOf = (storage) => { try { return storage === undefined ? globalThis.localStorage : storage; } catch { return null; } };

/** The project's saved acknowledgements, as the Set the readiness views read. */
export function loadAcks(projectId, storage) {
  try {
    const raw = projectId ? storageOf(storage)?.getItem(ACK_STORE(projectId)) : null;
    const list = raw ? JSON.parse(raw) : [];
    return new Set(Array.isArray(list) ? list.filter((k) => typeof k === "string").slice(-ACK_MAX) : []);
  } catch { return new Set(); }
}

/** Keep the project's acknowledgements (the most recent ACK_MAX); none clears them. */
export function saveAcks(projectId, acked, storage) {
  try {
    const store = projectId ? storageOf(storage) : null;
    if (!store) return;
    const list = [...(acked || [])].slice(-ACK_MAX);
    if (list.length) store.setItem(ACK_STORE(projectId), JSON.stringify(list));
    else store.removeItem(ACK_STORE(projectId));
  } catch { /* the ticks last as long as the page */ }
}

/**
 * { state: "block" | "warn" | "ready", blocking: [checks], warnings: [checks], unacked: [checks], clientAllowed,
 *   headline, primaryLabel, internalReason } for `document` ("proposal", "bid_sheet", … or "send").
 * A client document is offered only when nothing blocks AND every warning is acknowledged; until then the download is
 * the watermarked Internal draft (the default), and Send waits for the acknowledgements.
 */
export function readinessVerdict(checks = [], { acked = new Set(), document = "proposal", label = "proposal" } = {}) {
  const open = openChecks(checks).filter((c) => !c.after);
  const blocking = open.filter((c) => c.blocking), warnings = open.filter((c) => !c.blocking);
  const unacked = warnings.filter((c) => !acked.has(ackKey(c)));
  const state = blocking.length ? "block" : warnings.length ? "warn" : "ready";
  const clientAllowed = !blocking.length && !unacked.length;
  const send = document === "send";
  const headline = blocking.length
    ? tx("{{pl}} block{{v1}} a client {{v2}}{{v3}}.", { pl: pl(blocking.length, "item"), v1: blocking.length === 1 ? "s" : "", v2: send ? tx("send") : tx("copy"), v3: warnings.length ? tx("; {{pl}} to check", { pl: pl(warnings.length, "other") }) : "" })
    : unacked.length ? tx("Nothing blocks it. Check and acknowledge {{v1}} below first.", { v1: unacked.length === 1 ? tx("the item") : tx("the {{length}} items", { length: unacked.length }) })
    : warnings.length ? tx("Nothing blocks it, and you checked the {{pl}} below.", { pl: pl(warnings.length, "item") })
    : tx("Every check passes.");
  return {
    state, blocking, warnings, unacked, clientAllowed, headline,
    primaryLabel: send ? "Send" : clientAllowed ? `Download ${label}` : "Download internal draft",
    internalReason: blocking.length ? "Blocking items are open" : unacked.length ? "Not every item is acknowledged yet" : "",
  };
}

// A line the takeoff made (estimate_lines) or a person typed (Estimate › Add line: model.addons): either is an estimate
// to price. Counting only estimate_lines left a typed-only estimate unpriced in the title block and the readiness checks.
export const hasEstimateRows = (m) => !!(m?.estimate_lines?.length || m?.addons?.length);


/** Opening the Estimate brings the canvas's unsent conditions in first, so a stale estimate never shows (owner decision
 *  2026-11-21: the canvas sends after 8 s idle, and an Estimate opened before that priced the old quantities). Returns
 *  the key of the send to make, or "" — never for a bid that went out, never while one is running, never twice for the
 *  same unsent set (a failed send is not retried in a loop: its Try again stays). */
export function estimateFlushKey({ stage, unsent = [], locked = false, sending = false, last = "" } = {}) {
  if (stage !== "estimate" || locked || sending || !unsent.length) return "";
  const key = unsent.map((c) => c.id).sort().join(",");
  return key === last ? "" : key;
}

/** The scale a sheet card shows: the one read off the sheet, else the one a person set on the canvas (a free account
 *  sets scales by hand; its cards said "Scale not read" with the scale already set — trade check 2026-11-21), else
 *  why there is none. `hand` is the canvas annotations' sheet entry ({ scale_origin: { selected_label }, units_per_px }). */
export function sheetScaleLabel(sheet, hand = null) {
  if (sheet?.scale?.label) return `${sheet.scale.label}${sheet.scale.multi ? " +" : ""}`;
  // the plan index's row says it too (flooring decision i: scale_by_hand, the canvas's selected label): one label
  const byHand = sheet?.scale_by_hand ? { scale_origin: { selected_label: sheet.scale_by_hand.label }, units_per_px: 1 } : null;
  hand = hand || byHand;
  const set = hand?.scale_origin?.selected_label || (Number(hand?.units_per_px) > 0 ? "Scale set" : "");
  if (set) return tx("{{set}} · set by hand", { set });
  return sheet?.named_from_file ? tx("Scale not read") : tx("No scale printed");
}
