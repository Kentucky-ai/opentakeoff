// The Schedules workspace's pure half: review keys that match the server's (backend/schedule_review.py), each row's
// reconciliation (drawn-tag observations vs takeoff conditions), the issues a table raises, rows for the condition
// import dialog, and the CSV export. Node-tested (scripts/test_schedule_workspace.mjs).
//
// Honesty rules carried here: plan counts are tag OBSERVATIONS (recall is not certified), so a row with none reads
// "Not seen on plans", never "missing"; a review made against source text that has since been re-read is "stale",
// never silently applied; nothing here changes a quantity.
//
// UX audit #10 (2026-10-30): a room finish row is cross-checked against what is drawn in the room
// (lib/scheduleTakeoff.js, passed in as ctx.cross): its Takeoff cell names the conditions there, and a floor drawn with
// another code is a "conflict", the first thing a row can need. Tag-recall observations (not seen, a tag that is also a
// row of another schedule) are said with their specific reason but do not count as needing review on their own: they
// were most of the "327 rows to review".
import { csvEsc } from "./csv.js";
import { tableTitleText } from "./scheduleBrowse.js";
import { tx } from "../i18n/index.js";

const words = (v, n) => String(v ?? "").split(/\s+/).filter(Boolean).join(" ").slice(0, n);
const up = (v, n) => words(v, n).toUpperCase();
export const normTag = (s) => String(s || "").toUpperCase().replace(/[\s\-._]+/g, "");

// A row key that reads like a mark drawn on the plans: D101, 1-RH-1, LT-A, WC-1, 101A, CPT-2, P3 — short, one token or a
// hyphenated code, carrying a digit or a short letter code. "TBD BY DESIGN-BUILDER", "TOTAL", "MECHANICAL / EQUIPMENT
// SPACE" or "485 (580)" are not.
const TAG_LIKE = /^(?=.{1,14}$)(?=.*[A-Z0-9])[A-Z0-9]+(?:[-.][A-Z0-9]+)*$/;
const WORD_ONLY = /^[A-Z]{5,}$/;   // TOTAL, NOTES, GENERAL: words, not marks
const NOT_A_MARK = /^(YES|NO|N\/?A|NA|TBD|ALL|NONE|NOTE|SEE|AND|OR|EX|EXIST|NEW|TYP)$/;
export function tagLikeKey(key) {
  const k = String(key ?? "").trim().toUpperCase();
  return TAG_LIKE.test(k) && !WORD_ONLY.test(k) && !NOT_A_MARK.test(k);
}
// A line the table reader put in the row list that is not a schedule row: a TOTAL, a NOTE, "SEE SHEET A-601", "1. PROVIDE
// BLOCKING" (a numbered note), a sentence. Such a line is shown as printed and never checked against the plans or the takeoff.
const NOTE_ROW = /^(?:GRAND |SUB-? ?)?TOTALS?\b|^NOTES?\b|^REMARKS?\b|^LEGEND\b|^SEE\b|^\*|^N\.?T\.?S\b|^UNLESS\b|^ALL\b|^PROVIDE\b|^REFER\b|^TYP(ICAL)?\b/;
export function isDataRow(row) {
  const k = String(row?.key ?? "").trim().toUpperCase();
  return !!k && !NOTE_ROW.test(k) && !/^\d+[.)]\s+\S/.test(k) && k.split(/\s+/).length <= 6;
}

// Tables whose rows are never marks drawn on the plans, whatever their trade: an electrical panel schedule's rows are
// circuit numbers (1, 3, 5…); an untitled or sentence-titled "table" is notes read as a grid.
const PANEL_TITLE = /\bPANEL ?BOARD\b|\b(LIGHTING|POWER|DISTRIBUTION|BRANCH) PANEL\b|^PANEL\b|\bSWITCHBOARD\b|\bMCC\b|LOAD SUMMARY|\bFEEDERS?\b|GROUND(ING)? SCHEDULE|SPECIAL INSPECTION|INSPECTION (TASKS|FOR)/;
const sentenceTitle = (title) => !title.trim() || /^[A-Z]\.\s|[,;]/.test(title) || title.trim().split(/\s+/).length > 9;

/** Whether a schedule's rows are marks to check against the plans and the takeoff (doors, windows, fixtures,
 *  equipment, lighting, rooms with finishes): only then does the Schedules panel show Status / Plans / Takeoff and
 *  count issues. A code table (occupant load, egress), an area tabulation, a drawing index, notes or anything
 *  unclassified is shown exactly as printed, for reading and citing — founder test 2026-11-25 (FAA ATCT): occupant-load
 *  tables showed areas and "TBD BY DESIGN-BUILDER" as row tags with "Not found on plans" issues.
 *  @param {object} table  a scheduleTableView table
 *  @param {string[]} categories its trade keys (scheduleTrades.tableCategories) */
export function isTagSchedule(table, categories = []) {
  const title = String(tableTitleText(table) || "").toUpperCase();
  if (sentenceTitle(title) || PANEL_TITLE.test(title)) return false;
  const trades = categories.filter((k) => !/^(general|other):/.test(k) && !/^kw:/.test(k));
  if (!trades.length) return false;
  const keys = (table?.rows || []).map((r) => r.key).filter((k) => String(k ?? "").trim());
  if (!keys.length) return false;
  return keys.filter(tagLikeKey).length / keys.length >= 0.6;
}

export function reviewKey(table, rowKey, column = "") {
  return [words(table?.sheet, 200).replace(/#1$/, ""), up(tableTitleText(table), 120), up(rowKey, 60), up(column, 60)].join("|");
}

const cellText = (row, column) => String(row?.cells?.[column]?.text ?? "");

// A cell's review: state (verified | attention), corrected value, and whether it was made against other source text.
export function cellReview(review, table, row, column) {
  const k = reviewKey(table, row?.key, column);
  const entry = review?.cells?.[k];
  const history = review?.history?.[k] || [];
  if (!entry) return { state: "", value: "", stale: false, history };
  const stale = entry.fingerprint !== undefined && entry.fingerprint !== words(cellText(row, column), 400);
  return { state: entry.state || "", value: entry.value || "", stale, actor: entry.actor || "", at: entry.at || 0, history };
}

export function rowExcluded(review, table, row) {
  return review?.rows?.[reviewKey(table, row?.key)] || null;
}

// The value a cell shows: a person's correction wins over the extracted text, unless it is stale.
export function shownValue(review, table, row, column) {
  const r = cellReview(review, table, row, column);
  return r.value && !r.stale ? r.value : cellText(row, column);
}

// The server's reconciliation table for a workspace table (same sheet and title).
export function reconTable(recon, table) {
  const title = up(tableTitleText(table), 200), sheet = String(table?.sheet || "").replace(/#1$/, "");
  return (recon?.tables || []).find((t) => up(t.title, 200) === title && String(t.sheet || "").replace(/#1$/, "") === sheet) || null;
}

// Takeoff conditions by tag identity: shapes drawn, and how many still wait for Accept.
export function takeoffByTag(annotations) {
  const out = new Map();
  // the conditions and shapes ride along (not enumerated) for the room cross-check (lib/scheduleTakeoff.js)
  Object.defineProperty(out, "annotations", { value: { conditions: annotations?.conditions || [], shapes: annotations?.shapes || [] } });
  const conditions = annotations?.conditions || [];
  const byId = new Map(conditions.map((c) => [c.id, c]));
  for (const c of conditions) {
    const k = normTag(c.finish_tag || c.tag);
    if (k && !out.has(k)) out.set(k, { condition: c.id, shapes: 0, pending: 0 });
  }
  for (const s of annotations?.shapes || []) {
    const c = byId.get(s.condition_id);
    const k = c && normTag(c.finish_tag || c.tag);
    if (!k || !out.has(k)) continue;
    const e = out.get(k);
    e.shapes += 1;
    if (s.origin && s.origin.reviewed === false) e.pending += 1;
  }
  return out;
}

const STATUS = {
  conflict: { state: "conflict", label: tx("Drawn differently") },
  matched: { state: "matched", label: tx("Matched") },
  room_matched: { state: "matched", label: tx("Takeoff matches") },
  not_in_takeoff: { state: "review", label: tx("Not in takeoff") },
  not_seen: { state: "supported", label: tx("Not found on plans") },
  ambiguous: { state: "supported", label: tx("Tag shared with another schedule") },
  duplicate: { state: "conflict", label: tx("Duplicate mark") },
  excluded: { state: "excluded", label: tx("Excluded") },
  seen: { state: "supported", label: tx("Seen on plans") },
};
// Statuses that ask a person for something; the others are information shown when the row is.
const NEEDS = new Set(["conflict", "not_in_takeoff", "duplicate"]);
const INDEX_TITLE = /\b(SHEET|DRAWING)S? INDEX\b|\bINDEX OF (SHEETS|DRAWINGS)\b/i;

// The other schedules a shared tag also belongs to, as a person reads them: "OCCUPANCY SCHEDULE and 2 more".
function sharedWith(r) {
  const names = [...new Set((r?.ambiguous_with || []).map((o) => o.table).filter(Boolean))];
  return names.length ? `${names[0]}${names.length > 1 ? " " + tx("and {{v1}} more", { v1: names.length - 1 }) : ""}` : tx("another schedule");
}

// One row's reconciliation. A room-numbered row (all digits) has no condition of its own: takeoff is null there.
export function rowReconcile({ recon, table, row, takeoff, review, cross = null }) {
  const t = reconTable(recon, table);
  const r = t?.rows?.[String(row?.key ?? "")] || null;
  const tagged = !/^\d+$/.test(String(row?.key ?? "").trim()) && isDataRow(row);
  const take = tagged && takeoff ? takeoff.get(normTag(row?.key)) || null : null;
  // a room finish row: what is drawn in the room (lib/scheduleTakeoff.js), and whether it disagrees with the schedule
  const room = cross?.rows?.get(`${table?.index}:${String(row?.key ?? "").toUpperCase().trim()}`) || null;
  const plan = r ? r.plan : null;
  let status;
  if (rowExcluded(review, table, row)) status = "excluded";
  else if (room?.conflict) status = "conflict";
  else if (r?.duplicate > 1) status = "duplicate";
  else if (room?.drawn?.length && room.scheduled.length) status = "room_matched";
  // a sheet index lists sheet numbers, not things to take off: its rows are only ever "seen"
  else if (plan > 0 && tagged && !INDEX_TITLE.test(tableTitleText(table) || "")) status = take ? "matched" : "not_in_takeoff";
  else if (plan > 0) status = "seen";
  else if (r?.ambiguous > 0) status = "ambiguous";
  else if (r && isDataRow(row)) status = "not_seen";
  else status = null;   // no reconciliation for this table (index not built, or a table the links reader skips)
  // the specific reason a row shows, and what to do about it (never the bare word "ambiguous")
  const reason = status === "conflict" ? tx("{{text}}. Check the room on the plan, then fix the takeoff or the schedule.", { text: room.conflict.text })
    : status === "ambiguous" ? tx("“{{key}}” on the plans could also be a row of {{sharedWith}}, so those {{ambiguous}} tag{{v1}} were not counted here. Show them to check.", { key: row.key, sharedWith: sharedWith(r), ambiguous: r.ambiguous, v1: r.ambiguous === 1 ? "" : "s" })
      : status === "not_seen" ? tx("No drawn tag found on the indexed plans (tag recall is not certified).")
        : status === "not_in_takeoff" ? tx("Seen {{plan}}× on plans; no takeoff condition uses {{key}}.", { plan, key: row.key }) : "";
  return { plan, bySheet: r?.by_sheet || {}, boxes: r?.boxes || [], ambiguous: r?.ambiguous || 0, takeoff: take,
           ambiguousBoxes: r?.ambiguous_boxes || [], room, tagged, status, reason,
           ...(status ? STATUS[status] : { state: "", label: "" }) };
}

// Rows that want a person's look: an open reconciliation question, a cell marked for attention, or a stale review.
export function rowNeedsReview(ctx, row) {
  const rec = rowReconcile({ ...ctx, row });
  if (NEEDS.has(rec.status)) return true;
  return (ctx.table?.headers || []).some((h) => { const c = cellReview(ctx.review, ctx.table, row, h); return c.state === "attention" || c.stale; });
}

// What a table raises, most important first: duplicate marks, rows seen but not in takeoff, tags on plans that no
// row defines, rows not seen on plans, ambiguous tags, cells marked for attention.
export function tableIssues({ recon, table, takeoff, review, cross = null }) {
  const out = [];
  const t = reconTable(recon, table);
  const order = { conflict: -1, duplicate: 0, not_in_takeoff: 1, unscheduled: 2, not_seen: 3, ambiguous: 4, attention: 5, stale: 6 };
  for (const row of table?.rows || []) {
    const rec = rowReconcile({ recon, table, row, takeoff, review, cross });
    if (["conflict", "duplicate", "not_in_takeoff", "not_seen", "ambiguous"].includes(rec.status)) {
      out.push({ kind: rec.status, row: row.key, label: rec.label,
        detail: rec.status === "duplicate" ? tx("This mark is printed more than once in the schedule") : rec.reason,
        boxes: rec.status === "ambiguous" ? rec.ambiguousBoxes : rec.boxes });
    }
    for (const h of table.headers || []) {
      const c = cellReview(review, table, row, h);
      if (c.state === "attention") out.push({ kind: "attention", row: row.key, column: h, label: tx("Needs attention"), detail: `${h}: ${cellText(row, h) || "—"}`, boxes: [] });
      else if (c.stale) out.push({ kind: "stale", row: row.key, column: h, label: tx("Review is stale"), detail: tx("{{h}} was re-read since it was reviewed", { h }), boxes: [] });
    }
  }
  for (const u of t?.unscheduled || []) {
    out.push({ kind: "unscheduled", row: u.tag, label: tx("On plans, not in schedule"), detail: tx("{{tag}} is drawn {{plan}}× but no row defines it", { tag: u.tag, plan: u.plan }), boxes: u.boxes || [] });
  }
  return out.sort((a, b) => order[a.kind] - order[b.kind]);
}

const COLUMN_FIELD = [
  [/^(DESCRIPTION|DESC|MATERIAL|TYPE|NAME|FIXTURE|ITEM)\b/i, "description"],
  [/^(MANUFACTURER|MFR|MFG|MAKE)\b/i, "manufacturer"],
  [/^(STYLE|MODEL|PRODUCT|CATALOG)/i, "style"],
  [/^(COLOU?R|FINISH)\b/i, "spec_color"],
  [/^(SIZE|DIMENSIONS?)\b/i, "size"],
];

// Rows for the condition import dialog (ImportSchedulePanel): one per selected mark, named by its corrected value
// when a person fixed it, with the schedule's description/manufacturer columns as the inert spec. Excluded rows,
// room-numbered rows (rooms are not conditions) and named rows ("PATIENT ROOMS") are left out.
export function importRows(table, rows, review) {
  const headers = table?.headers || [];
  const identity = headers[0];
  // a mark is code-shaped (D101, P-1, WC-2A, LT3): short, no spaces, with a digit, not a bare room number
  const mark = (k) => /^[A-Z0-9][A-Z0-9.\-/]{0,15}$/i.test(k) && /\d/.test(k) && !/^\d+$/.test(k);
  return (rows || []).filter((row) => !rowExcluded(review, table, row) && mark(String(row.key || "").trim()))
    .map((row) => {
      const out = { finish_tag: shownValue(review, table, row, identity) || String(row.key), section: up(tableTitleText(table), 60), category: "other",
        description: "", manufacturer: "", style: "", spec_color: "", size: "", suggested: true };
      for (const h of headers.slice(1)) {
        const field = COLUMN_FIELD.find(([re]) => re.test(h))?.[1];
        if (field && !out[field]) out[field] = shownValue(review, table, row, h);
      }
      return out;
    });
}

// The CSV export: every row with the value shown (corrections applied), its source sheet, reconciliation and review.
// `tradeOf(table)` (optional) adds the schedule's trades to its heading line.
export function scheduleCsv(tables, { recon, takeoff, review, labelOf = (s) => s, tradeOf = null, cross = null } = {}) {
  const lines = [];
  for (const table of tables || []) {
    const headers = table.headers || [];
    lines.push([csvEsc(tableTitleText(table) || "Untitled schedule"), csvEsc(labelOf(table.sheet) || table.sheet),
      ...(tradeOf ? [csvEsc(tradeOf(table))] : [])].join(","));
    lines.push(["Row", ...headers, "Source sheet", "Status", "Seen on plans", "Takeoff shapes", "Reviewed cells", "Corrected cells"].map(csvEsc).join(","));
    for (const row of table.rows || []) {
      const rec = rowReconcile({ recon, table, row, takeoff, review, cross });
      const reviewed = headers.filter((h) => cellReview(review, table, row, h).state === "verified");
      const corrected = headers.filter((h) => { const c = cellReview(review, table, row, h); return c.value && !c.stale; });
      lines.push([row.key, ...headers.map((h) => shownValue(review, table, row, h)), labelOf(row.sheet || table.sheet) || row.sheet || table.sheet,
        rec.label || "", rec.plan ?? "", rec.takeoff ? rec.takeoff.shapes : rec.room?.drawn?.length ? rec.room.drawn.map((d) => d.label).join("; ") : "", reviewed.join("; "),
        corrected.map((h) => `${h}: ${cellText(row, h)} → ${cellReview(review, table, row, h).value}`).join("; ")].map(csvEsc).join(","));
    }
    lines.push("");
  }
  return lines.join("\r\n");
}

// Arrow/J/K movement over a table's cells: { row, column } indexes, clamped.
export function moveCell(table, at, key) {
  const rows = (table?.rows || []).length, cols = (table?.headers || []).length;
  if (!rows || !cols) return at;
  const r = at?.row ?? 0, c = at?.column ?? 1;
  const next = { j: [1, 0], ArrowDown: [1, 0], k: [-1, 0], ArrowUp: [-1, 0], l: [0, 1], ArrowRight: [0, 1], h: [0, -1], ArrowLeft: [0, -1] }[key];
  if (!next) return at;
  return { row: Math.max(0, Math.min(rows - 1, r + next[0])), column: Math.max(0, Math.min(cols - 1, c + next[1])) };
}
