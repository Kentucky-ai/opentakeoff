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
import { tagLead } from "./tags.js";

const words = (v, n) => String(v ?? "").split(/\s+/).filter(Boolean).join(" ").slice(0, n);
const up = (v, n) => words(v, n).toUpperCase();
export const normTag = (s) => String(s || "").toUpperCase().replace(/[\s\-._]+/g, "");
const titleKey = (t) => String(t || "").toUpperCase().replace(/[^A-Z0-9]+/g, "");

// A row key that reads like a mark drawn on the plans: D101, 1-RH-1, LT-A, WC-1, 101A, CPT-2, P3 — short, one token or a
// hyphenated code, carrying a digit or a short letter code. "TBD BY DESIGN-BUILDER", "TOTAL", "MECHANICAL / EQUIPMENT
// SPACE" or "485 (580)" are not.
const TAG_LIKE = /^(?=.{1,14}$)(?=.*[A-Z0-9])[A-Z0-9]+(?:[-.][A-Z0-9]+)*$/;
const WORD_ONLY = /^[A-Z]{5,}$/;   // TOTAL, NOTES, GENERAL: words, not marks
// also a title block's field labels (DATE, MARK, JOB, REV — on every sheet, read as a table when a stamp is boxed) and a
// bare unit (HP, KW, CFM): words printed on the plans, never a mark (db9909 "BAKER EMERGENCY": DATE "seen 34×")
const NOT_A_MARK = /^(YES|NO|N\/?A|NA|TBD|ALL|NONE|NOTE|SEE|AND|OR|EX|EXIST|NEW|TYP|DATE|MARK|JOB|REV|DWG|CHK|BY|HP|KW|KVA|CFM|GPM|MBH|FPM|AMP|AMPS|VOLT|PH|LF|SF|SY|CY|EA|QTY)$/;
export function tagLikeKey(key) {
  const k = String(key ?? "").trim().toUpperCase();
  return TAG_LIKE.test(k) && !WORD_ONLY.test(k) && !NOT_A_MARK.test(k);
}
// A line the table reader put in the row list that is not a schedule row: a TOTAL, a NOTE, "SEE SHEET A-601", "1. PROVIDE
// BLOCKING" (a numbered note), a sentence. Such a line is shown as printed and never checked against the plans or the takeoff.
const NOTE_ROW = /^(?:GRAND |SUB-? ?)?TOTALS?\b|^NOTES?\b|^REMARKS?\b|^LEGEND\b|^SEE\b|^\*|^N\.?T\.?S\b|^UNLESS\b|^ALL\b|^PROVIDE\b|^REFER\b|^TYP(ICAL)?\b/;
export function isDataRow(row) {
  const k = String(row?.key ?? "").trim().toUpperCase();
  // a sub-heading starting a block of the schedule ("STANDARD PLAN", lib/scheduleTableView.js) is printed, not a row
  return !!k && !row?.subheading && !NOTE_ROW.test(k) && !/^\d+[.)]\s+\S/.test(k) && k.split(/\s+/).length <= 6;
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
    if (k && !out.has(k)) out.set(k, { condition: c.id, tag: c.finish_tag || c.tag || "", shapes: 0, pending: 0 });
  }
  // a condition named by hand with the mark first ("R1 2x4 troffer") is the R1 row's takeoff when no condition is
  // tagged R1 itself and no other leads with it (lib/tags.js conditionForTag)
  const leads = new Map();
  for (const c of conditions) {
    const k = c.schedule_row ? "" : tagLead(c.finish_tag || c.tag);
    if (k && !out.has(k)) leads.set(k, leads.has(k) ? null : c);
  }
  for (const [k, c] of leads) if (c) out.set(k, { condition: c.id, tag: c.finish_tag || c.tag || "", shapes: 0, pending: 0 });
  // a condition Yes made from a schedule is that schedule's rows' takeoff, whatever it is named: "DR-A 3-0x6-8" is door
  // rows 1, 3 and 5 (its schedule_row.marks), "LVT" is every finish row whose cells say LVT (live 2026-12-14: the finish
  // rows still read "Not in takeoff" after Yes). Keyed by schedule title, so door 1 is never window 1.
  const bySchedule = new Map();
  Object.defineProperty(out, "bySchedule", { value: bySchedule });
  for (const c of conditions) {
    const sr = c.schedule_row;
    if (!sr?.title) continue;
    const t = titleKey(sr.title);
    const keys = [normTag(c.finish_tag || c.tag), ...(sr.marks || []).map(normTag)];
    if (!sr.marks && sr.row_id) keys.push(normTag(String(sr.row_id).split(":").pop().replace(/~\d+$/, "")));
    for (const k of keys) if (k && !bySchedule.has(`${t}|${k}`)) bySchedule.set(`${t}|${k}`, { condition: c.id, tag: c.finish_tag || c.tag || "", shapes: 0, pending: 0 });
  }
  // every key a condition answers to ("R1 2x4 troffer" is both its own name and the R1 row) gets its shapes
  const keysOf = new Map();
  for (const [k, e] of out) keysOf.set(e.condition, [...(keysOf.get(e.condition) || []), k]);
  const scheduled = new Map();
  for (const e of bySchedule.values()) scheduled.set(e.condition, [...(scheduled.get(e.condition) || []), e]);
  for (const s of annotations?.shapes || []) {
    for (const e of scheduled.get(s.condition_id) || []) {
      e.shapes += 1;
      if (s.origin && s.origin.reviewed === false) e.pending += 1;
    }
    const c = byId.get(s.condition_id);
    const own = c && normTag(c.finish_tag || c.tag);
    const ks = keysOf.get(s.condition_id) || (own && out.has(own) ? [own] : []);
    for (const k of ks) {
      const e = out.get(k);
      e.shapes += 1;
      // counted EA (a count mark's own number) and anything measured another way, for the "fewer in takeoff" check
      if (s.measure_role === "count") e.counts = (e.counts || 0) + (Number(s.computed?.count) || 1);
      else e.measured = (e.measured || 0) + 1;
      if (s.origin && s.origin.reviewed === false) e.pending += 1;
    }
  }
  return out;
}

const STATUS = {
  conflict: { state: "conflict", label: tx("Drawn differently") },
  matched: { state: "matched", label: tx("Matched") },
  room_matched: { state: "matched", label: tx("Takeoff matches") },
  not_in_takeoff: { state: "review", label: tx("Not in takeoff") },
  finish_not_in_takeoff: { state: "review", label: tx("Not in takeoff") },
  finish_empty: { state: "review", label: tx("Nothing drawn yet"), hint: tx("Draw it on the plans, or run AI takeoff, to fill in the quantity.") },
  short: { state: "review", label: tx("Fewer in takeoff") },
  empty: { state: "review", label: tx("Nothing drawn yet"), hint: tx("Draw it on the plans, or run AI takeoff, to fill in the quantity.") },
  not_seen: { state: "supported", label: tx("Not found on plans") },
  ambiguous: { state: "supported", label: tx("Tag shared with another schedule") },
  duplicate: { state: "conflict", label: tx("Duplicate mark") },
  excluded: { state: "excluded", label: tx("Excluded") },
  seen: { state: "supported", label: tx("Seen on plans") },
};
// Statuses that ask a person for something; the others are information shown when the row is.
// a finish row not taken off yet says "Not in takeoff" (its label) but is information, not a row to review, like a tag not
// found on the plans: every row of a schedule nobody has turned into conditions would otherwise be flagged
const NEEDS = new Set(["conflict", "not_in_takeoff", "empty", "short", "duplicate", "finish_empty"]);
const INDEX_TITLE = /\b(SHEET|DRAWING)S? INDEX\b|\bINDEX OF (SHEETS|DRAWINGS)\b/i;

// The other schedules a shared tag also belongs to, as a person reads them: "OCCUPANCY SCHEDULE and 2 more".
function sharedWith(r) {
  const names = [...new Set((r?.ambiguous_with || []).map((o) => o.table).filter(Boolean))];
  return names.length ? `${names[0]}${names.length > 1 ? " " + tx("and {{v1}} more", { v1: names.length - 1 }) : ""}` : tx("another schedule");
}

// A room finish schedule (rooms down the side, FLOOR / BASE / CEILING codes across): its rows are rooms, not marks.
function roomFinishTable(table) {
  const heads = (table?.headers || []).map((h) => String(h).toUpperCase());
  return table?.kind === "room-finish" || table?.kind === "room_finish"
    || (heads.some((h) => /^FLOOR(ING)?\b/.test(h)) && heads.some((h) => /^(BASE|CEILING|CLG|WALLS?)\b/.test(h)));
}

// The condition a schedule's own Yes made for this row (takeoffByTag's bySchedule): by its mark, else by a finish code
// its cells carry.
function scheduleTake(takeoff, table, row) {
  const by = takeoff?.bySchedule;
  if (!by?.size) return null;
  const t = titleKey(tableTitleText(table));
  const hit = by.get(`${t}|${normTag(row?.key)}`);
  if (hit) return hit;
  if (!roomFinishTable(table)) return null;
  const identity = (table?.headers || [])[0];
  for (const [h, c] of Object.entries(row?.cells || {})) {
    if (h === identity) continue;
    for (const code of String(c?.text ?? c ?? "").split(/\s*(?:\/|,|&|\+)\s*/)) {
      const e = code && by.get(`${t}|${normTag(code)}`);
      if (e) return e;
    }
  }
  return null;
}

// "W.I.C." and "WIC" are one room's key: punctuation never splits a row from its observations
const reconRow = (t, key) => t?.rows?.[String(key ?? "")] || (t ? Object.entries(t.rows || {}).find(([k]) => normTag(k) === normTag(key))?.[1] : null) || null;
// The same schedule printed on two sheets (a unit's door schedule on A-403 and on A-404: one title, the same marks): the
// index links each drawn tag to one copy, so the other copy's rows read "Not found on plans" though the tags are drawn
// (stress test 2026-12-15). A row reads the tags seen for either copy, each sheet's count once.
const TWINS = new WeakMap();
function twinTables(recon, t) {
  if (!t) return [];
  if (TWINS.has(t)) return TWINS.get(t);
  const keys = (x) => Object.keys(x?.rows || {}).map(normTag).sort().join("|");
  const title = up(t.title, 200), mine = keys(t), sheet = String(t.sheet || "").replace(/#1$/, "");
  const out = mine ? (recon?.tables || []).filter((x) => x !== t && up(x.title, 200) === title
    && String(x.sheet || "").replace(/#1$/, "") !== sheet && keys(x) === mine) : [];
  TWINS.set(t, out);
  return out;
}
function pooledRow(recon, t, key) {
  const own = reconRow(t, key);
  const twins = twinTables(recon, t).map((x) => reconRow(x, key)).filter((x) => x?.plan > 0);
  if (!twins.length) return own;
  const bySheet = { ...(own?.by_sheet || {}) };
  for (const x of twins) for (const [sheet, n] of Object.entries(x.by_sheet || {})) bySheet[sheet] = Math.max(bySheet[sheet] || 0, n);
  const boxes = [...new Map([own, ...twins].flatMap((x) => x?.boxes || []).map((b) => [JSON.stringify(b), b])).values()];
  const plan = Object.values(bySheet).reduce((n, v) => n + v, 0) || Math.max(own?.plan || 0, ...twins.map((x) => x.plan));
  return { ...(own || { ambiguous: 0 }), plan, by_sheet: bySheet, boxes };
}

// A mark printed once in its own block of a schedule cut in blocks ("STANDARD PLAN" / "ADAPTABLE PLAN", each with its
// B-01 … B-04): two doors, not one printed twice (stress test 2026-12-15). A schedule without blocks says nothing here.
function blockUnique(table, row) {
  const rows = table?.rows || [];
  if (!rows.some((x) => x.block)) return false;
  const k = normTag(row?.key);
  return rows.filter((x) => !x.subheading && x.block === row?.block && normTag(x.key) === k).length <= 1;
}

// One row's reconciliation. A room-numbered row (all digits) has no condition of its own: takeoff is null there.
export function rowReconcile({ recon, table, row, takeoff, review, cross = null, plan: roomPlan = null }) {
  const t = reconTable(recon, table);
  const r = pooledRow(recon, t, row?.key);
  const finish = roomFinishTable(table);
  // a door or window schedule numbered 1, 2, 3 has marks too: its conditions are found by the schedule they came from
  const scheduledTake = takeoff ? scheduleTake(takeoff, table, row) : null;
  const tagged = (!/^\d+$/.test(String(row?.key ?? "").trim()) || !!scheduledTake) && isDataRow(row);
  let take = tagged && takeoff ? takeoff.get(normTag(row?.key)) || scheduledTake : null;
  // The condition count belongs to the whole material. On a located room row
  // count only distinct matching polygons, even when its tag appears twice.
  const location = roomPlan?.byRow.get(row);
  if (location?.code && location.targets.length) {
    const shapes = new Map();
    for (const t of location.targets) for (const a of t.shapes) if (a.code === location.code) shapes.set(a.id, a);
    take = { ...take, shapes: shapes.size, pending: [...shapes.values()].filter(a => a.pending).length };
  }
  // a room finish row: what is drawn in the room (lib/scheduleTakeoff.js), and whether it disagrees with the schedule
  const room = cross?.rows?.get(`${table?.index}:${String(row?.key ?? "").toUpperCase().trim()}`) || null;
  // a room finish row's name (LIVING, CL) is a room, not a tag: the index's hits of the word across the whole set (LIVING
  // 23, CL 31 on 40 sheets) are no count of anything, so a finish row shows no plan count (live 2026-12-14)
  const plan = r && !finish ? r.plan : null;
  let status;
  if (rowExcluded(review, table, row)) status = "excluded";
  else if (room?.conflict) status = "conflict";
  else if (r?.duplicate > 1 && !finish && !blockUnique(table, row)) status = "duplicate";
  else if (room?.drawn?.length && room.scheduled.length) status = "room_matched";
  // a room tag that could also be another schedule's row says so before "not taken off" (its tags were not counted here)
  else if (finish && isDataRow(row)) status = take ? (!take.shapes ? "finish_empty" : "matched") : r?.ambiguous > 0 ? "ambiguous" : "finish_not_in_takeoff";
  // a sheet index lists sheet numbers, not things to take off: its rows are only ever "seen"; so is a phrase or a word
  // printed on the plans ("JOB NUMBER", DATE): text, not a missing mark, unless a condition already uses it
  else if (plan > 0 && tagged && !INDEX_TITLE.test(tableTitleText(table) || "")) status = !take ? (tagLikeKey(row?.key) ? "not_in_takeoff" : "seen")
    // a condition made (from the schedule, or by hand) with nothing drawn under it is not a match yet
    // a plan count is a tag seen on the plans, not an installed unit, so a takeoff count below it is not flagged short
    : !take.shapes ? "empty" : "matched";
  else if (plan > 0) status = "seen";
  else if (r?.ambiguous > 0) status = "ambiguous";
  else if (r && isDataRow(row)) status = "not_seen";
  else status = null;   // no reconciliation for this table (index not built, or a table the links reader skips)
  // the specific reason a row shows, and what to do about it (never the bare word "ambiguous")
  const reason = status === "conflict" ? tx("{{text}}. Check the room on the plan, then fix the takeoff or the schedule.", { text: room.conflict.text })
    : status === "ambiguous" ? (r.ambiguous === 1
      ? tx("“{{key}}” on the plans could also be a row of {{sharedWith}}, so that tag was not counted here. Show it to check.", { key: row.key, sharedWith: sharedWith(r) })
      : tx("“{{key}}” on the plans could also be a row of {{sharedWith}}, so those {{ambiguous}} tags were not counted here. Show them to check.", { key: row.key, sharedWith: sharedWith(r), ambiguous: r.ambiguous }))
      : status === "not_seen" ? tx("No drawn tag found on the indexed plans (tag recall is not certified).")
        : status === "finish_not_in_takeoff" ? tx("Not taken off")
        : status === "finish_empty" ? tx("Nothing drawn in room {{room}} yet", { room: row.key })
        : status === "not_in_takeoff" ? (plan === 1 ? tx("Seen once on the plans; no takeoff condition uses {{key}}.", { key: row.key })
          : tx("Seen {{plan}} times on the plans; no takeoff condition uses {{key}}.", { plan, key: row.key }))
          // named by the condition, not the row: door 3's condition is "DR-A 3-0x6-8" (QA 2026-12-15: "the 1 condition")
          : status === "empty" ? (plan === 1 ? tx("Seen once on the plans; condition {{name}} has nothing drawn yet.", { name: take.tag || row.key })
            : tx("Seen {{plan}} times on the plans; condition {{name}} has nothing drawn yet.", { plan, name: take.tag || row.key }))
          : status === "short" ? (plan === 1 ? tx("Seen once on the plans; the takeoff counts {{n}}.", { n: take.counts })
            : tx("Seen {{plan}} times on the plans; the takeoff counts {{n}}.", { plan, n: take.counts })) : "";
  return { plan, bySheet: r?.by_sheet || {}, leftOut: r?.left_out || null, boxes: r?.boxes || [], ambiguous: r?.ambiguous || 0, takeoff: take,
           ambiguousBoxes: r?.ambiguous_boxes || [], room, tagged, status, reason,
           ...(status ? STATUS[status] : { state: "", label: "" }) };
}

// Rows that want a person's look: an open reconciliation question, a cell marked for attention, or a stale review.
export function rowNeedsReview(ctx, row) {
  const rec = rowReconcile({ ...ctx, row });
  if (NEEDS.has(rec.status)) return true;
  return (ctx.table?.headers || []).some((h) => { const c = cellReview(ctx.review, ctx.table, row, h); return c.state === "attention" || c.stale; });
}

// Why a row needs a look, in words, beside its status (live test 2026-12-15: "4 rows need a look / 4 issues" and nothing
// said what): the reasons its status does not already say — a mark printed twice, a cell marked for attention, a review
// gone stale.
export function rowLookReasons(ctx, row) {
  const rec = rowReconcile({ ...ctx, row });
  const out = [];
  if (rec.status === "duplicate") out.push(tx("This mark is printed more than once in the schedule"));
  for (const h of ctx.table?.headers || []) {
    const c = cellReview(ctx.review, ctx.table, row, h);
    if (c.state === "attention") out.push(`${tx("Needs attention")}: ${h}`);
    else if (c.stale) out.push(tx("{{h}} was re-read since it was reviewed", { h }));
  }
  return out;
}

// A table's issues counted by what they are ("Duplicate mark: 2 · Not in takeoff: 2"), in the order tableIssues gives.
export function issueSummary(issues) {
  const by = new Map();
  for (const i of issues || []) by.set(i.label, (by.get(i.label) || 0) + 1);
  return [...by].map(([label, n]) => ({ label, n }));
}

// What a table raises, most important first: duplicate marks, rows seen but not in takeoff, tags on plans that no
// row defines, rows not seen on plans, ambiguous tags, cells marked for attention.
export function tableIssues({ recon, table, takeoff, review, cross = null }) {
  const out = [];
  const t = reconTable(recon, table);
  const order = { conflict: -1, duplicate: 0, not_in_takeoff: 1, empty: 1, short: 1, finish_not_in_takeoff: 1, finish_empty: 1, unscheduled: 2, not_seen: 3, ambiguous: 4, attention: 5, stale: 6 };
  for (const row of table?.rows || []) {
    const rec = rowReconcile({ recon, table, row, takeoff, review, cross });
    if (["conflict", "duplicate", "not_in_takeoff", "empty", "short", "not_seen", "ambiguous", "finish_not_in_takeoff", "finish_empty"].includes(rec.status)) {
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
    out.push({ kind: "unscheduled", row: u.tag, label: tx("On plans, not in schedule"), boxes: u.boxes || [],
      detail: u.plan === 1 ? tx("{{tag}} is drawn once but no row defines it", { tag: u.tag }) : tx("{{tag}} is drawn {{plan}} times but no row defines it", { tag: u.tag, plan: u.plan }) });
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

// A door schedule's rows as conditions: one per door type and size (the server's row.group, named as the doors & windows
// takeoff names it: "DR-A 3-0x6-8"), counting the marks it groups, so doors 3 and 5 of one type and size are priced once
// (live 2026-12-14: "Door 1" … "Door 8", and door 5 still needed a price after door 3's was typed). Window rows group
// the same way by type and size ("WN-SLIDER 4-0x3-0"). Rows without a group keep their own item. Pure: the pill's items in, the items to offer out.
export function groupOpenings(items) {
  const out = [], by = new Map();
  for (const it of items || []) {
    const g = it?.group;
    if (!g?.tag) { out.push(it); continue; }
    const k = normTag(g.tag);
    const had = by.get(k);
    const mark = String(it.tag || "").trim();
    if (!had) {
      const first = { ...it, tag: g.tag, what: it.what || g.what || "", marks: [mark], numbered: true, group: g,
        plans: it.plans ? { ...it.plans, marks: [...(it.plans.marks || [])] } : null };
      by.set(k, first); out.push(first);
      continue;
    }
    had.marks.push(mark);
    had.rows = [...(had.rows || []), ...(it.rows || [])];
    if (it.plans) {
      const p = had.plans || { n: 0, sheets: [], marks: [] };
      had.plans = { ...p, n: (p.n || 0) + (it.plans.n || 0), marks: [...(p.marks || []), ...(it.plans.marks || [])] };
    }
  }
  // the doors a type counts: each of its rows is one door, or the number its QTY column states
  for (const it of out) if (it.marks) it.qty = it.rows?.length ? it.rows.reduce((n, r) => n + (Number(r?.scheduled_qty) > 0 ? Number(r.scheduled_qty) : 1), 0) : it.marks.length;
  return out;
}

// The count a schedule item carries into its condition (schedule_row.qty / qty_from) until something is counted on the
// plans: what the schedule says (a QTY column, the doors a type groups), else how many of its tags the Plan Indexer found
// on the plans. {} when neither says (the condition then waits for a count). QA 2026-12-15: DR-A, three doors on the
// schedule, read "needs a quantity" on the estimate.
export function scheduleRowCount(it) {
  const q = Number(it?.qty);
  if (Number.isFinite(q) && q > 0) return { qty: q, qty_from: "schedule" };
  const n = Number(it?.plans?.n);
  if (Number.isFinite(n) && n > 0) return { qty: n, qty_from: "plans" };
  return {};
}

// The count a condition made from a schedule row carries until something is counted on the plans, as the server reads
// it (backend schedule_counts.condition_schedule_count): { n, from: "schedule" | "plans" }, else null. Only a counted
// condition has one; a condition made before Yes wrote schedule_row.qty counts the marks its row groups.
export function conditionScheduleCount(c) {
  if (!c || c.measure_kind !== "count" || !c.schedule_row || typeof c.schedule_row !== "object") return null;
  const q = c.schedule_row.qty;
  if (typeof q === "number" && Number.isFinite(q) && q > 0 && q <= 100000) return { n: q, from: c.schedule_row.qty_from === "plans" ? "plans" : "schedule" };
  const marks = Array.isArray(c.schedule_row.marks) ? c.schedule_row.marks.filter((m) => String(m ?? "").trim()) : [];
  return marks.length ? { n: marks.length, from: "schedule" } : null;
}

// The order a schedule's trade copies offer their codes in, so a code filed under two trades is made under the one it
// is: the server files every wall and ceiling code under Paint as well as its own trade (backend scope_tables
// _column_trades: "GWB" is drywall and paint), and Yes keeps a code's first copy, so Paint goes last. QA 2026-12-15: GWB
// was made a Paint condition and the proposal printed its type as "Paint". Stable otherwise. `hits`: [{ trade, t }].
const CATCH_ALL_TRADES = new Set(["paint"]);
export function orderScheduleCopies(hits) {
  return [...(hits || [])].map((h, i) => [h, i])
    .sort(([a, i], [b, j]) => (CATCH_ALL_TRADES.has(a?.trade) - CATCH_ALL_TRADES.has(b?.trade)) || i - j).map(([h]) => h);
}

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
