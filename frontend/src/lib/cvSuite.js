// One suite screen for every computer-vision model (owner 2026-12-01): the open-source Doors suite's layout
// (components/CvSuitePanel.jsx) with a per-model adapter. An adapter says what an item is, its type key (the colour on
// the plan and in the schedule or legend), how it is measured (count / LF / SF) and which schedule or legend it links
// to; it turns that model's reading into one SuiteView the panel renders:
//
//   { kind, title, status, summary: {countText, matched, matchedText}, add: {n, label, ready, disabled},
//     items: [{id, color, dim, label, cells: [..], status: "question" | "out" | "counted", confidence, plan: {...}}],
//     unplaced: [{key, label, cells, color}], questions: [{id, kind, tag, text, why, answers, item?, row?}],
//     answeredLabel(q), allColumns, types: {tab, note, list: [{key, title, sub, body, color, rows}]},
//     rows: {tab, note, list: [{key, label, sub, placed, color}]}, card(itemId) }
//
// Doors (free, the open-source lib/os/doorSuite.ts, verbatim) and the paid Kentucky AI plan models (windows, walls,
// floors: backend project_record/model_suites.py) are the adapters below. Pure: no React, no DOM.
import { buildDoorSuite, countLine, DOOR_KIND_LABEL, DOOR_NEUTRAL, DOOR_SET_COLORS, doorSetColor, feetInches,
  estimateGroups, openingLine, doorCenter } from "./os/doorSuite.ts";
import { matchTagsToDoors } from "./doorMarker.js";
import { tx } from "../i18n/index.js";

export { DOOR_NEUTRAL };
export const MISSING = "#d97706";            // a schedule row with no item found on the plan: dashed amber
export const DOOR_EXISTING = "#64748b";      // existing to remain door: dashed slate blue-grey with ETR badge

/** A type key's colour by its place in the order (the Doors suite's palette, for every model). */
export const typeColor = (key, order) => (key ? doorSetColor(String(key).toUpperCase(), order) : DOOR_NEUTRAL);
export const sortKeys = (keys) => [...new Set(keys.filter(Boolean).map((k) => String(k).toUpperCase()))]
  .sort((a, b) => (parseFloat(a) - parseFloat(b)) || a.localeCompare(b, undefined, { numeric: true }));
export { DOOR_SET_COLORS };

/** The model's confidence as the panel shows it: "94%". */
export const pct = (score) => (Number.isFinite(Number(score)) ? `${Math.round(Number(score) * 100)}%` : null);
export const band = (score) => (!Number.isFinite(Number(score)) ? null : score >= 0.75 ? "high" : score >= 0.5 ? "medium" : "low");

// ── the canvas frame ────────────────────────────────────────────────────────────────────────────────────────────────
/** An unrotated page point (door reads) → a fraction of the sheet as the canvas shows it (the page's rotation applied). */
export function pageToFrac(rd, [x, y]) {
  const { rot = 0, w0, h0 } = rd;
  const [X, Y, W, H] = rot === 90 ? [h0 - y, x, h0, w0] : rot === 180 ? [w0 - x, h0 - y, w0, h0] : rot === 270 ? [y, w0 - x, h0, w0] : [x, y, w0, h0];
  return [X / W, Y / H];
}

/** A door's drawing in sheet fractions: each leaf's swing (hinge → tip, then the arc), the jamb line, a box for a door
 *  with no swing, its centre and reach — the open-source canvas's door overlay, in fractions. */
export function doorShape(rd, d) {
  const leaves = d.leaves.map((l) => {
    const h = l.hinge, t = l.tip, r = l.radiusPt, sw = (l.sweepDeg || 90) * Math.PI / 180;
    const a0 = Math.atan2(t[1] - h[1], t[0] - h[0]);
    const ends = [1, -1].map((sg) => [h[0] + r * Math.cos(a0 + sg * sw), h[1] + r * Math.sin(a0 + sg * sw)]);
    const inBox = (q) => q[0] >= d.box[0] - r * 0.15 && q[0] <= d.box[2] + r * 0.15 && q[1] >= d.box[1] - r * 0.15 && q[1] <= d.box[3] + r * 0.15;
    const e = ends[inBox(ends[0]) || !inBox(ends[1]) ? 0 : 1];
    return { hinge: pageToFrac(rd, h), tip: pageToFrac(rd, t), end: pageToFrac(rd, e) };
  });
  const jamb = openingLine(d).map((q) => pageToFrac(rd, q));
  const box = d.added && !d.leaves.length ? [[d.box[0], d.box[1]], [d.box[2], d.box[1]], [d.box[2], d.box[3]], [d.box[0], d.box[3]]].map((q) => pageToFrac(rd, q)) : null;
  const c = doorCenter(d);
  const at = pageToFrac(rd, [c.x, c.y]);
  const a = pageToFrac(rd, [d.box[0], d.box[1]]), b = pageToFrac(rd, [d.box[2], d.box[3]]);
  return { leaves, jamb, box, at, reach: pageToFrac(rd, [c.x + c.r, c.y]), bbox: [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])] };
}

// Words read through tx() at render: the confidence bands, the door detector's kinds (lib/os DOOR_KIND_LABEL), the
// doors' answers (lib/os ANSWERS) and the models' answers.
// i18n: translate values
export const SUITE_WORDS = { high: "high", medium: "medium", low: "low", opening: "Cased opening", sliding: "Sliding door",
  pocket: "Pocket door", bifold: "Bifold door", overhead: "Overhead door", swing: "Swing door", door: "Door",
  a1: "It's a door, count it", a2: "Not a door, leave it out", a3: "Existing, leave it out", a4: "Count it as a new door",
  a5: "Not on this sheet, check another", a6: "Not in this scope, leave it out", a7: "Ask the architect",
  a8: "Count it as a pair, as drawn", a9: "Count it as a single, as scheduled", a10: "Count it as a single, as drawn",
  a11: "Count it as a pair, as scheduled", m1: "Not in this phase, leave out", m2: "It is there, I'll mark it",
  m3: "Use the plan count", m4: "Use the schedule's quantity", m5: "I'll type them", m6: "Count it", m7: "Not a wall, leave out",
  m8: "Not a floor area, leave out", m9: "Not a window, leave out" };

// ── doors (free: the open-source Doors suite) ───────────────────────────────────────────────────────────────────────
// i18n: translate values
const QUESTION_TAG = { withheld: "Not sure it's a door", untagged: "Door with no number", unplaced: "Scheduled, not found",
  hardware: "Hardware set", pair: "Pair or single", ambiguous: "Which tag?" };

function scheduledLabel(r) {
  const pair = /\b[A-Z]{1,3}\s?2$/.test((r.doorType || "").split(",")[0].trim()) || /^[6-9]'/.test(r.width || "");
  return [pair ? tx("Pair") : tx("Single"), r.width && `${r.width} × ${r.height}`, r.hwSet && tx("set {{set}}", { set: r.hwSet })].filter(Boolean).join(" · ");
}

/** The door-set order: the spec's sets, then any set only the schedule names. */
export function doorSetOrder(docs) {
  return sortKeys([...(docs?.sets || []).map((s) => s.set), ...(docs?.schedule?.rows || []).map((r) => r.hwSet)]);
}

/** The Doors suite's view of one sheet (lib/os/doorSuite.ts buildDoorSuite) from the free reads, with the answers. */
// ONE door view (owner 2026-12-03): with the Plan Indexer the panel shows the Assistant's door takeoff (read.takeoff, the
// backend's doors_windows_takeoff result: its schedule rows, where each tag sits, the existing and walk-in doors it
// leaves out); free, it lists the doors drawn on the plan with no schedule matching at all.
const CHECK_ANSWERS = ["Count it as a new door", "Existing, leave it out"];

/** The takeoff's doors laid on the drawn doors: each tag (and walk-in door) paired with its drawn door, nearest first. */
function withTakeoff(v, read, answers) {
  const t = read.takeoff;
  const sheet = read.sheet || "";
  const boxes = v.openings.map((o) => (read.doors[o.door] ? doorShape(read, read.doors[o.door]).bbox : null));
  const marks = Object.entries(t.located || {}).flatMap(([m, ats]) => (ats || []).map((at) => [m, at]));
  const pts = [...marks.map(([, at]) => at), ...(t.walkin || [])];
  const hit = matchTagsToDoors(pts, boxes);
  const byBox = new Map();
  hit.forEach((b, i) => { if (b) byBox.set(b, i < marks.length ? { mark: marks[i][0] } : { walkin: true }); });
  const existing = new Set(t.existing || []);
  const locatedBoxes = t.located_boxes || {};
  const isPairSize = (sizeOrW, doorType = "") => /^[5-9]'|\b(?:pr|pair)\b/i.test(String(sizeOrW || "")) || /\b[A-Z]{1,3}\s?2$/.test(String(doorType || "").split(",")[0].trim());
  const boxUnion = (a, b) => [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[2], b[2]), Math.max(a[3], b[3])];
  const boxesAbut = (a, b) => {
    if (!a || !b) return false;
    const aw = a[2] - a[0], ah = a[3] - a[1], bw = b[2] - b[0], bh = b[3] - b[1];
    if (Math.abs(aw - bw) > 0.45 * Math.max(aw, bw) || Math.abs(ah - bh) > 0.45 * Math.max(ah, bh)) return false;
    const vAlign = Math.abs(a[0] - b[0]) <= 0.4 * Math.max(aw, bw) && Math.abs(a[2] - b[2]) <= 0.4 * Math.max(aw, bw);
    const vTouch = Math.min(Math.abs(a[3] - b[1]), Math.abs(b[3] - a[1])) <= 0.3 * Math.max(ah, bh);
    const hAlign = Math.abs(a[1] - b[1]) <= 0.4 * Math.max(ah, bh) && Math.abs(a[3] - b[3]) <= 0.4 * Math.max(ah, bh);
    const hTouch = Math.min(Math.abs(a[2] - b[0]), Math.abs(b[2] - a[0])) <= 0.3 * Math.max(aw, bw);
    return (vAlign && vTouch) || (hAlign && hTouch);
  };
  // If a double door (pair in schedule) matched only ONE leaf of a split pair in read.doors, merge its abutting
  // unmatched twin leaf into the same opening so the bounding box covers both doubles together.
  const absorbedIdx = new Set();
  const mergedPlanByIdx = new Map();
  v.openings.forEach((o, i) => {
    const got = byBox.get(boxes[i]);
    if (!got?.mark || o.pair || absorbedIdx.has(i)) return;
    const sched = existing.has(got.mark) ? t.existing_rows?.[got.mark] : t.rows?.[got.mark];
    const lb = locatedBoxes[got.mark];
    if (!isPairSize(sched?.size, sched?.type) && !lb?.pair) return;
    // First look for an adjacent unmatched single-leaf drawn door to merge
    let twin = -1, twinDist = Infinity;
    for (let j = 0; j < v.openings.length; j++) {
      if (j === i || absorbedIdx.has(j) || byBox.has(boxes[j]) || v.openings[j].pair) continue;
      if (!boxesAbut(boxes[i], boxes[j])) continue;
      const d = Math.hypot((boxes[i][0] + boxes[i][2] - boxes[j][0] - boxes[j][2]) / 2, (boxes[i][1] + boxes[i][3] - boxes[j][1] - boxes[j][3]) / 2);
      if (d < twinDist) { twinDist = d; twin = j; }
    }
    if (twin >= 0 && read.doors[o.door] && read.doors[v.openings[twin].door]) {
      absorbedIdx.add(twin);
      const sA = doorShape(read, read.doors[o.door]);
      const sB = doorShape(read, read.doors[v.openings[twin].door]);
      const ubox = boxUnion(sA.bbox, sB.bbox);
      mergedPlanByIdx.set(i, {
        kind: "door",
        leaves: [...(sA.leaves || []), ...(sB.leaves || [])],
        jamb: sA.jamb && sB.jamb ? [sA.jamb[0], sB.jamb[1]] : (sA.jamb || sB.jamb),
        at: [(ubox[0] + ubox[2]) / 2, (ubox[1] + ubox[3]) / 2],
        reach: [ubox[2], (ubox[1] + ubox[3]) / 2],
        bbox: ubox,
      });
    } else if (lb?.pair && lb.bbox && boxes[i]) {
      const sA = read.doors[o.door] ? doorShape(read, read.doors[o.door]) : null;
      const ubox = boxUnion(boxes[i], lb.bbox);
      mergedPlanByIdx.set(i, {
        kind: "door",
        leaves: sA?.leaves || [],
        jamb: sA?.jamb || null,
        at: [(ubox[0] + ubox[2]) / 2, (ubox[1] + ubox[3]) / 2],
        reach: [ubox[2], (ubox[1] + ubox[3]) / 2],
        bbox: ubox,
      });
    }
  });
  const questions = [];
  const makeExistingRow = (mark) => {
    const er = t.existing_rows?.[mark] || null;
    const [ew, eh] = String(er?.size || "").split(/\s*x\s*/i);
    const erRow = er ? { mark, width: ew || "", height: eh || "", doorType: er.type && er.type !== "-" ? er.type : "",
      frame: er.frame || "", material: er.material || "", hwSet: er.hw_set || "", hand: er.hand || "" } : null;
    return { er, erRow };
  };
  const openings = [];
  v.openings.forEach((o, i) => {
    if (absorbedIdx.has(i)) return;
    const got = byBox.get(boxes[i]);
    const mergedPlan = mergedPlanByIdx.get(i) || null;
    const base = { ...o, mark: null, row: null, why: null, ...(mergedPlan ? { pair: true, leaves: Math.max(2, o.leaves || 1), tagPlan: mergedPlan } : {}) };
    if (got?.walkin) { openings.push({ ...base, leftOut: true, why: "Walk-in box door (by the equipment vendor): left out" }); return; }
    // an existing-to-remain row (from explicit schedule remarks or renovation E/EX mark prefix): preserve its schedule
    // row details so the panel shows size/material/hardware, keep it visibly marked ETR on the plan, and exclude it from
    // the new-openings count unless the estimator explicitly clicks Keep.
    if (got?.mark && existing.has(got.mark)) {
      const { er, erRow } = makeExistingRow(got.mark);
      const keptByUser = !!answers[keepId(sheet, o.door)];
      openings.push({ ...base, mark: got.mark, row: erRow, existing: true, existingReason: er?.reason || null, leftOut: !keptByUser,
        why: er?.reason ? `Existing to remain (${er.reason})` : "Existing to remain (schedule row {{mark}}): not in new count" });
      return;
    }
    const r = got?.mark && t.rows?.[got.mark];
    if (r) {
      const [width, height] = String(r.size || "").split(/\s*x\s*/i);
      openings.push({ ...base, mark: r.mark, row: { mark: r.mark, width: width || "", height: height || "", doorType: r.type, frame: r.frame, material: r.material, hand: r.hand } });
      return;
    }
    const id = `untagged:${i}`;
    // Keep / Dismiss on the door's row answers its question (owner 2026-12-04: a kept door was still counted as asked)
    const a = answers[id] || (answers[keepId(sheet, o.door)] ? CHECK_ANSWERS[0] : answers[dismissId(sheet, o.door)] ? CHECK_ANSWERS[1] : undefined);
    if (!a) questions.push({ id, kind: "untagged", door: o.door, text: "A drawn door with no tag from the door schedule.", why: o.drawnFt != null && o.drawnFt < 2.67 ? "Narrow swing (under 32\"): stall, cabinet or gate?" : "No schedule tag at this door", answers: CHECK_ANSWERS });
    openings.push({ ...base, mark: got?.mark || null, leftOut: o.leftOut || a !== CHECK_ANSWERS[0] });
  });
  // Located schedule doors (new OR existing-to-remain) whose swing wasn't picked up by the vector arc detector
  // (e.g. double doors, sliding/pocket/recessed openings, or screened existing swings): prefer the exact vector
  // swing / combined twin-leaf pair box from located_boxes, else place a pair- or single-sized box at the tag.
  const validBoxes = boxes.filter(Boolean);
  const med = (arr, fallback) => {
    if (!arr.length) return fallback;
    const s = [...arr].sort((a, b) => a - b);
    return s[Math.floor(s.length / 2)];
  };
  const hw = Math.max(0.006, Math.min(0.018, med(validBoxes.map((b) => (b[2] - b[0]) / 2), 0.01)));
  const hh = Math.max(0.006, Math.min(0.018, med(validBoxes.map((b) => (b[3] - b[1]) / 2), 0.01)));
  let nextDoor = openings.reduce((mx, o) => Math.max(mx, (typeof o.door === "number" ? o.door : -1) + 1), read.doors?.length || 0);
  marks.forEach(([mark, at], i) => {
    if (hit[i] || !Array.isArray(at) || at.length < 2) return;
    if (/^drawn\s+\d+$/i.test(mark) && validBoxes.some((b) => Math.hypot((b[0] + b[2]) / 2 - at[0], (b[1] + b[3]) / 2 - at[1]) < 0.025)) return;
    const isExisting = existing.has(mark);
    const r = t.rows?.[mark];
    if (!isExisting && !r) return;
    const doorIdx = nextDoor++;
    const lb = locatedBoxes[mark];
    const sched = isExisting ? t.existing_rows?.[mark] : r;
    const pair = Boolean(lb?.pair || isPairSize(sched?.size, sched?.type));
    const bbox = lb?.bbox?.length === 4
      ? lb.bbox
      : [Math.max(0, at[0] - hw * (pair ? 1.5 : 1)), Math.max(0, at[1] - hh * (pair ? 1.5 : 1)),
        Math.min(1, at[0] + hw * (pair ? 1.5 : 1)), Math.min(1, at[1] + hh * (pair ? 1.5 : 1))];
    const center = [(bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2];
    const tagPlan = { kind: "door", leaves: [], jamb: null, at: center, reach: [bbox[2], center[1]], bbox };
    if (isExisting) {
      const { er, erRow } = makeExistingRow(mark);
      const keptByUser = !!answers[keepId(sheet, doorIdx)];
      openings.push({
        door: doorIdx, mark, row: erRow, pair, leaves: pair ? 2 : 1, existing: true, existingReason: er?.reason || null,
        leftOut: !keptByUser, hidden: false, withheld: false, tagPlan,
        why: er?.reason ? `Existing to remain (${er.reason})` : "Existing to remain (schedule row {{mark}}): not in new count",
      });
      return;
    }
    const [width, height] = String(r.size || "").split(/\s*x\s*/i);
    openings.push({
      door: doorIdx, mark: r.mark || mark, pair, leaves: pair ? 2 : 1, leftOut: false, hidden: false, withheld: false, tagPlan,
      row: { mark: r.mark || mark, width: width || "", height: height || "", doorType: r.type, frame: r.frame, material: r.material, hand: r.hand },
      why: null,
    });
  });
  return { ...v, sheet, openings, questions: [...v.questions.filter((q) => q.kind === "withheld" || q.kind === "ambiguous"), ...questions], unplaced: [] };
}

export function doorsSuite({ docs, read, answers = {}, sheetLabel }) {
  if (!read || read.status !== "done") return null;
  let v = buildDoorSuite({ doors: read.doors, withheld: read.withheld, marks: read.takeoff ? read.marks : read.doors.map(() => null),
    ambiguous: read.ambiguous, tone: read.tone, fpp: read.fpp, schedule: null, sets: [], answers, sheetLabel });
  if (read.takeoff) v = withTakeoff(v, read, answers);
  const live = v.openings.filter((o) => !o.leftOut);
  v = { ...v, counts: { ...v.counts, openings: live.length, frames: live.length, leaves: live.reduce((n, o) => n + o.leaves, 0),
    matched: live.filter((o) => o.row).length }, linked: !!read.takeoff };
  // Dismiss on the Doors panel (owner 2026-12-03: one list, Keep / Dismiss on every door) leaves a door out whatever else
  // was answered; lib/os stays verbatim, so it is applied here and the counts follow
  const sheet = read.sheet || "";
  if (!v.openings.some((o) => answers[dismissId(sheet, o.door)])) return v;
  const openings = v.openings.map((o) => (answers[dismissId(sheet, o.door)] ? { ...o, leftOut: true, dismissed: true } : o));
  const counted = openings.filter((o) => !o.leftOut);
  return { ...v, openings, counts: { ...v.counts, openings: counted.length, frames: counted.length,
    leaves: counted.reduce((n, o) => n + o.leaves, 0), matched: counted.filter((o) => o.row).length } };
}

/** The answer ids the Doors panel's Keep / Dismiss write for one door (sheet-scoped: door indexes repeat per sheet). */
export const dismissId = (sheet, door) => `dismiss:${sheet}:${door}`;
export const keepId = (sheet, door) => `keep:${sheet}:${door}`;

// the answer of a door's open question that keeps (counts) it
const KEEP_ANSWER = { withheld: (q) => q.answers[0], untagged: () => "Count it as a new door", ambiguous: (q) => q.answers[0],
  pair: (q) => q.answers[0], hardware: (q) => q.answers[0] };
const LEAVE_ANSWER = { withheld: (q) => q.answers[1], untagged: () => "Existing, leave it out" };

/** Keep or Dismiss one door on the Doors panel: the answers to write, [[id, value]] (an empty value clears one).
 *  Keep answers the door's open questions with their "count it" choice; Dismiss leaves it out (and answers a
 *  count / leave-out question its leave-out way). Pressing the same button again undoes it. */
export function doorReviewAnswers(view, item, verdict, answers = {}) {
  if (!view || !item || item.index == null) return [];
  const sheet = view.sheet || "";
  const k = keepId(sheet, item.index), d = dismissId(sheet, item.index);
  const qs = (view.questions || []).filter((q) => q.door === item.index);
  if (verdict === "keep") {
    if (answers[k]) return [[k, ""], ...qs.filter((q) => KEEP_ANSWER[q.kind] && answers[q.id] === KEEP_ANSWER[q.kind](q)).map((q) => [q.id, ""])];
    return [[d, ""], [k, "Kept"], ...qs.filter((q) => KEEP_ANSWER[q.kind]).map((q) => [q.id, KEEP_ANSWER[q.kind](q)])];
  }
  if (answers[d]) return [[d, ""], ...qs.filter((q) => LEAVE_ANSWER[q.kind] && answers[q.id] === LEAVE_ANSWER[q.kind](q)).map((q) => [q.id, ""])];
  return [[k, ""], [d, "Dismissed"], ...qs.filter((q) => LEAVE_ANSWER[q.kind]).map((q) => [q.id, LEAVE_ANSWER[q.kind](q)]),
    ...qs.filter((q) => !LEAVE_ANSWER[q.kind] && answers[q.id]).map((q) => [q.id, ""])];
}

/** Doors → SuiteView. */
export function doorsView({ view, docs, read, answers = {}, sheetLabel, scheduleLabel, status }) {
  const order = doorSetOrder(docs);
  const rows = docs?.schedule?.rows || [];
  // a door's colour is its hardware set's; with no hardware sets read, its door type's (owner 2026-12-03: colour by type)
  const byType = !order.length;
  const tOrder = byType ? sortKeys(rows.map((r) => r.doorType)) : order;
  const rowColor = (r) => typeColor(r ? (byType ? r.doorType : r.hwSet) : null, tOrder);
  const placed = new Set((view?.openings || []).filter((o) => o.mark && !o.leftOut).map((o) => o.mark));
  const questions = (view?.questions || []).map((q) => ({ ...q, tag: tx(QUESTION_TAG[q.kind] || q.kind), item: q.door != null ? `d${q.door}` : null, row: q.mark || null }));
  const sheetKey = read?.sheet || "";
  // a question is settled by its own answer or by Keep / Dismiss on its door; "need your answer" counts exactly the
  // cards marked "Needs a check" (owner 2026-12-04: the header said 4, one card said so)
  const settled = (q) => !!answers[q.id] || (q.door != null && !!(answers[keepId(sheetKey, q.door)] || answers[dismissId(sheetKey, q.door)]));
  const shown = new Set((view?.openings || []).filter((o) => !o.hidden && !o.existing).map((o) => o.door));
  const open = questions.filter((q) => !settled(q) && (q.door == null || shown.has(q.door)));
  const c = view?.counts;
  const items = (view?.openings || []).filter((o) => !o.hidden).map((o) => {
    const q = o.existing ? null : questions.find((x) => x.door === o.door && !settled(x));
    const type = o.added && o.leaves === 0 ? tx("Cased opening (no leaf)") : o.pair ? tx("Pair (2 leaves)")
      : o.added && DOOR_KIND_LABEL[o.added] !== "Swing door" ? tx(DOOR_KIND_LABEL[o.added] || "Single") : tx("Single");
    const sheet = read?.sheet || "";
    // where the door stands on the one review list: kept / dismissed by the person, existing to remain (ETR), needs a check, or counted as read
    const review = answers[dismissId(sheet, o.door)] ? "dismissed" : answers[keepId(sheet, o.door)] ? "kept" : o.existing ? "existing" : q ? "check" : o.leftOut ? "out" : "counted";
    const held = review === "existing" ? (o.why ? tx(o.why, { mark: o.mark }) : tx("Existing to remain — not in new door count"))
      : o.leftOut && review !== "dismissed" ? (q ? q.why || q.text : o.why ? tx(o.why, { mark: o.mark }) : tx("Left out by your answer")) : null;
    return {
      id: `d${o.door}`, index: o.door, mark: o.mark, existing: !!o.existing,
      color: review === "existing" ? DOOR_EXISTING : (o.row ? rowColor(o.row) : DOOR_NEUTRAL), dim: o.withheld,
      review, held, kindTag: q ? tx(QUESTION_TAG[q.kind] || q.kind) : null, source: o.added ? tx("door model") : o.row || o.existing ? tx("door schedule, Plan Indexer") : o.mark ? tx("tag on plan") : tx("drawn on plan"),
      size: o.row && (o.row.width || o.row.height) ? `${o.row.width} × ${o.row.height}` : o.drawnFt != null ? tx("about {{w}} drawn", { w: feetInches(o.drawnFt) }) : null,
      rowText: o.row ? [tx("Schedule row {{mark}}", { mark: o.row.mark }), o.row.doorType && tx("type {{t}}", { t: o.row.doorType }), o.row.material && o.row.frame && `${o.row.material}/${o.row.frame}`,
        o.row.hand, o.row.hwSet && tx("set {{set}}", { set: o.row.hwSet }), o.existing ? tx("existing to remain") : null].filter(Boolean).join(" · ")
        : o.existing ? [tx("Schedule row {{mark}}", { mark: o.mark }), tx("existing to remain")].join(" · ") : null,
      label: o.mark || tx("no number"), out: o.leftOut,
      cells: [`${type}${o.row?.doorType ? ` · ${o.row.doorType}` : ""}${o.added ? ` · ${tx("detector")}` : ""}`, o.row ? o.row.width : "—", o.row?.hwSet || "—"],
      status: q ? "question" : review === "existing" ? "existing" : o.leftOut ? "out" : "counted", confidence: null,
      plan: o.tagPlan || (read?.doors?.[o.door] ? { kind: "door", ...doorShape(read, read.doors[o.door]) } : null),
      asked: !!q || !!o.withheld,
    };
  });
  const sets = new Map((docs?.sets || []).map((s) => [s.set, s]));
  return {
    kind: "doors", title: tx("Doors on {{sheet}}", { sheet: sheetLabel }), status,
    summary: c ? { countText: countLine(c), matched: c.matched, matchedText: view?.linked ? tx("match the door schedule") : null } : null,
    add: c ? { n: c.openings, label: answers[`added:${read?.sheet || ""}`] ? tx("Update estimate") : c.openings === 1 ? tx("Add 1 opening to estimate") : tx("Add {{n}} openings to estimate", { n: c.openings }), ready: tx("{{what}} ready", { what: countLine(c) }), disabled: !c.openings } : null,
    allTab: tx("All doors ({{n}})", { n: items.length }), allColumns: [tx("Door"), tx("Type"), tx("Size"), tx("Set")],
    items, unplaced: [].map((r) => ({ key: r.mark, label: r.mark, cells: [r.doorType || "—", r.width, r.hwSet || "—"], color: rowColor(r),
      question: `unplaced:${r.mark}`, answer: answers[`unplaced:${r.mark}`] || null })),
    questions, open, answeredLabel: (q) => (q.mark ? tx("Door {{mark}}", { mark: q.mark }) : q.kind === "withheld" ? tx("Unsure swing") : q.kind === "ambiguous" ? tx("Door tag") : tx("Door with no number")),
    types: {
      tab: tx("Hardware sets ({{n}})", { n: order.length }),
      note: docs?.sets?.length ? tx("Read from spec section 08 71 00. Each set's color matches its doors on the plan and its rows in the schedule.")
        : tx("No spec section 08 71 00 found in the loaded files. Sets come from the door schedule's hardware column; add the project manual PDF to see each set's items."),
      list: order.map((n) => {
        const s = sets.get(n);
        const marks = rows.filter((r) => String(r.hwSet).toUpperCase() === n).map((r) => r.mark);
        return { key: n, title: tx("Hardware set {{n}}", { n }), sub: s?.label || "", count: marks.length === 1 ? tx("1 opening") : tx("{{n}} openings", { n: marks.length }),
          body: s ? s.items : null, missing: tx("Not in the spec that's loaded."), color: typeColor(n, order), rows: marks };
      }),
    },
    rows: {
      tab: tx("Schedule"), source: scheduleLabel,
      note: tx("The schedule sheet is open below the plan. Each row is boxed in its door's color; dashed amber means no door was found for it. Click a row to see its door."),
      closedNote: tx("Open the schedule beside the plan to check each row against its door."),
      list: [].map((r) => ({ key: r.mark, label: r.mark, sub: scheduledLabel(r), placed: placed.has(r.mark), color: placed.has(r.mark) ? rowColor(r) : MISSING,
        box: docs?.schedule ? [r.box[0] / docs.schedule.w, r.box[1] / docs.schedule.h, r.box[2] / docs.schedule.w, r.box[3] / docs.schedule.h] : null })),
      sheet: null,   // no schedule split for doors: each door shows its row inline (owner 2026-12-03)
    },
    card: (id) => doorCard({ view, id, answers, order, sets, scheduleLabel }),
    estimate: () => estimateGroups(view?.openings || []),
  };
}

function doorCard({ view, id, answers, order, sets, scheduleLabel }) {
  const o = view?.openings.find((x) => `d${x.door}` === id);
  if (!o) return null;
  const r = o.row;
  const color = typeColor(r?.hwSet, order);
  const q = view.questions.find((x) => x.door === o.door && !answers[x.id]) || null;
  const set = r?.hwSet ? sets.get(String(r.hwSet).toUpperCase()) : null;
  const ns = tx("Not scheduled");
  return {
    color, title: o.mark ? tx("Door {{mark}}", { mark: o.mark }) : o.added ? tx("{{kind}}, no number", { kind: tx(DOOR_KIND_LABEL[o.added] || "Door") }) : tx("Door with no number"),
    state: q ? tx("Needs your answer") : o.withheld ? tx("Not sure it's a door") : r ? tx("On the plan, in the schedule") : tx("On the plan, not in the schedule"),
    countsAs: [tx("1 opening · 1 frame · {{leaves}}", { leaves: o.leaves === 2 ? tx("2 door leaves") : o.leaves === 0 ? tx("no door leaf") : tx("1 door leaf") }),
      o.added ? tx("found by the door detector") : null, q ? tx("not counted until you answer below") : o.leftOut ? tx("left out by your answer") : null].filter(Boolean).join(" · "),
    question: q, confidence: null,
    elevation: { leaves: Math.max(1, o.leaves), glass: !!(r && r.glass && r.glass !== "-"), size: r ? `${r.width} × ${r.height}` : tx("size not scheduled"), mark: o.mark || "" },
    details: [
      [tx("Door"), `${o.pair ? tx("Pair (2 leaves)") : tx("Single")}${r?.doorType ? ` · ${tx("type {{t}}", { t: r.doorType })}` : ""}`],
      [tx("Size"), r ? `${r.width} × ${r.height}` : ns, true],
      ...(o.drawnFt != null ? [[tx("Drawn width"), tx("about {{w}} on the plan", { w: feetInches(o.drawnFt) }), true]] : []),
      [tx("Material"), r ? [r.material, r.finish].filter(Boolean).join(", ") || tx("Not stated") : ns],
      [tx("Glass"), r ? (r.glass && r.glass !== "-" ? r.glass : tx("None")) : ns],
      [tx("Frame"), r ? [r.frameType, r.frameMaterial, r.frameFinish].filter((x) => x && x !== "-").join(", ") || tx("Not stated") : ns],
      [tx("Fire rating"), r ? (r.rating && !/^(0|-|NONE|N\/A)$/i.test(r.rating) ? r.rating : tx("None listed")) : ns],
      [tx("Rooms"), r ? [r.fromRoom, r.toRoom].filter(Boolean).join(` ${tx("to")} `) || tx("Not stated") : ns],
      [tx("Hardware"), r?.hwSet ? tx("Set {{set}}", { set: r.hwSet }) : ns],
    ],
    setLine: set ? { title: `${tx("Set {{set}}", { set: set.set })}${set.label ? ` · ${set.label}` : ""}`, body: set.items } : null,
    source: [r ? tx("From the door schedule on {{sheet}}, row {{mark}}.", { sheet: scheduleLabel || tx("the schedule sheet"), mark: r.mark }) : tx("Read from the plan's linework; no schedule row carries this door."),
      set ? tx("Hardware from spec section 08 71 00, 2.1.") : null].filter(Boolean).join(" "),
    row: r?.mark || null, doorType: r?.doorType || null,
  };
}

// ── the Kentucky AI plan models (paid: windows, walls, floors) ──────────────────────────────────────────────────────
const MEASURE = { windows: "count", walls: "lf", floors: "sf" };
const fmt = (v, unit) => {
  const n = Math.round((Number(v) || 0) * 10) / 10;
  return `${Number.isInteger(n) ? n : n.toFixed(1)} ${unit}`;
};
export const lfText = (v) => fmt(v, "LF");
export const sfText = (v) => fmt(v, "SF");
// i18n: translate values
// a wall with no wall type is coloured by what it is, so exterior and interior read apart on the plan instead of one grey
// (Michael 2026-12-03). Not amber: dashed amber already means a schedule row with nothing found (MISSING).
export const WALL_KIND_COLOR = { exterior: "#1d4ed8", interior: "#0f766e" };
const KIND_WORD = { window: "window", storefront: "storefront", interior: "interior", exterior: "exterior", existing_poche: "existing" };
const kindWord = (k) => (KIND_WORD[k] ? tx(KIND_WORD[k]) : String(k || "").replace(/_/g, " "));

const MODEL_LEAVE = { walls: "Not a wall, leave out", windows: "Not a window, leave out", floors: "Not a floor area, leave out" };
const MODEL_LEAVE_SET = new Set(["Not a wall, leave out", "Not a window, leave out", "Not a floor area, leave out", "Not in this phase, leave out", "Existing, leave out"]);

/** Keep or Dismiss one wall / window / floor find on the suite panel: writes [[id, value]] under the item's own id so
 *  backend/project_record/model_suites.py (LEAVE_OUT / answers[id]) stays in sync with the panel's counts and questions.
 *  Pressing the same button again clears the verdict. */
export function modelReviewAnswers(view, item, verdict, answers = {}) {
  if (!view || !item || !item.id) return [];
  const keepVal = "Count it";
  const leaveVal = MODEL_LEAVE[view.kind] || "Not a wall, leave out";
  const cur = answers[item.id] || "";
  if (verdict === "keep") return [[item.id, cur === keepVal ? "" : keepVal]];
  return [[item.id, cur === leaveVal ? "" : leaveVal]];
}

/** Windows / walls / floors (GET plan-models/<kind>) → SuiteView. */
export function modelView({ kind, suite, sheet, sheetLabel, answers = {}, status, scheduleLabel, labelOf = (k) => k, wallMode = "centreline" }) {
  const list = (kind === "walls" ? suite?.walls : kind === "floors" ? suite?.floors : suite?.windows) || [];
  const here = list.filter((x) => String(x.sheet || "").replace(/#1$/, "") === String(sheet || "").replace(/#1$/, ""));
  const keyOf = (x) => (kind === "windows" ? x.mark : x.type) || null;
  const types = suite?.types || [];
  const order = sortKeys(types.map((t) => t.mark || t.label || t.key));
  const questions = (suite?.questions || []).map((q) => ({ ...q, tag: tx(MODEL_TAG[q.kind] || MODEL_TAG.plan_only),
    why: q.kind === "plan_only" ? tx("The model's confidence and the tags near it decide this.") : "", answers: answerPair(kind, q),
    item: q.window_id || q.wall_id || q.floor_id || null, row: q.mark || null }));
  const qOf = (x) => questions.find((q) => q.item === x.id && !answers[q.id] && !q.answer);
  const items = here.map((x) => {
    const key = keyOf(x);
    const q = qOf(x);
    const ans = answers[x.id] || "";
    const dismissed = MODEL_LEAVE_SET.has(ans);
    const kept = ans === "Count it";
    const out = dismissed || (!!x.left_out && !kept);
    const shortFrag = kind === "walls" && Number(x.length_ft || 0) > 0 && Number(x.length_ft) < 2.0 && (x.score == null || Number(x.score) < 0.65);
    const needsCheck = !kept && !out && (!!q || shortFrag);
    const review = dismissed ? "dismissed" : kept ? "kept" : needsCheck ? "check" : out ? "out" : "counted";
    const held = needsCheck ? (q ? q.text : tx("Short fragment ({{lf}}, {{p}})", { lf: lfText(x.length_ft), p: pct(x.score) || "—" })) : null;
    const kindTag = needsCheck ? (q ? q.tag : tx("Short fragment")) : null;
    const measured = kind === "walls" ? lfText(x.length_ft) : kind === "floors" ? sfText(x.area_sf) : x.width_ft ? `${Math.round(x.width_ft * 10) / 10}'` : "—";
    const confStr = pct(x.score) ? `${pct(x.score)}${band(x.score) ? ` · ${tx(band(x.score))}` : ""}` : null;
    const rowTitle = kind === "walls"
      ? (key ? tx("Wall {{t}}", { t: key }) : (x.kind === "exterior" ? tx("Exterior wall") : x.kind === "existing_poche" ? tx("Existing wall") : tx("Interior wall")))
      : kind === "floors"
        ? (key ? tx("Floor {{t}}", { t: key }) : tx("Floor area"))
        : (key ? tx("Window {{mark}}", { mark: key }) : (x.kind === "storefront" ? tx("Storefront") : tx("Window, no mark")));
    const size = kind === "walls"
      ? [lfText(x.length_ft), x.thickness_in ? `${x.thickness_in}"` : null, x.branches?.length > 1 ? tx("{{n}} runs", { n: x.branches.length }) : null].filter(Boolean).join(" · ")
      : kind === "floors"
        ? sfText(x.area_sf)
        : [x.width_ft ? `${Math.round(x.width_ft * 10) / 10}'` : null, kindWord(x.kind)].filter(Boolean).join(" · ");
    const rowText = kind === "walls"
      ? [key ? (x.via === "note" ? tx("Default note ({{t}})", { t: key }) : tx("Tagged {{t}}", { t: key })) : kindWord(x.kind), confStr].filter(Boolean).join(" · ")
      : kind === "floors"
        ? [key ? tx("Finish {{t}}", { t: key }) : tx("No finish schedule match"), confStr].filter(Boolean).join(" · ")
        : [key ? tx("Schedule row {{mark}}", { mark: key }) : tx("No schedule tag"), confStr].filter(Boolean).join(" · ");
    return {
      id: x.id, color: key || kind !== "walls" ? typeColor(key, order) : (WALL_KIND_COLOR[x.kind] || DOOR_NEUTRAL), dim: band(x.score) === "low",
      label: key || (kind === "windows" ? tx("no mark") : tx("no type")), out,
      review, held, kindTag, rowTitle, size, rowText, source: null,
      cells: [kindWord(x.kind) + (x.via === "note" ? ` · ${tx("by note")}` : ""), measured, pct(x.score) || "—"],
      status: needsCheck ? "question" : out ? "out" : "counted", confidence: x.score, mark: key,
      // a wall's own kind and thickness from the model: an untyped wall is grouped by them on Add (untypedWallGroup)
      ...(kind === "walls" ? { wallKind: x.kind || null, thicknessIn: Number(x.thickness_in) > 0 ? Number(x.thickness_in) : null } : {}),
      // a wall: its whole centreline network (every branch of a T or an office row) and its faces (outline and inner
      // rings), so it is taken off as centreline LF or as faces (Michael 2026-12-01)
      plan: kind === "walls" ? { kind: "line", points: x.points, ...(x.outline ? { outline: x.outline } : {}),
        ...(x.branches?.length ? { branches: x.branches } : {}), ...(x.faces?.length ? { faces: x.faces } : {}) }
        : kind === "floors" ? { kind: "area", points: x.points } : { kind: "box", box: x.box },
      asked: needsCheck || band(x.score) === "low",
    };
  });
  const counted = items.filter((x) => !x.out);
  const t = suite?.totals || {};
  const k = t.by_kind || {};
  const wallLf = (faces) => counted.reduce((s, x) => { const y = here.find((z) => z.id === x.id) || {};
    return s + ((faces ? y.faces_ft : null) ?? y.length_ft ?? 0); }, 0);
  const hasFaces = kind === "walls" && here.some((y) => y.faces_ft);
  // the wall height: the person's own answer, else the legend's (a carried default when no height is printed), so wall
  // area is known and the added walls carry it (Michael 2026-12-01: no height on any wall)
  const legendH = kind === "walls" ? types.find((y) => Number(y.height_ft) > 0) : null;
  const wallHeight = kind === "walls" ? (Number(answers.wall_height) > 0 ? Number(answers.wall_height) : legendH ? Number(legendH.height_ft) : null) : null;
  const heightFrom = kind !== "walls" ? null : Number(answers.wall_height) > 0 ? "yours" : !legendH ? "none" : legendH.height_status === "read" ? "legend" : "carried";
  const facesMode = hasFaces && wallMode === "faces";
  const countText = kind === "walls" ? (hasFaces
    ? tx("{{n}} walls · {{c}} centreline · {{f}} faces", { n: counted.length, c: lfText(wallLf(false)), f: lfText(wallLf(true)) })
    : tx("{{n}} wall runs · {{lf}}", { n: counted.length, lf: lfText(wallLf(false)) }))
    : kind === "floors" ? tx("{{n}} floor areas · {{sf}}", { n: counted.length, sf: sfText(counted.reduce((s, x) => s + (here.find((y) => y.id === x.id)?.area_sf || 0), 0)) })
      : tx("{{n}} windows ({{s}} storefront)", { n: counted.length, s: counted.filter((x) => here.find((y) => y.id === x.id)?.kind === "storefront").length });
  const linked = counted.filter((x) => x.mark).length;
  // walls: how many carry their own tag and how many only the set's default type note (triage 2026-12-02: "34 match the
  // wall type legend" was S6B laid on every untagged interior wall by the note, which read as 34 tagged walls)
  const byNote = kind === "walls" ? counted.filter((x) => x.mark && here.find((y) => y.id === x.id)?.via === "note").length : 0;
  const noteType = byNote ? (types.find((t) => t.default_for === "interior")?.label || "") : "";
  // the schedule (windows) or the wall-type legend (walls) the rows are boxed on: the sheet most of them sit on
  const sheetOf = (t) => (kind === "windows" ? t.row_sheet : t.legend_sheet) || null;
  const rowSheets = types.map(sheetOf).filter(Boolean);
  const rowsSheet = [...rowSheets].sort((a, b) => rowSheets.filter((x) => x === b).length - rowSheets.filter((x) => x === a).length)[0] || null;
  const rowsList = types.map((t) => {
    const key = t.mark || t.label;
    const placed = kind === "windows" ? !!t.found : (t.runs || t.areas || 0) > 0;
    const sub = kind === "windows" ? [t.type, t.size, t.scheduled_qty != null ? tx("qty {{n}}", { n: t.scheduled_qty }) : null].filter(Boolean).join(" · ") : (t.text || "").slice(0, 90);
    return { key, label: key, sub, placed, color: placed ? typeColor(key, order) : MISSING, box: sheetOf(t) === rowsSheet ? rowBox(kind, t) : null };
  });
  const unit = MEASURE[kind];
  const addN = kind === "walls" ? Math.round(wallLf(facesMode))
    : kind === "floors" ? Math.round(counted.reduce((s, x) => s + (here.find((y) => y.id === x.id)?.area_sf || 0), 0)) : counted.length;
  return {
    kind, title: kind === "walls" ? tx("Walls on {{sheet}}", { sheet: sheetLabel }) : kind === "floors" ? tx("Floors on {{sheet}}", { sheet: sheetLabel }) : tx("Windows on {{sheet}}", { sheet: sheetLabel }), status,
    summary: { countText, matched: linked, matchedText: suite?.linking === "no_index" ? tx("linked (the Plan Indexer links them)")
      : kind === "windows" ? tx("match the window schedule")
        : kind === "walls" ? (byNote ? tx("typed: {{t}} by their tag, {{n}} by the default note ({{type}})", { t: linked - byNote, n: byNote, type: noteType || tx("default type") }) : tx("match the wall type legend"))
          : tx("match the finish schedule") },
    wallMode: hasFaces ? (facesMode ? "faces" : "centreline") : null, added: !!answers[`added:${sheet || ""}`],
    wallHeight, heightFrom, wallSf: wallHeight ? Math.round(wallLf(false) * wallHeight) : null,
    add: { n: addN, label: kind === "walls" && hasFaces ? (facesMode ? tx("Add {{n}} LF of wall faces", { n: addN }) : tx("Add {{n}} LF of wall centreline", { n: addN }))
      : unit === "lf" ? tx("Add {{n}} LF to estimate", { n: addN }) : unit === "sf" ? tx("Add {{n}} SF to estimate", { n: addN }) : addN === 1 ? tx("Add 1 window to estimate") : tx("Add {{n}} windows to estimate", { n: addN }),
      ready: tx("{{what}} ready", { what: countText }), disabled: !addN },
    allTab: kind === "walls" ? tx("All walls ({{n}})", { n: items.length }) : kind === "floors" ? tx("All floors ({{n}})", { n: items.length }) : tx("All windows ({{n}})", { n: items.length }),
    allColumns: [kind === "windows" ? tx("Mark") : tx("Type"), tx("Kind"), kind === "walls" ? tx("Length") : kind === "floors" ? tx("Area") : tx("Width"), tx("Confidence")],
    items, unplaced: kind === "windows" ? types.filter((t) => !t.found && !t.left_out).map((t) => ({ key: t.mark, label: t.mark, cells: [t.type || "—", t.size || "—", "—"], color: typeColor(t.mark, order), question: `schedule:${t.mark}`, answer: answers[`schedule:${t.mark}`] || t.answer || null })) : [],
    questions, open: (() => {
      const hereIds = new Set(here.map((x) => x.id));
      const base = questions.filter((q) => !answers[q.id] && !q.answer && (!q.item || hereIds.has(q.item)) && (!q.sheet || String(q.sheet).replace(/#1$/, "") === String(sheet || "").replace(/#1$/, "")));
      const seen = new Set(base.map((q) => q.item).filter(Boolean));
      const extra = items.filter((it) => it.review === "check" && !seen.has(it.id)).map((it) => ({
        id: it.id, kind: "plan_only", item: it.id, tag: it.kindTag || tx("Check"), text: it.held || "", answers: answerPair(kind, { kind: "plan_only" }),
      }));
      return [...base, ...extra];
    })(),
    answeredLabel: (q) => q.mark ? q.mark : q.kind === "untyped" ? tx("Untyped walls") : tx("A find"),
    types: {
      tab: tx("Types ({{n}})", { n: order.length }),
      note: suite?.linking === "no_index" ? tx("Types come from the schedule or legend the Plan Indexer reads; without it, finds are counted by kind.") : "",
      list: types.map((t) => {
        const key = t.mark || t.label;
        const q = kind === "windows" ? (t.found === 1 ? tx("1 window") : tx("{{n}} windows", { n: t.found })) : kind === "walls" ? lfText(t.lf) : sfText(t.sf);
        return { key, title: key, sub: kind === "windows" ? t.type || "" : t.default_for === "interior" ? tx("default for interior walls") : "", count: q, body: kind === "windows" ? t.size : t.text, color: typeColor(key, order), rows: [key] };
      }),
    },
    rows: { tab: kind === "windows" ? tx("Schedule") : tx("Legend"), source: rowsSheet ? labelOf(rowsSheet) : scheduleLabel, list: rowsList, sheet: rowsList.some((r) => r.box) ? rowsSheet : null,
      note: kind === "windows" ? tx("Each window schedule row in its type's color; dashed amber means no window was found tagged with it.") : tx("Each wall type in its color; dashed amber means no wall run was found with it."),
      closedNote: "" },
    card: (id) => modelCard({ kind, item: here.find((x) => x.id === id), questions, answers, order, types }),
  };
}

// i18n: translate values
const MODEL_TAG = { schedule_only: "Scheduled, not found", untyped: "No type", qty: "Quantity", plan_only: "Check" };

function rowBox(kind, t) {
  const b = kind === "windows" ? t?.row_box : t?.legend_box;
  return Array.isArray(b) && b.length === 4 ? b : null;
}

function answerPair(kind, q) {
  if (q.kind === "schedule_only") return ["Not in this phase, leave out", "It is there, I'll mark it"];
  if (q.kind === "qty") return ["Use the plan count", "Use the schedule's quantity"];
  if (q.kind === "untyped") return ["I'll type them", "Ask the architect"];
  return kind === "walls" ? ["Count it", "Not a wall, leave out"] : kind === "floors" ? ["Count it", "Not a floor area, leave out"] : ["Count it", "Not a window, leave out"];
}

function modelCard({ kind, item: x, questions, answers, order, types = [] }) {
  if (!x) return null;
  const key = (kind === "windows" ? x.mark : x.type) || null;
  const q = questions.find((y) => y.item === x.id && !answers[y.id] && !y.answer) || null;
  const noun = kind === "walls" ? tx("Wall run") : kind === "floors" ? tx("Floor area") : x.kind === "storefront" ? tx("Storefront") : tx("Window");
  return {
    color: typeColor(key, order), title: key ? `${noun} ${key}` : noun, state: q ? tx("Needs your answer") : key ? tx("On the plan, linked") : tx("On the plan, not linked"),
    countsAs: kind === "walls" ? lfText(x.length_ft) : kind === "floors" ? sfText(x.area_sf) : tx("1 window"),
    question: q, confidence: x.score,
    ...(() => {
      const t = key ? types.find((y) => (kind === "windows" ? y.mark : y.label) === key) : null;
      if (kind === "windows") { const e = windowElevation(t); return e ? { windowElevation: { ...e, mark: key } } : {}; }
      if (kind === "walls") { const sct = wallSection(t, x.thickness_in); return sct ? { wallSection: { ...sct, mark: key } } : {}; }
      return {};
    })(),
    details: [
      [tx("Kind"), kindWord(x.kind)],
      ...(kind === "windows" ? [[tx("Drawn width"), x.width_ft ? `${Math.round(x.width_ft * 10) / 10}'` : "—", true]] : []),
      ...(kind === "walls" ? [[tx("Length"), lfText(x.length_ft), true], ...(x.thickness_in ? [[tx("Thickness"), `${x.thickness_in}"`, true]] : []),
        ...(x.faces_ft ? [[tx("Faces"), lfText(x.faces_ft), true]] : []),
        ...(x.branches?.length > 1 ? [[tx("Runs"), tx("{{n}} connected runs", { n: x.branches.length })]] : []),
        ...(x.model_length_ft && Math.abs(x.model_length_ft - x.length_ft) > 0.5 ? [[tx("Model's own length"), lfText(x.model_length_ft), true]] : [])] : []),
      ...(kind === "floors" ? [[tx("Area"), sfText(x.area_sf), true]] : []),
      [tx("Linked by"), x.via === "tag" ? tx("the tag beside it") : x.via === "note" ? tx("the set's default note") : x.via === "room" ? tx("the room tag inside it") : tx("not linked")],
      [tx("Confidence"), `${pct(x.score) || "—"}${band(x.score) ? ` · ${tx(band(x.score))}` : ""}`],
      // what the documents say about it: the window's schedule row as printed, the wall type's assembly from the legend
      ...(() => {
        const t = key ? types.find((y) => (kind === "windows" ? y.mark : y.label) === key) : null;
        if (!t) return [];
        if (kind === "windows") {
          const cells = Object.entries(t.cells || {}).filter(([k]) => !/^(type|mark|no\.?|count|qty|quantity)$/i.test(k.trim()));
          return cells.length ? cells.slice(0, 10).map(([k, v]) => [k.charAt(0) + k.slice(1).toLowerCase(), v]) : (t.size ? [[tx("Size"), t.size]] : []);
        }
        return [];
      })(),
    ],
    ...(() => {
      const t = kind === "walls" && key ? types.find((y) => y.label === key) : null;
      return t?.text ? { setLine: { title: tx("Wall type {{t}}", { t: key }), body: t.text } } : {};
    })(),
    source: tx("Found by your company's Kentucky AI model ({{model}}).", { model: kind === "walls" ? tx("wall detector") : kind === "floors" ? tx("floor detector") : tx("window detector") }),
    row: key,
  };
}

// ── Add to estimate ─────────────────────────────────────────────────────────────────────────────────────────────────
/** The takeoff an "Add to estimate" makes: count marks (doors: frame, leaves, hardware set per opening, inside the swing;
 *  windows: one per window), linear runs (walls) or areas (floors), each on its type's condition. -> [{tag, measure, verts_norm}] */
export function suiteTakeoff(s) {
  const v = s?.view;
  if (!v) return [];
  const out = [];
  if (v.kind === "doors") {
    const rd = s.reads[v.sheet];
    if (!rd?.doors) return [];
    for (const g of v.estimate()) {
      const label = `${g.type} ${g.size}`.trim();
      for (const o of g.openings) {
        const pts = rd.points?.[o.door];
        if (!pts) continue;
        const origin = o.mark || `door-${o.door}`;
        out.push({ tag: `DR FRAME ${label}`, measure: "count", verts_norm: [pageToFrac(rd, pts.frame)], origin });
        const leafPts = pts.leaves.length >= o.leaves ? pts.leaves.slice(0, o.leaves) : Array.from({ length: o.leaves }, (_, i) => pts.leaves[i] || pts.frame);
        for (const lp of leafPts) out.push({ tag: `DR LEAF ${label}`, measure: "count", verts_norm: [pageToFrac(rd, lp)], origin });
        if (o.row?.hwSet) out.push({ tag: `HW SET ${o.row.hwSet}`, measure: "count", verts_norm: [pageToFrac(rd, pts.hardware)], origin });
      }
    }
    return out;
  }
  // untyped walls the model tells apart (exterior / interior / existing, or their thickness) go to one condition each, not
  // all into one WALL UNTYPED (live test 2026-12-15, item 14b); one WALL UNTYPED only when nothing tells them apart
  const untypedName = untypedWallNames(v.kind === "walls" ? v.items.filter((it) => !it.out && !it.mark) : []);
  for (const it of v.items) {
    // a wall the documents do not type still goes in, under WALL UNTYPED (Michael 2026-12-01: with no wall-type legend
    // linked every wall was a question and "Add to estimate" added nothing); its question stays open in the panel
    if (it.out || (it.status === "question" && v.kind !== "walls")) continue;
    const p = it.plan;
    const type = it.mark || (v.kind === "windows" ? "UNMARKED" : untypedName(it));
    if (v.kind === "windows") out.push({ tag: `WIN ${type}`, measure: "count", verts_norm: [[(p.box[0] + p.box[2]) / 2, (p.box[1] + p.box[3]) / 2]], origin: it.id });
    else if (v.kind === "walls") {
      const h = v.wallHeight ? { height_ft: v.wallHeight } : {};
      if (v.wallMode === "faces" && p.faces?.length) p.faces.forEach((f, i) => out.push({ tag: `WALL FACES ${type}`, measure: "linear", verts_norm: f, origin: `${it.id}:f${i}`, ...h }));
      else (p.branches?.length ? p.branches : [p.points]).forEach((b, i) => out.push({ tag: `WALL ${type}`, measure: "linear", verts_norm: b, origin: `${it.id}:b${i}`, ...h }));
    }
    else out.push({ tag: `FLOOR ${type}`, measure: "area", verts_norm: p.points, origin: it.id });
  }
  return out;
}



/** Untyped walls grouped by what the model says of each: its kind (exterior, interior, existing) and its thickness
 *  (rounded to the half inch). -> (item) => "UNTYPED EXTERIOR 8 IN" when the walls differ on either, else "UNTYPED" for
 *  every one (nothing tells them apart: one condition, as before). App-side only: the model's output is read as it is. */
export function untypedWallGroup(it) {
  const kind = { exterior: "EXTERIOR", interior: "INTERIOR", existing_poche: "EXISTING" }[it?.wallKind] || "";
  const t = Number(it?.thicknessIn) > 0 ? Math.round(Number(it.thicknessIn) * 2) / 2 : null;
  return [kind, t != null ? `${t} IN` : ""].filter(Boolean).join(" ");
}

export function untypedWallNames(items) {
  const keys = new Set((items || []).map(untypedWallGroup));
  const split = keys.size > 1;
  return (it) => {
    const g = split ? untypedWallGroup(it) : "";
    return g ? `UNTYPED ${g}` : "UNTYPED";
  };
}

// ── the drawings a window's and a wall's card lead with (owner 2026-12-01: "love this door image but why don't walls or
// windows have this"): built from what the documents say, like the door's elevation from its schedule row ───────────
/** Feet from a printed dimension: 4'-0", 3'-6 1/2", 2'6", 48", 7.5 -> 4, 3.54, 2.5, 4, 7.5. null when unreadable. */
export function feetOf(text) {
  const t = String(text ?? "").replace(/[\u2032\u2019]/g, "'").replace(/[\u2033\u201d]/g, '"').trim();
  if (!t) return null;
  const frac = (x) => { const m = String(x).trim().match(/^(\d+)?\s*(?:(\d+)\/(\d+))?$/); if (!m) return null;
    return (m[1] ? +m[1] : 0) + (m[2] ? +m[2] / +m[3] : 0); };
  let m = t.match(/^(\d+)\s*'\s*-?\s*([\d\s/]*)"?$/);
  if (m) return +m[1] + ((frac(m[2] || "0") || 0) / 12);
  m = t.match(/^([\d\s/.]+)\s*"$/);
  if (m) { const v = frac(m[1]) ?? parseFloat(m[1]); return v != null && !Number.isNaN(v) ? v / 12 : null; }
  const v = parseFloat(t);
  return Number.isFinite(v) ? v : null;
}

/** A window's elevation from its schedule row: {w, h, sill, head, op, size} in feet, or null. */
export function windowElevation(t) {
  if (!t) return null;
  const c = Object.fromEntries(Object.entries(t.cells || {}).map(([k, v]) => [k.toUpperCase().replace(/\s+/g, " ").trim(), v]));
  const pick = (...keys) => { for (const k of keys) for (const [ck, v] of Object.entries(c)) if (ck === k || ck.startsWith(k)) return v; return null; };
  const w = feetOf(pick("WIDTH", "W")) ?? t.w_ft ?? null;
  const h = feetOf(pick("HEIGHT", "H")) ?? t.h_ft ?? null;
  if (!w || !h) return null;
  const sill = feetOf(pick("SILL HEIGHT", "SILL"));
  const head = feetOf(pick("HEAD HEIGHT", "HEAD"));
  const op = String(pick("OPERATION", "TYPE OF OPERATION", "OPER") || "").toUpperCase();
  return { w, h, sill: sill ?? (head != null ? head - h : null), head, op, size: t.size || "" };
}

/** A wall type's section from its legend text: {studIn, spacingIn, layersEach, board, metal, thickIn}, or null. */
export function wallSection(t, thicknessIn = null) {
  const text = String(t?.text || "").toUpperCase();
  if (!text && !thicknessIn) return null;
  const num = (x) => { const m = String(x).match(/(\d+)?\s*(?:-?\s*(\d+)\/(\d+))?/); return m ? (m[1] ? +m[1] : 0) + (m[2] ? +m[2] / +m[3] : 0) : null; };
  const stud = text.match(/(\d+(?:\s*-?\s*\d+\/\d+)?|\d+\/\d+)\s*"?\s*(?:METAL|STEEL|WOOD|MTL\.?)?\s*STUDS?/);
  const spacing = text.match(/(\d+)\s*"?\s*O\.?\s*C\.?/);
  const layers = text.match(/(ONE|TWO|THREE|\d)\s*(?:\(\d\)\s*)?LAYERS?/);
  const words = { ONE: 1, TWO: 2, THREE: 3 };
  const board = text.match(/(\d+\/\d+)\s*"?\s*(TYPE\s*X|TYPE\s*C|GYP|GYPSUM|GWB)/);
  const studIn = stud ? num(stud[1]) : null;
  const layersEach = layers ? (words[layers[1]] || +layers[1] || 1) : (board ? 1 : 0);
  return { studIn: studIn && studIn < 14 ? studIn : null, spacingIn: spacing ? +spacing[1] : null, layersEach: Math.min(3, layersEach),
    board: board ? `${board[1]}" ${/TYPE\s*X/.test(board[2]) ? "Type X" : /TYPE\s*C/.test(board[2]) ? "Type C" : "gyp."}` : null,
    metal: /STEEL|METAL|MTL/.test(text), thickIn: thicknessIn };
}
