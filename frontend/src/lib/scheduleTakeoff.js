// Schedule ↔ takeoff cross-check (UX audit #10): which conditions are drawn in each scheduled room, and where that
// disagrees with the room finish schedule ("Room 107 scheduled RF-2, drawn as CPT-1"). Pure; node-tested
// (scripts/test_schedule_takeoff.mjs). Used by the Schedules workspace (PlanSchedules: the Takeoff column and the row
// flag) and by any condition list (conditionScheduleFlags + components/ScheduleConflictBadge.jsx: the condition flag).
//
// How a shape lands in a room: the room's tag (the plan index's rooms: number, name, sheet, bbox) sits inside the
// shape's outline (holes excluded), or the shape says which room it traced (origin.room_number from the room binder,
// or a label that is the room number). Only area shapes are compared with the FLOOR column; a condition whose code the
// schedule uses only for base, walls or ceilings is not a floor condition and never raises a floor conflict.
//
// Honesty rules: nothing here changes a quantity or a condition; a room nobody drew in is "not taken off yet", never a
// conflict; a condition without a finish code (UNASSIGNED FLOOR) is listed but never compared.
import { normTag } from "./scheduleWorkspace.js";
import { tx } from "../i18n/index.js";

const up = (v) => String(v ?? "").toUpperCase().trim();
const ROOM_HEAD = /^(ROOM|RM)\.?\s*(NO\.?|NUMBER|#)?$/;
const FLOOR_HEAD = /^FLOOR(ING)?(\s+FINISH)?$/;
const BASE_HEAD = /^BASE$/;

// The columns of a room finish schedule: { room, floor, base } header names, or null for any other table.
export function finishColumns(table) {
  const headers = table?.headers || [];
  const floor = headers.find((h) => FLOOR_HEAD.test(up(h)));
  if (!floor) return null;
  let room = headers.find((h) => ROOM_HEAD.test(up(h)));
  const rows = table?.rows || [];
  if (!room && rows.length && rows.every((r) => /^\d{1,5}[A-Z]?$/.test(up(r.key)))) room = headers[0];
  if (!room && table?.kind !== "room-finish") return null;
  return { room: room || headers[0], floor, base: headers.find((h) => BASE_HEAD.test(up(h))) || null };
}

// The finish codes in a schedule cell: "CPTT-1 / RF-1" → ["CPTT1", "RF1"]; words without a digit are not codes.
export function codesIn(text) {
  return [...new Set(String(text ?? "").split(/\s*(?:\/|,|&|\+|\bAND\b|\bOR\b)\s*/i)
    .map((t) => t.trim()).filter((t) => /\d/.test(t) && /[A-Z]/i.test(t) && t.length <= 16).map(normTag))];
}

// A condition's finish code: its tag, else the first code-shaped word of its name ("RB-1 rubber base" → RB-1).
export function conditionCode(c) {
  const raw = String(c?.finish_tag || c?.tag || c?.name || "").trim();
  const first = raw.split(/\s+/)[0] || "";
  if (/\d/.test(first) && /[A-Z]/i.test(first)) return { code: normTag(first), label: first };
  return { code: "", label: raw || tx("Unnamed condition") };
}

const AREA_ROLES = new Set(["", "floor_area", "area"]);   // floors only: walls and ceilings are not in the FLOOR column
export const isArea = (s) => Array.isArray(s?.verts_norm) && s.verts_norm.length >= 3 && AREA_ROLES.has(String(s.measure_role || ""))
  && !/linear|count|deduct/.test(String(s.kind || s.type || ""));

export function inside(pt, poly) {
  let hit = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j];
    if ((yi > pt[1]) !== (yj > pt[1]) && pt[0] < ((xj - xi) * (pt[1] - yi)) / ((yj - yi) || 1e-12) + xi) hit = !hit;
  }
  return hit;
}

const centre = (b) => [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2];

// room tag → { name, sheets:Set, conditions: Map(conditionId → {code, label, shapes, pending}) }
export function roomsTakeoff({ rooms = [], conditions = [], shapes = [] } = {}) {
  const byId = new Map(conditions.map((c) => [c.id, c]));
  const out = new Map();
  const roomsBySheet = new Map();
  for (const r of rooms) {
    if (!r?.tag || !Array.isArray(r.bbox) || r.bbox.length < 4) continue;
    const k = up(r.tag);
    if (!out.has(k)) out.set(k, { name: r.name || "", sheets: new Set(), conditions: new Map() });
    out.get(k).sheets.add(r.sheet);
    if (!roomsBySheet.has(r.sheet)) roomsBySheet.set(r.sheet, []);
    roomsBySheet.get(r.sheet).push(r);
  }
  const add = (roomKey, shape) => {
    const c = byId.get(shape.condition_id);
    if (!c || !out.has(roomKey)) return;
    const entry = out.get(roomKey).conditions;
    if (!entry.has(c.id)) entry.set(c.id, { ...conditionCode(c), conditionId: c.id, shapes: 0, pending: 0 });
    const e = entry.get(c.id);
    e.shapes += 1;
    if (shape.origin && shape.origin.reviewed === false) e.pending += 1;
  };
  for (const s of shapes) {
    if (!isArea(s)) continue;
    const told = up(s.origin?.room_number ?? (/^\d{1,5}[A-Z]?$/.test(up(s.label)) ? s.label : ""));
    if (told && out.has(told)) { add(told, s); continue; }
    const holes = Array.isArray(s.verts_norm_holes) ? s.verts_norm_holes : [];
    for (const r of roomsBySheet.get(s.sheet_id) || []) {
      const pt = centre(r.bbox);
      if (inside(pt, s.verts_norm) && !holes.some((h) => Array.isArray(h) && h.length >= 3 && inside(pt, h))) add(up(r.tag), s);
    }
  }
  return out;
}

// Every code a finish schedule uses outside its FLOOR column (base, walls, ceiling): a condition drawn with one of
// these is not a floor finish and is never compared with the FLOOR column.
function otherCodes(table, cols) {
  const set = new Set();
  for (const r of table.rows || []) for (const h of table.headers || []) {
    if (h === cols.floor || h === cols.room) continue;
    for (const c of codesIn(r.cells?.[h]?.text)) set.add(c);
  }
  return set;
}

// The cross-check for every room finish schedule in `tables`:
// { rows: Map("<table index>:<row key>" → {room, name, scheduled:[codes], scheduledText, drawn:[...], conflict}),
//   byCondition: Map(conditionId → [{room, scheduled, drawn, text, table}]) }
// `shownValue(table,row,column)` (optional) applies a person's corrections from the schedule review.
export function scheduleCrossCheck({ tables = [], rooms = [], conditions = [], shapes = [], shownValue = null } = {}) {
  const perRoom = roomsTakeoff({ rooms, conditions, shapes });
  const rows = new Map(), byCondition = new Map();
  for (const table of tables) {
    const cols = finishColumns(table);
    if (!cols) continue;
    const others = otherCodes(table, cols);
    for (const row of table.rows || []) {
      const room = up(shownValue ? shownValue(table, row, cols.room) || row.key : row.cells?.[cols.room]?.text || row.key);
      const floorText = String(shownValue ? shownValue(table, row, cols.floor) : row.cells?.[cols.floor]?.text ?? "").trim();
      const scheduled = codesIn(floorText);
      const taken = perRoom.get(room);
      const drawn = taken ? [...taken.conditions.values()] : [];
      const floorDrawn = drawn.filter((d) => d.code && (scheduled.includes(d.code) || !others.has(d.code)));
      const wrong = scheduled.length ? floorDrawn.filter((d) => !scheduled.includes(d.code)) : [];
      let conflict = null;
      if (wrong.length) {
        const also = floorDrawn.some((d) => scheduled.includes(d.code));
        // only AI suggestions waiting for Keep there: say "suggested as", never that someone drew it
        const verb = wrong.every((d) => d.pending === d.shapes) ? "suggested as" : "drawn as";
        const text = tx("Room {{room}} scheduled {{v1}}, {{v2}}{{verb}} {{map2}}", { room, v1: floorText || "—", v2: also ? "also " : "", verb, map2: wrong.map((d) => d.label).join(", ") });
        conflict = { text, scheduled: floorText, drawn: wrong.map((d) => d.label), conditionIds: wrong.map((d) => d.conditionId), partial: also };
        for (const d of wrong) {
          if (!byCondition.has(d.conditionId)) byCondition.set(d.conditionId, []);
          byCondition.get(d.conditionId).push({ room, scheduled: floorText, drawn: d.label, text, table: table.index });
        }
      }
      rows.set(`${table.index}:${up(row.key)}`, { room, name: taken?.name || "", scheduled, scheduledText: floorText, drawn, conflict,
        located: !!taken });
    }
  }
  return { rows, byCondition };
}

// The condition-side flag: per condition, the rooms where it disagrees with the schedule, as one sentence a badge or a
// tooltip can show ("Drawn in 3 rooms the finish schedule gives another floor: 107 (RF-2), 108 (RF-2), 109 (RF-2)").
export function conditionScheduleFlags(check) {
  const out = new Map();
  for (const [cid, list] of check?.byCondition || []) {
    const rooms = [...new Map(list.map((x) => [x.room, x])).values()];
    out.set(cid, { count: rooms.length, rooms: rooms.map((x) => x.room),
      text: rooms.length === 1 ? rooms[0].text
        : tx("Drawn in {{length}} rooms the finish schedule gives another floor: {{map2}}{{v1}}", { length: rooms.length, map2: rooms.slice(0, 6).map((x) => `${x.room} (${x.scheduled})`).join(", "), v1: rooms.length > 6 ? ", …" : "" }) });
  }
  return out;
}
