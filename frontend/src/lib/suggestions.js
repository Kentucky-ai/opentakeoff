// Suggestions + the save status — the canvas's two "is this in the bid yet?" answers,
// in words a first-time estimator reads without a glossary.
//
// Why: "accept proposed" and "send to scope" were clunky and would confuse new users.
// Two concepts were leaking vocabulary into the bar:
//
//   1. An agent's unreviewed work (origin.reviewed === false) — a shape or a build-up
//      row the app suggested. The server semantics stay exactly as they are (the agent
//      writes a suggestion, a human makes it real); only the words and the reach change.
//      The UI calls it "Suggested by OpenTakeoff", and the verbs are Keep / Dismiss
//      (lib/vocabulary.js).
//
//   2. Send to Scope — already automatic since 2026-09-16 (lib/autosend.js). The
//      button with its unsent count was the last thing asking the estimator to
//      think about it. It becomes a quiet, honest status: "Kept quantities in
//      estimate ✓ 12:04 · 76 AI suggestions to review", "Saving…", or — the one case
//      a person has to act — the held reconcile question, one click away.
//
// UI rewrite 2026-10-30 (audit #2, #4, #23, #24, #25): bulk Keep is per sheet and
// leaves flagged suggestions for a look; a job-wide Keep is summarised before it
// runs (keepAllPlan); every suggestion carries a band, a reason and its source
// (suggestionEvidence); review mode walks a queue grouped by condition (reviewQueue);
// kept and suggested quantities are reported apart (splitQtyText).
//
// Pure (no React, no clock of its own) so scripts/test_suggestions.mjs pins it.
import { lockedSaveStatus } from "./bidLock.js";
import { proposalFlags, proposalMeasure } from "./proposalReview.js";
import { REVIEW } from "./vocabulary.js";
import { tx, appLocale } from "../i18n/index.js";
import { fitLabel, fitQuantity } from "./carryFit.js";

/** An agent's unreviewed proposal — a shape or a build-up row. Same test the
 *  server, the renderer and annReconcile use: origin.reviewed === false exactly. */
export const isSuggestion = (rec) => !!rec && !!rec.origin && rec.origin.reviewed === false;

// natural sheet-key order: "A.pdf#2" before "A.pdf#10"
const byKey = (a, b) => String(a).localeCompare(String(b), undefined, { numeric: true });

const plural = (n, one, many = `${one}s`) => `${n.toLocaleString(appLocale())} ${tx(n === 1 ? one : many)}`;

/** The review flags a suggestion carries (empty for kept work). */
export const suggestionFlags = (s) => (isSuggestion(s) ? proposalFlags(s.origin) : []);
export const isFlagged = (s) => suggestionFlags(s).length > 0;

/**
 * Everything the app has suggested on the WHOLE job, never the visible slice.
 * Returns { shapes, rows, total, flagged, shapeIds, sheets: [{ key, count, flagged }] }
 * with sheets in natural key order (the order an estimator pages through the set).
 * `flagged` counts the suggestions whose own record says to look first
 * (lib/proposalReview.proposalFlags) — bulk Keep leaves those for a person.
 */
export function suggestionSummary(shapes, conditions) {
  const bySheet = new Map();
  const shapeIds = [];
  let flagged = 0;
  for (const s of shapes || []) {
    if (!isSuggestion(s)) continue;
    shapeIds.push(s.id);
    const k = s.sheet_id || "";
    const row = bySheet.get(k) || { key: k, count: 0, flagged: 0 };
    row.count++;
    if (isFlagged(s)) { row.flagged++; flagged++; }
    bySheet.set(k, row);
  }
  let rows = 0;
  for (const c of conditions || []) for (const r of (c && c.buildup) || []) if (isSuggestion(r)) rows++;
  const sheets = [...bySheet.values()].sort((a, b) => byKey(a.key, b.key));
  return { shapes: shapeIds.length, rows, total: shapeIds.length + rows, flagged, shapeIds, sheets };
}

/** The pending suggestions on `keys` whose own record says they are likely existing walls (a renovation sheet where the
 *  plan's marks could not tell new from existing, and the run is drawn as thick as an existing wall): the ids "Dismiss all
 *  existing-looking" removes. The others carry the caution only; nothing is dismissed on its own. */
export function existingLookingIds(shapes, keys) {
  const on = keys instanceof Set ? keys : new Set(keys || []);
  return (shapes || []).filter((s) => isSuggestion(s) && (!on.size || on.has(s.sheet_id)) && s.origin?.existing_check?.status === "warn" && !!s.origin.existing_check.likely_existing).map((s) => s.id);
}

/** What the bar's main button does when nothing here is a takeoff to keep: walk the suggested takeoffs, or, when the only
 *  suggestions are material rows the assistant put on conditions, open the first such condition's materials (the shape
 *  walker would say "Nothing left to review" with "Review 4" on the button: concrete trade check 2026-11-21). */
export function mainReviewTarget(summary, condRows = []) {
  if (summary && !summary.shapes && summary.rows > 0 && condRows.length) return { kind: "rows", condId: condRows[0].id, tag: condRows[0].tag };
  return { kind: "walk" };
}

/** The menu's "every sheet" words: "Keep all 481 suggestions (7 sheets)". Build-up
 *  rows ride in the same count; the parenthetical says where they are. */
export function keepAllLabel(sum) {
  if (!sum || !sum.total) return "";
  const where = [];
  if (sum.sheets.length) where.push(plural(sum.sheets.length, "sheet"));
  if (sum.rows) where.push(plural(sum.rows, "material"));
  return `${REVIEW.keepAll} ${plural(sum.total, "suggestion")}${where.length ? ` (${where.join(", ")})` : ""}`;
}

/**
 * The primary action (audit #2): keep what is on the sheet(s) in front of the
 * estimator — never the whole job — and leave flagged items for a look. The
 * button and the menu read the SAME plan, so their numbers always agree.
 * Returns { ids, flagged, total }: ids = the unflagged suggestions on `keys`.
 */
export function keepHerePlan(shapes, keys) {
  const here = new Set((Array.isArray(keys) ? keys : [keys]).filter(Boolean));
  const ids = [];
  let flagged = 0, total = 0;
  for (const s of shapes || []) {
    if (!isSuggestion(s) || !here.has(s.sheet_id)) continue;
    total++;
    if (isFlagged(s)) flagged++; else ids.push(s.id);
  }
  return { ids, flagged, total };
}

/** "Keep 73 on this sheet" — or, when everything here is flagged, the walk that
 *  answers them one by one. "" when the sheet holds nothing. */
export function keepHereLabel(plan, { sheets = 1 } = {}) {
  if (!plan || !plan.total) return "";
  if (!plan.ids.length) return `${REVIEW.review} ${plan.flagged.toLocaleString(appLocale())} flagged`;
  return `${REVIEW.keep} ${plan.ids.length.toLocaleString(appLocale())} ${sheets > 1 ? tx("on these sheets") : tx("on this sheet")}`;
}

const UNIT_ORDER = ["SF", "LF", "EA"];
const addQty = (q, m) => { if (m.unit && m.qty != null) q[m.unit] = (q[m.unit] || 0) + m.qty; };
/** "1,940 SF · 715 LF · 7 EA" — one part per unit, never summed across units. */
export function qtyText(q) {
  return UNIT_ORDER.filter((u) => q && q[u] > 0)
    .map((u) => `${Math.round(q[u]).toLocaleString(appLocale())} ${u}`).join(" · ");
}

const tagOf = (c) => (c && (c.finish_tag || c.tag || c.name)) || "Unassigned";

/**
 * What a job-wide Keep would do, for the confirmation summary (audit #2): per
 * sheet and per condition quantity, the flagged count, and the ids to keep.
 * Flagged suggestions stay suggested unless `includeFlagged` — a person opts
 * them in explicitly.
 */
export function keepAllPlan(shapes, conditions, { includeFlagged = false } = {}) {
  const condById = new Map((conditions || []).map((c) => [c.id, c]));
  const sheets = new Map(), conds = new Map();
  const keepIds = [];
  let total = 0, flagged = 0;
  for (const s of shapes || []) {
    if (!isSuggestion(s)) continue;
    total++;
    const f = isFlagged(s);
    if (f) flagged++;
    if (!f || includeFlagged) keepIds.push(s.id);
    const m = proposalMeasure(s);
    const tag = tagOf(condById.get(s.condition_id));
    let sh = sheets.get(s.sheet_id);
    if (!sh) { sh = { key: s.sheet_id || "", count: 0, flagged: 0, conds: new Map() }; sheets.set(s.sheet_id, sh); }
    sh.count++; if (f) sh.flagged++;
    let sc = sh.conds.get(s.condition_id);
    if (!sc) { sc = { id: s.condition_id, tag, n: 0, flagged: 0, qty: {} }; sh.conds.set(s.condition_id, sc); }
    sc.n++; if (f) sc.flagged++; addQty(sc.qty, m);
    let cc = conds.get(s.condition_id);
    if (!cc) { cc = { id: s.condition_id, tag, n: 0, flagged: 0, qty: {} }; conds.set(s.condition_id, cc); }
    cc.n++; if (f) cc.flagged++; addQty(cc.qty, m);
  }
  let rows = 0;
  for (const c of conditions || []) for (const r of (c && c.buildup) || []) if (isSuggestion(r)) rows++;
  const sheetList = [...sheets.values()].sort((a, b) => byKey(a.key, b.key)).map((x) => ({ ...x, conds: [...x.conds.values()] }));
  return {
    total, flagged, rows, keepIds, includeFlagged,
    // the sheets something would actually be kept on: the confirmation title counts these, never the listed ones
    keepSheets: sheetList.filter((x) => includeFlagged ? x.count > 0 : x.count > x.flagged).length,
    sheets: sheetList,
    conds: [...conds.values()],
  };
}

/** The job-wide Keep confirmation's title, read off the SAME plan the body lists and the Keep runs (live 2026-11-05:
 *  the title said "1 sheet" over a list of 38 on 2 sheets, then "Keep suggestions on 0 sheets?" when only materials
 *  were left). */
export function keepAllTitle(plan) {
  if (!plan) return "";
  const n = plan.keepIds.length;
  const parts = [];
  if (n) parts.push(`${plural(n, "suggestion")} on ${plural(plan.keepSheets, "sheet")}`);
  if (plan.rows) parts.push(plural(plan.rows, "suggested material"));
  if (!parts.length) return plan.flagged ? tx("Nothing to keep yet: {{plural}} to look at", { plural: plural(plan.flagged, "flagged suggestion") }) : tx("Nothing to keep");
  return `${REVIEW.keep} ${parts.join(" and ")}?`;
}

/** The receipt after a Keep — names what moved, what stayed, and how to take it back. */
export function keptReceipt({ shapes = 0, sheets = 0, rows = 0, flaggedLeft = 0 } = {}) {
  const parts = [];
  if (shapes) parts.push(`${plural(shapes, "shape")} on ${plural(sheets, "sheet")}`);
  if (rows) parts.push(plural(rows, "material"));
  const left = flaggedLeft ? `${plural(flaggedLeft, "flagged suggestion")} still ${flaggedLeft === 1 ? "waits" : "wait"} for you.` : "";
  if (!parts.length) return left ? tx("Nothing kept — {{left}}", { left }) : tx("Nothing left to keep.");
  return tx("Kept {{parts2}} — they're yours now.{{v1}}", { parts2: parts.join(" and "), v1: left ? ` ${left}` : "" });
}

/** Review sheet by sheet: the next sheet (after `current`, wrapping) that still
 *  holds a suggestion. `current` may be an array (side-by-side) — the next sheet
 *  is after the LAST of them. null when nothing is left anywhere else. */
export function nextSuggestionSheet(sum, current) {
  const keys = ((sum && sum.sheets) || []).map((s) => s.key);
  if (!keys.length) return null;
  const cur = (Array.isArray(current) ? current : [current]).filter(Boolean);
  const open = new Set(cur);
  const last = cur.length ? cur.slice().sort(byKey)[cur.length - 1] : "";
  const after = keys.filter((k) => byKey(k, last) > 0 && !open.has(k));
  if (after.length) return after[0];
  const wrap = keys.filter((k) => !open.has(k));
  return wrap.length ? wrap[0] : null;
}

/** Which of `ids` are suggestions — what Enter keeps / the card counts. */
export function selectedSuggestions(shapes, ids) {
  const want = new Set(ids || []);
  return (shapes || []).filter((s) => want.has(s.id) && isSuggestion(s));
}

/**
 * The keyboard contract for a selected suggestion. Enter keeps and Backspace/Delete
 * dismisses — but only when EVERY selected shape is a suggestion and nothing is being
 * drawn: a half-placed polygon owns Enter (finish) and Backspace (drop a point), and
 * a mixed selection's Backspace is the ordinary delete it always was.
 */
export function suggestionKeyAction(key, { selected = 0, suggestions = 0, drafting = false } = {}) {
  if (drafting || !selected || suggestions !== selected) return null;
  if (key === "Enter") return "keep";
  if (key === "Backspace" || key === "Delete") return "dismiss";
  return null;
}

// ── why a suggestion is there (audit #24, #64) ─────────────────────────────────

/** The cited source region a condition's finish comes from: the first document
 *  row (the finish first) whose source names a sheet AND a region. null when the
 *  condition cites none — then nothing about it reads as "Supported". */
export function conditionCitation(cond) {
  const rows = ((cond && cond.buildup) || []).filter((r) => r && r.source && r.source.sheet_id && Array.isArray(r.source.bbox_norm));
  const row = rows.find((r) => r.role === "finish") || rows.find((r) => r.src === "document") || rows[0];
  if (!row) return null;
  const src = row.source;
  return { ...src, ref: src.ref || src.text || "", sheet_label: src.sheet_label || "" };
}

const roomOf = (s) => {
  const v = s.label || (s.origin && s.origin.room_number);
  return v == null ? "" : String(v);
};


/** What found it, in plain words — never a score. */
function foundBy(s) {
  const o = s.origin || {};
  const room = roomOf(s);
  // a mark placed at a schedule row's tag (the Assistant's door / schedule takeoff, origin.sweep.method) was found by its
  // printed tag, not by a symbol the person boxed (doors trade check 2026-11-21: every AI door read "Same symbol as the
  // one you boxed")
  const by = String(o.sweep?.method || "");
  if (by === "schedule_tag" || by === "door_schedule_tag") {
    const tag = String(s.label || "").trim();
    return tag ? tx("Tag {{tag}} read on the sheet, a row of the schedule", { tag }) : tx("Its tag read on the sheet, a row of the schedule");
  }
  if (o.sweep || o.method === "symbol_sweep") return tx("Same symbol as the one you boxed");
  if (o.derived && Array.isArray(o.derived.between_shape_ids)) {
    const [a, b] = String(s.label || "").split("/");
    return a && b ? tx("Where {{a}} meets {{b}}", { a, b }) : tx("Where two floor finishes meet");
  }
  if (o.base_run) return room ? tx("Base around room {{room}}", { room }) : tx("Base around a room");
  if (o.method === "room_binder_v1") return room ? tx("Room {{room}} read on the sheet", { room }) : tx("A room read on the sheet");
  if (o.trace) return tx("Run traced along the drawn line");
  if (o.carried && o.flagged_for_revision) {
    // a takeoff carried onto a re-issued sheet that crosses changed linework (slip-sheet, revisions P1)
    // "A2.1 clinic_bid_set p.3", never "clinic_bid_set#3" (verify-a H02 replay)
    const fm = String(o.carried.from_sheet || "").match(/^(.*?)(?:\.pdf)?(?:#(\d+))?$/i);
    const from = fm?.[1] ? [o.carried.from_sheet_no, `${fm[1]} p.${fm[2] || 1}`].filter(Boolean).join(" ") : "";
    const head = tx("{{v1}}: carried from {{v2}}{{v3}}", { v1: o.review_reason || tx("Check after revision"), v2: from || tx("the earlier sheet"), v3: room ? " " + tx("(room {{room}})", { room }) : "" });
    // the re-fit's state and quantity (plan 2.6): "re-fitted to the new walls · 416 SF (was 320)"
    if (o.refit?.state) return [head, fitLabel(o.refit.state), fitQuantity(s)].filter(Boolean).join(" · ");
    return head;
  }
  if (o.replaces_shape_id) {
    // an agent fix to a kept shape (audit #27): the quantity before and after, and why
    const before = Number(o.agent_correction?.before?.computed?.area_sf), after = Number(s.computed?.area_sf);
    const sf = (v) => `${Math.round(v).toLocaleString(appLocale())} SF`;
    const delta = Number.isFinite(before) && Number.isFinite(after) ? `: ${sf(before)} → ${sf(after)}` : "";
    const why = o.agent_correction?.reason ? ` (${o.agent_correction.reason})` : "";
    return tx("A fix to your kept {{v1}}{{delta}}{{why}}", { v1: room ? `room ${room}` : "shape", delta, why });
  }
  if (s.measure_role === "count") return tx("A symbol found on the sheet");
  if (s.measure_role === "linear" || s.measure_role === "surface_area") return tx("A run found on the sheet");
  return room ? tx("Room {{room}} outlined from the drawing", { room }) : tx("Outlined from the drawing");
}

/**
 * Band, reason and source for one suggestion (audit #24, #64):
 *   band      "review" when its own record raises a flag, "supported" only when
 *             its condition cites a source region, otherwise "unchecked"
 *             ("Saved — not checked against the drawing") — never a percentage;
 *   reason    "Room 105 → A631 legend · CPTT-1";
 *   citation  the source region for SourcePeek (null when none is cited).
 */
export function suggestionEvidence(shape, conditions) {
  if (!shape) return null;
  const cond = (conditions || []).find((c) => c.id === shape.condition_id) || null;
  const flags = proposalFlags(shape.origin || {});
  const citation = conditionCitation(cond);
  const tag = tagOf(cond);
  const why = foundBy(shape);
  // a takeoff carried across a revision comes from the person's own earlier takeoff, not a schedule: no citation to miss
  const carried = !!(shape.origin?.carried && shape.origin?.flagged_for_revision);
  const reason = citation ? `${why} → ${citation.ref || `${citation.sheet_label} · ${tag}`}` : carried ? `${why} → ${tag}` : tx("{{why}} → {{tag}} (no schedule row cited)", { why, tag });
  const band = flags.length ? "review" : citation ? "supported" : "unchecked";
  return { band, flags, reason, citation, tag };
}

// ── review mode (audit #25) ────────────────────────────────────────────────────

const anchorOf = (s) => {
  const v = s.verts_norm || [];
  if (!v.length) return [0, 0];
  let x = 0, y = 0;
  for (const p of v) { x += p[0]; y += p[1]; }
  return [x / v.length, y / v.length];
};

/**
 * The review walk: suggestions grouped by condition (condition order), each group
 * with its count, flagged count and per-unit quantity; inside a group, sheet by
 * sheet and top-to-bottom, left-to-right on the sheet — the order an estimator's
 * eye moves. `condId` filters to one condition (the ?review= link), `sheetKeys`
 * to the sheets on screen. Returns { groups, items } (items = the flat walk).
 */
export function reviewQueue(shapes, conditions, { condId = "", sheetKeys = null } = {}) {
  const only = sheetKeys ? new Set(sheetKeys) : null;
  const order = new Map((conditions || []).map((c, i) => [c.id, i]));
  const byCond = new Map();
  for (const s of shapes || []) {
    if (!isSuggestion(s)) continue;
    if (condId && s.condition_id !== condId) continue;
    if (only && !only.has(s.sheet_id)) continue;
    const list = byCond.get(s.condition_id) || [];
    list.push(s);
    byCond.set(s.condition_id, list);
  }
  const condById = new Map((conditions || []).map((c) => [c.id, c]));
  const groups = [...byCond.entries()]
    .sort((a, b) => (order.get(a[0]) ?? 1e9) - (order.get(b[0]) ?? 1e9))
    .map(([id, list]) => {
      const cond = condById.get(id) || null;
      list.sort((a, b) => {
        const k = byKey(a.sheet_id, b.sheet_id);
        if (k) return k;
        const [ax, ay] = anchorOf(a), [bx, by] = anchorOf(b);
        return Math.abs(ay - by) > 0.02 ? ay - by : ax - bx;
      });
      const qty = {};
      let flagged = 0;
      for (const s of list) { addQty(qty, proposalMeasure(s)); if (isFlagged(s)) flagged++; }
      return { id, tag: tagOf(cond), color: (cond && cond.color) || "", items: list, flagged, qty };
    });
  return { groups, items: groups.flatMap((g) => g.items) };
}

/** Conditions that hold suggestions and nothing kept: the ones the app made up on
 *  its own. They stay out of the condition list until review is opened (audit #23). */
/** The Assistant's own conditions (created_via "assistant", backend _mark_assistant_made) a dismissal just left with no
 *  takeoff at all: [] unless one of the `dismissed` shapes was the last on such a condition. Then every empty one the
 *  Assistant made, so one click clears them (doors trade check 2026-11-21: ten "DR-..." conditions stayed empty). */
export function emptiedAssistantConditions(conditions, shapes, dismissed) {
  const gone = new Set((dismissed || []).map((s) => s.id));
  const used = new Set((shapes || []).filter((s) => !gone.has(s.id)).map((s) => s.condition_id));
  const empty = (conditions || []).filter((c) => c && c.created_via === "assistant" && !used.has(c.id));
  const emptied = new Set((dismissed || []).map((s) => s.condition_id));
  return empty.some((c) => emptied.has(c.id)) ? empty : [];
}

/** "Remove 10 empty conditions the Assistant made" */
export const removeEmptyAssistantLabel = (n) => tx("Remove {{n}} empty condition{{v1}} the Assistant made", { n, v1: n === 1 ? "" : "s" });

export function suggestedOnlyConditionIds(shapes) {
  const pending = new Set(), kept = new Set();
  for (const s of shapes || []) (isSuggestion(s) ? pending : kept).add(s.condition_id);
  return new Set([...pending].filter((id) => !kept.has(id)));
}

/** "OpenTakeoff suggested 76 takeoffs on A101 · 7 new conditions" — the one
 *  announcement for work that arrived while the estimator was busy (audit #23). */
export function arrivalAnnouncement({ shapes = 0, rows = 0, sheets = [], conditions = 0, checks = 0 } = {}) {
  // `checks`: of `shapes`, the ones the person's own slip-sheet carried onto a re-issued sheet across changed
  // linework — theirs to check, not something OpenTakeoff suggested (docs/design/REVISION_OVERLAY.md)
  const checked = Math.min(checks, shapes);
  const rest = shapes - checked;
  if (!rest && !rows && !checked) return "";
  const where = sheets.length ? ` on ${sheets[0]}${sheets.length > 1 ? ` and ${plural(sheets.length - 1, "more sheet")}` : ""}` : "";
  const check = checked ? `${plural(checked, "takeoff")} ${checked === 1 ? "needs" : "need"} a check after the revision` : "";
  if (!rest && !rows) return check;
  const what = [rest ? `${plural(rest, "takeoff")}${where}` : "", rows ? plural(rows, "material") : ""].filter(Boolean).join(" and ");
  return [check, `OpenTakeoff suggested ${what}${conditions ? ` · ${plural(conditions, "new condition")}` : ""}`].filter(Boolean).join(" · ");
}

/** The rail's readout split in two (audit #4): what is kept, and what is only
 *  suggested — "0 SF kept · 1,940 SF suggested". `kept` / `suggested` are the
 *  already-formatted quantity strings ("" for none). */
export function splitQtyText(kept, suggested, zero = "0 SF") {
  if (!suggested) return { kept, suggested: "" };
  return { kept: `${kept || zero} kept`, suggested: `${suggested} suggested` };
}

// ── material rows undo together with their shapes (audit #2) ──────────────────

/** The build-up arrays that changed between two condition lists, keyed by
 *  condition id: what an undo puts back and what a redo re-applies. */
export function buildupDiff(before, after) {
  const prev = new Map((before || []).map((c) => [c.id, c]));
  const out = { before: {}, after: {} };
  for (const c of after || []) {
    const p = prev.get(c.id);
    if (!p || p.buildup === c.buildup) continue;
    if (JSON.stringify(p.buildup || []) === JSON.stringify(c.buildup || [])) continue;
    out.before[c.id] = p.buildup || [];
    out.after[c.id] = c.buildup || [];
  }
  return out;
}

/** Swap `from` → `to` on every condition whose build-up still reads exactly `from`
 *  (a condition edited since is left alone and reported). Pure. */
export function swapBuildup(conds, from, to) {
  let restored = 0, skipped = 0;
  const next = (conds || []).map((c) => {
    if (!(c.id in (from || {}))) return c;
    if (JSON.stringify(c.buildup || []) !== JSON.stringify(from[c.id])) { skipped++; return c; }
    restored++;
    return { ...c, buildup: to[c.id] };
  });
  return { conds: restored ? next : conds, restored, skipped };
}

/** "12:04 PM" in the viewer's clock — a receipt time, not a timestamp. */
export function clockLabel(iso) {
  const d = new Date(iso);
  if (!iso || Number.isNaN(d.getTime())) return "";
  const h = d.getHours(), m = d.getMinutes();
  return `${((h + 11) % 12) + 1}:${String(m).padStart(2, "0")} ${h < 12 ? "AM" : "PM"}`;
}

/** The newest committed_at on any condition — the last time the estimate got the
 *  canvas's numbers, so a reopened canvas can say when it last saved before it has
 *  sent anything itself. */
export function lastSentAt(conditions) {
  let best = "";
  for (const c of conditions || []) if (c && c.committed_at && String(c.committed_at) > best) best = String(c.committed_at);
  return best;
}

/**
 * The status that replaced the Send to Scope button. One of:
 *   ask   — a held reconcile question (the only case a person must act): Answer
 *   error — the last send failed: Retry
 *   busy  — a send is in flight, unsent work is waiting for the edits to settle,
 *           or nothing is kept yet (muted: there is nothing in the estimate to tick)
 *   ok    — every KEPT quantity is in the estimate, with the time it got there
 * `held` is the list of finish tags whose send is waiting on the question.
 * `pending` = suggestions not yet kept (never in the estimate), `kept` = kept
 * shapes on the job (null when the caller does not know) — audit #4: the status
 * never says "saved" over quantities that are not in the bid.
 */
// `owed`: unsent conditions THIS canvas will send on its own (collab: only this person's, lib/autosend.js
// ownedConditionIds). `others`: teammates' unsent conditions — theirs to send, so never "Saving…" here (FINAL2 run: every
// editor's header read "Saving…" forever over a teammate's unsent work); a calm note with a Send instead.
// `saveFailed`: the canvas's own save of the drawing (shapes, scales) is failing and retrying. That is the truth the person
// needs first: the footer already says "Not saved", so this line must not say "Saving…" over it.
export function sendStatus({ committing = false, reconcileOpen = false, owed = 0, held = null, failed = "", sentAt = "", locked = false, pending = 0, kept = null, others = 0, saveFailed = "", saveFailedDetail = "", reviewedKept = 0, reviewedDismissed = 0 } = {}) {
  if (saveFailed) return { tone: "error", text: saveFailed, action: null, ...(saveFailedDetail ? { detail: saveFailedDetail } : {}) };
  if (reconcileOpen) return { tone: "ask", text: tx("Answer the question to finish saving"), action: null };
  if (committing) return { tone: "busy", text: tx("Saving…"), action: null };
  // a submitted bid never reads "Saving…" — nothing is being saved to its estimate (lib/bidLock.js)
  if (locked) return lockedSaveStatus(owed);
  if (held && held.length) {
    const who = held.slice(0, 2).join(", ") + (held.length > 2 ? ` +${held.length - 2}` : "");
    return { tone: "ask", text: tx("1 question before {{who}} is in the estimate", { who }), action: "answer", actionLabel: tx("Answer") };
  }
  if (failed) return { tone: "error", text: tx("Not saved to the estimate"), action: "retry", actionLabel: tx("Retry"), detail: failed };
  // takeoff this person changed that is not in the estimate yet: it goes in a few seconds after they stop editing. Said as what it is,
  // not as "Saving…" (the takeoff itself is saved; a status that reads "Saving…" for as long as an estimate send waits looks stuck)
  if (owed > 0) return { tone: "busy", text: tx("Takeoff changed, not in the estimate yet"), short: tx("Not in estimate yet"), action: null,
    detail: tx("Your takeoff is saved. It goes into the estimate a few seconds after you stop editing.") };
  if (others > 0) {
    return { tone: "note", text: tx("Teammates' changes to {{plural}} not sent yet", { plural: plural(others, "item") }), short: `${plural(others, "teammate edit")} unsent`,
      action: "send", actionLabel: tx("Send"),
      detail: tx("A teammate's canvas sends their own work a few seconds after they stop editing. Send puts {{v1}} in the estimate now, credited to whoever measured {{v2}}.", { v1: others === 1 ? "it" : "them", v2: others === 1 ? "it" : "them" }) };
  }
  // Review progress, said as progress (a "not included" count read like lost work). N = every AI suggestion on the job:
  // still waiting + kept + dismissed. `reviewedKept`/`reviewedDismissed` come from the canvas (accepted AI shapes, rejection tombstones).
  const reviewed = Math.max(0, reviewedKept) + Math.max(0, reviewedDismissed);
  const total = pending + reviewed;
  const nf = (n) => n.toLocaleString(appLocale());
  const toReview = pending ? tx("{{count}} AI suggestion{{v1}} to review", { count: nf(pending), v1: pending === 1 ? "" : "s" }) : "";
  const partial = pending && reviewed ? tx("{{done}} of {{total}} reviewed", { done: nf(reviewed), total: nf(total) }) : "";
  const allDone = !pending && reviewed ? tx("All {{total}} reviewed", { total: nf(total) }) : "";
  const progress = partial || toReview || allDone;
  const out = progress ? ` · ${progress}` : "";
  const shortOut = progress ? ` · ${partial || allDone || tx("{{count}} to review", { count: nf(pending) })}` : "";
  if (kept === 0) {
    const keptN = Math.max(0, reviewedKept);
    const line = pending ? (partial ? tx("{{partial}} · {{kept}} kept", { partial, kept: nf(keptN) }) : toReview)
      : reviewed ? tx("All {{total}} reviewed · {{kept}} kept", { total: nf(total), kept: nf(keptN) }) : "";
    // idle: nothing measured or suggested yet; the top bar shows no status for it (owner 2026-12-13: "we dont need the
    // weird nothing kept yet"), the project's name sits alone on the bar's line
    return { tone: "busy", idle: !line, text: line || tx("Nothing kept yet"), short: line ? (pending ? progress : line) : tx("Nothing kept yet"), action: null,
      detail: pending ? tx("Suggestions reach the estimate only once you keep them.") : tx("Kept takeoff reaches the estimate a few seconds after you stop editing.") };
  }
  const t = clockLabel(sentAt);
  return { tone: "ok", text: tx("Kept quantities in estimate ✓{{v1}}{{out}}", { v1: t ? ` ${t}` : "", out }), short: tx("In estimate ✓{{shortOut}}", { shortOut }), action: null,
    ...(pending ? { detail: tx("Only kept takeoff is in the estimate{{v1}}. {{plural}} {{v2}} left out until you keep {{v3}}.", { v1: t ? " " + tx("(saved {{t}})", { t }) : "", plural: plural(pending, "suggestion"), v2: pending === 1 ? "is" : "are", v3: pending === 1 ? "it" : "them" }) } : {}) };
}

// A review-mode row's name (plumbing trade check 2026-11-21: a count marker labelled with its keynote mark "1" read
// "Room 1"). A room outline with a number is that room; anything else is its condition tag, sheet and number in the
// group ("WC-1 · P103 #4"), or its own label when the label says more than the tag. One function with the doors check's
// rule for marks placed at a schedule tag.
/** One suggestion named in the Keep / Dismiss note ("Kept {{name}} — it's in the estimate."). Only a room outline is a
 *  "Room": a duct run labelled with its size read "Kept Room 12x10" (HVAC live test 2026-12-14). A label the condition's
 *  tag already says ("12x10" under "Supply duct 12x10") names it by the tag alone. */
export function reviewShapeName(s, tag = "") {
  const label = String(s?.label ?? "").trim();
  if (!label) return tag || tx("the suggestion");
  const outline = /area|room/.test(String(s?.measure_role || "floor_area"));
  if (outline && /^\d/.test(label)) return `${tx("Room")} ${label}${tag ? ` (${tag})` : ""}`;
  if (tag && (tag === label || tag.includes(label.replace(/\s*\(check\)$/, "")))) return tag;
  return `${label}${tag ? ` (${tag})` : ""}`;
}

export function reviewRowLabel(s, tag, n, sheet = "") {
  const label = String(s?.label ?? "").trim();
  const at = sheet ? ` · ${sheet}` : "";
  const outline = /area|room|surface/.test(String(s?.measure_role || ""));
  if (label && outline && /^\d/.test(label)) return tx("Room {{label}}{{at}}", { label, at });
  // a count placed at a printed schedule tag is that tag ("Tag 118": a door mark at schedule row 118 read "Room 118",
  // doors trade check 2026-11-21); a count's keynote number is not (plumbing)
  if (label && s?.origin?.sweep && /^\d/.test(label)) return tx("Tag {{label}}{{at}}", { label, at });
  if (label && !/^\d/.test(label) && label !== tag) return `${label}${at}`;
  return `${tag}${at} #${n}`;
}
