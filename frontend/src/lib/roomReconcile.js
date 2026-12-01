// Room reconcile — every room drawn on the plans against the room finish
// schedule, deterministically, each answer cited (OpenTakeoff's sheet graph:
// lib/sheetgraph.ts buildSheetGraph + resolveTag).
//
// For each room label on a plan sheet (a room number, corroborated by its
// name and the schedule) the graph resolves: where it is drawn, the room
// finish row that answers for it, and each finish code's line in the
// material schedule when the set has one. What does NOT reconcile is the
// point — the bid-losing cases:
//   unmatched      a room label on the plan no schedule row answers for (a
//                  room the schedule omits, or a keynote/legend number)
//   typical        …unless a TYPICAL row covers it by name ("PATIENT ROOMS"
//                  answers for every room labelled PATIENT)
//   not_drawn      a scheduled room no plan sheet shows
// Pure; the caller hands in each sheet's spans (pdf.js or the backend's
// sheet-text lines — lib/roomFinishSchedule.js builds both).
import { buildSheetGraph, resolveTag } from "./os/sheetgraph.ts";

const words = (s) => String(s || "").toUpperCase().replace(/[^A-Z0-9 ]+/g, " ").split(/\s+/).filter(Boolean);
const TYPICAL_FILLER = new Set(["ROOM", "ROOMS", "TYP", "TYPICAL", "ALL"]);
const hasDigit = (s) => /\d/.test(String(s || ""));

/**
 * @param sheets [{ key, spans }] — every sheet to read (plans and schedules)
 * @returns {{ resolved, typical, unmatched, not_drawn, schedules }}
 */
export function reconcileRooms(sheets, graph = null) {
  // the plan index's stored graph when the caller has one (the backend always does once a set is indexed): the same
  // rooms, tags and tables, but with tables read from their drawn grid, not rebuilt from loose text
  const g = graph || buildSheetGraph(sheets.map((s) => ({ key: s.key, sheet_number: s.sheet_number ?? null, spans: s.spans })));
  const roomTables = g.tables.filter((t) => t.kind === "room-finish");
  const typicalRows = [];
  const scheduled = new Map();
  for (const t of roomTables) for (const r of t.rows) {
    if (hasDigit(r.key)) scheduled.set(String(r.key).toUpperCase(), { room: r.key, sheet: r.sheet });
    else {
      const nameCell = Object.entries(r.cells || {}).find(([h]) => /NAME/.test(h))?.[1]?.text || r.key;
      const ws = words(nameCell).filter((w) => !TYPICAL_FILLER.has(w));
      if (ws.length) typicalRows.push({ name: String(nameCell), words: ws, row: r });
    }
  }

  const resolved = [];
  const drawn = new Set();
  for (const room of g.rooms) {
    // the plain number first; a number two buildings share needs its building named
    let res = resolveTag(g, room.tag);
    if (res.status !== "resolved" && room.building) {
      const q = resolveTag(g, `${room.building}-${room.tag}`);
      if (q.status === "resolved") res = q;
    }
    drawn.add(String(room.tag).toUpperCase());
    resolved.push({
      room: room.tag, name: room.name || "", sheet: room.sheet, bbox: room.bbox,
      status: res.status, ...(res.reason ? { reason: res.reason } : {}),
      finishes: (res.finishes || []).map((f) => ({
        surface: f.surface, code: f.code, cell: f.source ? { sheet: f.source.sheet, bbox: f.source.bbox } : null,
        ...(f.definition ? { product: f.definition.cells, product_cell: f.definition.source ? { sheet: f.definition.source.sheet, bbox: f.definition.source.bbox } : null } : {}),
      })),
    });
  }

  const typical = [], unmatched = [];
  for (const u of g.unmatched_tags) {
    drawn.add(String(u.tag).toUpperCase());
    const lw = words(u.name);
    const t = lw.length ? typicalRows.find((tr) => tr.words.length === lw.length && tr.words.every((w) => lw.includes(w))) : null;
    const base = { room: u.tag, name: u.name || "", sheet: u.sheet, bbox: u.bbox };
    if (t) typical.push({ ...base, typical_row: t.name });
    else unmatched.push({ ...base, reason: u.reason || "" });
  }
  const not_drawn = [...scheduled.entries()].filter(([k]) => !drawn.has(k)).map(([, v]) => v);
  return { resolved, typical, unmatched, not_drawn, schedules: roomTables.length };
}
