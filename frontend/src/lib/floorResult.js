// The Floors & Rooms card's readers (components/FloorModelPanel.jsx), pure for scripts/test_floor_card.mjs.
import { appLocale, tx } from "../i18n/index.js";

/** Seconds the card shows for a run: the server's count, plus the card's own ticks only while the job runs. A finished
 *  job's count is its run time, stopped at the finish (bug 2026-12-15: 839 s shown for a run that finished in ~7 min). */
export function floorElapsed(status, tick = 0, active = false) {
  const s = status?.elapsed_seconds;
  if (typeof s !== "number" || !Number.isFinite(s)) return null;
  return Math.max(0, Math.round(s)) + (active ? tick : 0);
}

const num = (n) => Math.round(Number(n) || 0).toLocaleString(appLocale());
const sf = (n) => tx("{{sf}} SF", { sf: num(n) });

// The detector count precedes local splits and exclusions. Show only addable rooms.
export function checkedFloorPreview(status) {
  if (status?.state !== "done" || !Array.isArray(status.rooms) || !status.rooms.length) return status;
  const rooms = status.rooms.filter(r => !r?.held);
  return { ...status, rooms, room_count: rooms.length,
    total_sf: Math.round(rooms.reduce((sum, r) => sum + (Number(r?.sf) || 0), 0) * 10) / 10 };
}

/** A finished run's rooms for the card: each room's name (its room number, or "Unnamed room") and SF, the total SF, and
 *  how many are not listed (the card lists the first ``max``). Bug 2026-12-15: "Rooms ready" showed only the count. */
export function roomsSummary(status, max = 12) {
  const rooms = (Array.isArray(status?.rooms) ? status.rooms : []).map((r) => ({
    name: String(r?.name || "").trim() || tx("Unnamed room"),
    sf: Number(r?.sf) || 0,
  }));
  const total = typeof status?.total_sf === "number" ? status.total_sf : rooms.reduce((a, r) => a + r.sf, 0);
  return {
    rows: rooms.slice(0, max).map((r) => ({ name: r.name, sf: sf(r.sf) })),
    more: Math.max(0, rooms.length - max),
    total: rooms.length || total ? tx("· {{sf}} SF", { sf: num(total) }) : "",
  };
}

/** What the Floors card shows, one state at a time: "locked" (the run is refused for money or access: only the lock, with
 *  its Add a card / Add the model; never "Ready to find rooms on this sheet" with the refusal's words under it), "status"
 *  (the sheet's state line, its progress and its buttons), or "checking" (the first look at the sheet). */
export function floorCardState({ locked = null, status = null, error = "" } = {}) {
  if (locked) return "locked";
  if (status || error) return "status";
  return "checking";
}

/** The key of one finished job on one sheet: the add's busy and done states belong to it, never to the panel. */
export const floorJobKey = (projectId, sheet, status) => `${projectId}|${sheet}|${status?.job_id || "done"}`;

/** Rooms an add left on the sheet: the ones it proposed plus the ones already there (null when it placed none). */
export function roomsAddedCount(res) {
  const n = (Number(res?.proposed_count) || 0) + (Number(res?.already_count) || 0);
  return n > 0 ? n : null;
}

/** The job whose rooms landed, for the card: this page's own add, else what the server remembers of the job (the look's
 *  ``on_sheet``, set by an earlier add). Bug 2026-12-15: after a reload the card forgot the add, POSTed it again and sat on
 *  "Adding rooms…" for 14-23 s; the look now says "N rooms on the sheet" with no add. */
export function landedFor({ added = null, status = null, key = "", statusAt = 0 } = {}) {
  const mine = added && added.key === key ? added : null;
  // the server's count of the job's rooms still on the sheet (0 once every one was dismissed: retest 2026-12-16, the card
  // said "17 rooms on the sheet" after "Dismiss all 17"); this page's own add wins unless the look came after it
  const said = status?.state === "done" && typeof status?.on_sheet === "number";
  if (mine && !(said && statusAt && mine.at && statusAt > mine.at)) return mine;
  if (said) {
    const n = Math.round(Number(status.on_sheet) || 0);
    return n > 0 ? { key, count: n } : null;
  }
  return added;
}

/** The "Add rooms to sheet" button for the job the card shows: "busy" only while an add for THIS job is in flight,
 *  "added" ("28 rooms on the sheet", from the add's own count) once one landed, else "ready". Bug 2026-12-15: the card
 *  re-ran the add on every open from Run models and stayed on "Adding rooms…", and had no done state at all. The button
 *  stays pressable once added, as it was (pressing adds again; the server answers the rooms already there). */
export function floorAddButton({ busyKey = "", added = null, key = "", adding = false, waiting = false } = {}) {
  // `waiting`: the set's index is still finishing (the look's `index_pending`): nothing can be added yet
  if (waiting && !adding && !(busyKey && busyKey === key)) return { state: "waiting", label: tx("Add rooms to sheet"), disabled: true };
  // `adding`: the server says an add of this job is under way (the look's `adding`), whoever started it: after the browser
  // closed mid-add the card shows it still running instead of offering it again (live 2026-12-16, ADU3)
  if ((busyKey && busyKey === key) || adding) return { state: "busy", label: tx("Adding rooms…"), disabled: true };
  if (added && added.key === key && added.count > 0) return { state: "added", label: tx("{{n}} rooms on the sheet", { n: added.count }), disabled: false };
  return { state: "ready", label: tx("Add rooms to sheet"), disabled: false };
}

/** The set's drawing index is still finishing (round 4, live: run between "Done reading" and the index being ready, every
 *  page read was refused and the card's add by itself put unnamed rooms on the sheet with no copy question): the card
 *  waits, adds nothing, and looks again until it is ready. */
export const indexPending = (status) => status?.state === "done" && status?.index_pending === true;

/** The server's add of this finished job is under way (it runs on the server, so it outlives the page that started it). */
export const serverAdding = (status) => status?.state === "done" && status?.adding === true;

/** Whether the card adds the finished job's rooms by itself: once per job, only after a run it watched or an open
 *  from Run models, and never again for a job whose rooms already landed (an open from Run models resets the guard).
 *  Never on a sheet that may show the plan twice (`duplicate`): the person picks a copy first. */
export function shouldAutoAdd({ done = false, busy = false, watched = false, wantAutoRun = false, key = "", lastKey = "", added = null, duplicate = false, dismissed = 0 } = {}) {
  // rooms of this job the person dismissed are never put back by themselves: only their own press of Add rooms to sheet
  if (!done || busy || duplicate || dismissed > 0 || (!watched && !wantAutoRun)) return false;
  if (lastKey === key) return false;
  return !(added && added.key === key);
}

// ── A plan drawn twice on one sheet (QA 2026-12-15: the model traced both copies and the area came out about 2x) ──
// The card reads it from the rooms the look gives (each with its box, [x0, y0, x1, y1] in the sheet's visual_norm frame):
// the rooms fall into two groups with clear paper between them, and most rooms of one group have a twin in the other of
// the same area (within 3%) and shape, at the same offset (the second copy is the first moved across the sheet).
export const DUP_AREA_TOL = 0.03;
const DUP_SIZE_TOL = 0.1;      // each side of the box, as a share of the larger
const DUP_GAP = 0.01;          // clear paper between the copies, as a share of the sheet
const DUP_OFFSET_TOL = 0.02;   // how far a twin may sit from where the copy's shift puts it
const DUP_SHARE = 0.6;         // the share of all rooms that must pair up
const DUP_MIN_PAIRS = 3;

const goodBox = (b) => Array.isArray(b) && b.length === 4 && b.every((v) => Number.isFinite(Number(v))) && b[2] > b[0] && b[3] > b[1];
const near = (a, b, tol) => Math.abs(a - b) <= tol * Math.max(Math.abs(a), Math.abs(b));
const median = (xs) => { const s = [...xs].sort((a, b) => a - b); return s.length ? s[Math.floor(s.length / 2)] : 0; };
const unionBox = (rs) => [Math.min(...rs.map((r) => r.box[0])), Math.min(...rs.map((r) => r.box[1])),
  Math.max(...rs.map((r) => r.box[2])), Math.max(...rs.map((r) => r.box[3]))];

/** The widest-balanced split of the rooms into two groups along one axis (0 = x, 1 = y) with clear paper between them. */
function splitAlong(rooms, axis) {
  const lo = axis, hi = axis + 2;
  const s = [...rooms].sort((a, b) => a.box[lo] - b.box[lo]);
  let best = null, reach = -Infinity;
  for (let i = 0; i < s.length - 1; i++) {
    reach = Math.max(reach, s[i].box[hi]);
    if (s[i + 1].box[lo] - reach < DUP_GAP) continue;
    const small = Math.min(i + 1, s.length - i - 1);
    if (!best || small > best.small) best = { small, a: s.slice(0, i + 1), b: s.slice(i + 1) };
  }
  return best;
}

/** Twins across the two groups: same area (±3%) and box size (±10%), at one shared offset. */
function twins(a, b) {
  const centre = (r) => [(r.box[0] + r.box[2]) / 2, (r.box[1] + r.box[3]) / 2];
  const size = (r) => [r.box[2] - r.box[0], r.box[3] - r.box[1]];
  const free = new Set(b);
  const pairs = [];
  for (const r of [...a].sort((x, y) => y.sf - x.sf)) {
    let pick = null;
    for (const t of free) {
      if (!near(r.sf, t.sf, DUP_AREA_TOL)) continue;
      const [rw, rh] = size(r), [tw, th] = size(t);
      if (!near(rw, tw, DUP_SIZE_TOL) || !near(rh, th, DUP_SIZE_TOL)) continue;
      if (!pick || Math.abs(t.sf - r.sf) < Math.abs(pick.sf - r.sf)) pick = t;
    }
    if (pick) { free.delete(pick); const [ax, ay] = centre(r), [bx, by] = centre(pick); pairs.push([bx - ax, by - ay]); }
  }
  const dx = median(pairs.map((p) => p[0])), dy = median(pairs.map((p) => p[1]));
  return pairs.filter(([x, y]) => Math.abs(x - dx) <= DUP_OFFSET_TOL && Math.abs(y - dy) <= DUP_OFFSET_TOL).length;
}

/** null, or the two copies of a plan drawn twice: {axis: "x" | "y", copies: [{box, count, sf}, {box, count, sf}]}, the
 *  first copy the left (or top) one. Each copy's box takes in its rooms, with a little paper around them. */
export function duplicatePlan(rooms) {
  const rs = (Array.isArray(rooms) ? rooms : [])
    .filter((r) => !r?.held)
    .map((r) => ({ sf: Number(r?.sf) || 0, box: goodBox(r?.box) ? r.box.map(Number) : null }))
    .filter((r) => r.box && r.sf > 0);
  if (rs.length < DUP_MIN_PAIRS * 2) return null;
  let found = null;
  for (const axis of [0, 1]) {
    const split = splitAlong(rs, axis);
    if (!split) continue;
    const pairs = twins(split.a, split.b);
    if (pairs < DUP_MIN_PAIRS || (pairs * 2) / rs.length < DUP_SHARE) continue;
    if (!found || pairs > found.pairs) found = { pairs, axis, groups: [split.a, split.b] };
  }
  if (!found) return null;
  const pad = DUP_GAP / 2;
  return {
    axis: found.axis === 0 ? "x" : "y",
    copies: found.groups.map((g) => {
      const [x0, y0, x1, y1] = unionBox(g);
      return { box: [x0 - pad, y0 - pad, x1 + pad, y1 + pad].map((v) => Math.round(v * 1e4) / 1e4), count: g.length,
        sf: Math.round(g.reduce((s, r) => s + r.sf, 0) * 10) / 10 };
    }),
  };
}

/** The plan drawn twice as the server reads it from the sheet's own room numbers (the look's `copies`: [{box, count,
 *  sf}] top/left first), in duplicatePlan's shape; null when the look gives none. Live check 2026-12-16 (A3-101): the
 *  finish plan's copy came back from the model with living and kitchen as one room, so the rooms did not pair up, the
 *  card saw one plan and added both copies by itself. */
export function serverCopies(status) {
  const cs = Array.isArray(status?.copies) ? status.copies : [];
  if (cs.length !== 2 || !cs.every((c) => goodBox(c?.box))) return null;
  const copies = cs.map((c) => ({ box: c.box.map(Number), count: Number(c.count) || 0, sf: Number(c.sf) || 0, tags: Number(c.tags) || 0,
    finish_plan: !!c.finish_plan }));
  return { axis: copies[0].box[2] < 1 ? "x" : "y", copies };
}

/** The choices the card offers for a plan drawn twice: each copy ("Left copy", "Right copy" / "Top copy", "Bottom copy")
 *  with its rooms and SF, then both. `keep_box` is what the add sends (null: every room). */
export function duplicateChoices(dup) {
  if (!dup) return [];
  const names = dup.axis === "x" ? [tx("Left copy"), tx("Right copy")] : [tx("Top copy"), tx("Bottom copy")];
  return [
    ...dup.copies.map((c, i) => ({ id: String(i), label: names[i], detail: tx("{{n}} rooms · {{sf}} SF", { n: num(c.count), sf: num(c.sf) }), keep_box: c.box })),
    { id: "both", label: tx("Both copies"), detail: tx("{{n}} rooms · {{sf}} SF", { n: num(dup.copies[0].count + dup.copies[1].count), sf: num(dup.copies[0].sf + dup.copies[1].sf) }), keep_box: null },
  ];
}

// The model found every view. Preview only what the current choice would add.
export function floorCopyPreview(status, duplicate, choice) {
  const selected = duplicateChoices(duplicate).find(c => c.id === choice);
  if (!selected) return status;
  const box = selected.keep_box;
  const rooms = (status.rooms || []).filter(r => {
    if (r?.held || !goodBox(r?.box)) return false;
    if (!box) return true;
    const [x, y, u, v] = r.box.map(Number);
    return (x + u) / 2 >= box[0] && (x + u) / 2 <= box[2] && (y + v) / 2 >= box[1] && (y + v) / 2 <= box[3];
  });
  const copies = box ? [duplicate.copies[Number(choice)]] : duplicate.copies;
  const count = copies.reduce((n, c) => n + c.count, 0);
  return { ...status, room_count: count, total_sf: copies.reduce((n, c) => n + c.sf, 0),
    rooms: rooms.length === count ? rooms : [] };
}

/** Compare only unique room names. Two closets with the same name may be in either order. */
export function floorCopyDifference(status, duplicate) {
  if (!duplicate) return "";
  const [a, b] = ["0", "1"].map(id => floorCopyPreview(status, duplicate, id));
  const diff = Math.abs(a.total_sf - b.total_sf);
  if (!(diff >= 1 && a.total_sf > 0 && b.total_sf > 0)) return "";
  const total = tx("Copies differ by {{sf}} SF.", { sf: num(diff) });
  function unique(rooms) {
    const byName = new Map();
    for (const room of rooms) {
      const key = room.name?.trim().toUpperCase();
      if (!key || key === "UNNAMED ROOM") continue;
      byName.set(key, byName.has(key) ? null : room);
    }
    return byName;
  }
  const second = unique(b.rooms);
  let largest = 0, check = "";
  for (const [key, left] of unique(a.rooms)) {
    const right = second.get(key);
    if (!(left?.sf > 0 && right?.sf > 0)) continue;
    const delta = Math.abs(left.sf - right.sf);
    if (Number.isFinite(delta) && delta >= 1 && delta > largest) {
      largest = delta;
      check = tx("Check {{room}} ({{a}} vs {{b}} SF).", { room: left.name, a: num(left.sf), b: num(right.sf) });
    }
  }
  return check ? total + " " + check : total;
}

/** The copy picked first: the one the person kept for this job (`kept`, the look's `keep_box`: a box, or null for both
 *  copies), else the one with more rooms (the first on a tie). Live 2026-12-16 (ADU3): the choice lived only in the open
 *  page, so after the browser closed the card offered the other copy and the add put both on the sheet. */
export function defaultCopy(dup, kept = undefined) {
  if (!dup) return "both";
  // never "both" (round 4, live A2-101: "Both copies" pre-selected, one press put 1,059 SF on a ~530 SF unit): the copy
  // kept before, else the finish plan's (the copy printing the schedule's room numbers, `tags`), else the larger
  if (goodBox(kept)) {
    const cx = (Number(kept[0]) + Number(kept[2])) / 2, cy = (Number(kept[1]) + Number(kept[3])) / 2;
    const i = dup.copies.findIndex((c) => cx >= c.box[0] && cx <= c.box[2] && cy >= c.box[1] && cy <= c.box[3]);
    if (i >= 0) return String(i);
  }
  // the copy titled FINISH PLAN (round 5, live A3-101: both copies print the room numbers), then the one printing them
  const [fa, fb] = dup.copies.map((c) => !!c.finish_plan);
  if (fa !== fb) return fb ? "1" : "0";
  const [a, b] = dup.copies.map((c) => Number(c.tags) || 0);
  if (a !== b) return b > a ? "1" : "0";
  return dup.copies[1].count > dup.copies[0].count ? "1" : "0";
}

// ── A floor taken off twice (retest 2026-12-16: an ADU's rooms were added on both its finish plan and its floor plan,
// 1,418 SF for a ~700 SF unit, with no review step) ─────────────────────────────────────────────────────────────────
// The look, before the add, says what is already there (backend floor_model_api._already_taken_off): floor shapes on this
// sheet (rooms_here), and other sheets whose floor rooms a model put there (rooms_elsewhere, each with its run's SF). Another
// sheet counts as the same floor when its rooms and area are about this run's (a different level is not asked about).
export const SAME_FLOOR_COUNT_TOL = 0.35;
export const SAME_FLOOR_SF_TOL = 0.25;
const close = (a, b, tol) => a > 0 && b > 0 && Math.abs(a - b) <= tol * Math.max(a, b);

/** null, or what may count this floor twice: {kind: "here", count} (this sheet already has floor shapes), or
 *  {kind: "elsewhere", sheet, count, sf} (another sheet holds about the same rooms). Only before the add. */
export function floorOverlap(status) {
  if (status?.state !== "done" || typeof status?.on_sheet === "number") return null;
  const here = Math.round(Number(status.rooms_here) || 0);
  if (here > 0) return { kind: "here", count: here };
  const n = Number(status.room_count ?? (Array.isArray(status.rooms) ? status.rooms.length : 0)) || 0;
  const total = Number(status.total_sf) || 0;
  for (const o of Array.isArray(status.rooms_elsewhere) ? status.rooms_elsewhere : []) {
    const sf = Number(o?.sf) || 0;
    if (close(Number(o?.count) || 0, n, SAME_FLOOR_COUNT_TOL) && (!sf || !total || close(sf, total, SAME_FLOOR_SF_TOL))) {
      return { kind: "elsewhere", sheet: String(o.label || o.sheet_id || ""), count: Number(o.count) || 0, sf };
    }
  }
  return null;
}

/** The card's words for it, said before the add. */
export function overlapText(o) {
  if (!o) return "";
  if (o.kind === "here") {
    return o.count === 1 ? tx("This sheet already has 1 floor area. Adding the model's rooms may count the floor twice.")
      : tx("This sheet already has {{n}} floor areas. Adding the model's rooms may count the floor twice.", { n: num(o.count) });
  }
  return o.sf
    ? tx("{{sheet}} already has {{n}} rooms ({{sf}} SF) from the model: it may be the same floor drawn again. Adding these would count it twice.", { sheet: o.sheet, n: num(o.count), sf: num(o.sf) })
    : tx("{{sheet}} already has {{n}} rooms from the model: it may be the same floor drawn again. Adding these would count it twice.", { sheet: o.sheet, n: num(o.count) });
}

/** A run that finished needing the person's choice (a plan drawn twice, or a floor already taken off) and nothing added:
 *  the card opens to ask, instead of adding by itself or staying shut. */
export function askBeforeAdd({ done = false, watched = false, wantAutoRun = false, key = "", lastKey = "", added = null, needsChoice = false } = {}) {
  return !!(done && needsChoice && (watched || wantAutoRun) && lastKey !== key && !(added && added.key === key));
}

/** What an add left out of the copy it took (the add's `left_out`: pieces too small or unclear to place), as one line for
 *  the person; "" when nothing was. Round 5 (live): fewer rooms landed than the card offered, with no word why. */
export function leftOutText(res) {
  const rows = Array.isArray(res?.left_out) ? res.left_out : [];
  if (!rows.length) return "";
  const sf = rows.reduce((a, r) => a + (Number(r?.sf) || 0), 0);
  return rows.length === 1
    ? tx("1 piece the model traced was not added ({{sf}} SF): too small or not clearly a room.", { sf: num(sf) })
    : tx("{{n}} pieces the model traced were not added ({{sf}} SF): too small or not clearly rooms.", { n: num(rows.length), sf: num(sf) });
}

