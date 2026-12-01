// The agent-facing shape of the room finish schedule reader — ONE module for the MCP server
// (read_room_finish_schedule / reconcile_rooms) and the in-app assistant (which reaches it
// through the backend and mcp/scripts/engine_cli.mjs), so the two surfaces answer identically.
// Pure: callers fetch the sheet-text lines (and the parsed model) and hand them in.
import { spansFromLines, readRoomFinishSchedules, roomFinishTablesFromIndex, indexSurfaceOf, compareWithParsedRooms, scheduleTags } from "./roomFinishSchedule.js";
import { reconcileRooms } from "./roomReconcile.js";

const fr = (v) => +v.toFixed(6);

/** @param doc a sheet-lines reply ({lines, page_pt, truncated}); @param model the parsed model or null */
export function readScheduleResult({ sheet_id, doc, model, graph = null }) {
  // The plan index first: it already read this sheet's schedule from the drawn grid. The text read below is the
  // fallback for a sheet the index has no room finish schedule for.
  const indexed = (graph?.tables || []).filter((t) => t.kind === "room-finish" && t.sheet === sheet_id);
  const fromIndex = indexed.length > 0;
  doc = doc || { lines: [], page_pt: [1, 1] };
  const [Wpt, Hpt] = doc.page_pt || [1, 1];
  const W = fromIndex ? 1 : Wpt * 2, H = fromIndex ? 1 : Hpt * 2;   // index bboxes are page fractions already
  const { tables, warnings } = fromIndex ? roomFinishTablesFromIndex(indexed)
    : readRoomFinishSchedules(spansFromLines(doc.lines || [], W, H), sheet_id);
  const nb = (b) => (b ? [fr(b[0] / W), fr(b[1] / H), fr(b[2] / W), fr(b[3] / H)] : null);
  const outTables = tables.map((t) => ({
    headers: t.headers,
    rooms: t.rooms.map((r) => ({
      number: r.number, name: r.name, floor: r.floor, base: r.base, walls: r.walls, ceiling: r.ceiling,
      ...(r.remarks ? { remarks: r.remarks } : {}), as_written: r.as_written,
      cells_norm: Object.fromEntries(Object.entries(r.cells).map(([k, b]) => [k, nb(b)])),
    })),
  }));
  let check;
  if (Array.isArray(model?.rooms) && model.rooms.length) {
    const c = compareWithParsedRooms(tables, model.rooms, model.scope_items || []);
    check = { ...c, differs: c.differs.map((d) => ({ ...d, cell: nb(d.cell) })) };
  }
  const rooms = outTables.reduce((n, t) => n + t.rooms.length, 0);
  return {
    sheet_id, source: fromIndex ? "plan_index" : "sheet_text", tables: outTables, finishes: scheduleTags(tables),
    ...(check ? { check } : {}),
    ...(warnings.length ? { warnings } : {}),
    ...(doc.truncated ? { truncated: true } : {}),
    note: !tables.length
      ? ((doc.lines || []).length ? "no room finish schedule found in that text (it needs a ROOM/NUMBER column and a FLOOR or BASE column) — crop to the schedule, or read_sheet_text it" : "no text layer on this sheet (a scan) — read it with get_sheet_image")
      : `${rooms} room row(s) in ${tables.length} table(s)${check ? ` · ${check.differs.length} surface(s) differ from the parsed rooms` : " · project not parsed, so no check"}${warnings.length ? ` · ${warnings.length} layout warning(s) — see warnings` : ""}`,
  };
}

// The sheet graph's resolver takes a column's surface from its FIRST word (FLOOR / BASE / WALL / CEILING); the index
// keeps a grouped header's words ("FLOORING FLOORING MATERIAL", "WALL FINISHES N"), so the floor column ranked as no
// surface and dropped out of every reconciled room. Each room-finish column is renamed to lead with its surface word.
const SURFACE_WORD = { floor: "FLOOR", base: "BASE", walls: "WALLS", ceiling: "CEILING" };
const LEADING_SURFACES = new Set(["FLOOR", "BASE", "WALL", "WALLS", "NORTH", "SOUTH", "EAST", "WEST", "CEILING", "WAINSCOT"]);
// "120", "200.05", "A-101", "200Q": a room number's shape (prefix letters, digit count) — a keyed-note bubble "02" on
// the same plan is not one of the schedule's rooms left unscheduled
const shapeOf = (tag) => { const m = String(tag || "").toUpperCase().match(/^([A-Z]*)[-\s]?(\d+)/); return m ? `${m[1]}:${m[2].length}` : null; };
function withSurfaceHeaders(graph) {
  const tables = (graph.tables || []).map((t) => {
    if (t.kind !== "room-finish") return t;
    const rename = {};
    for (const h of t.headers || Object.keys(t.rows?.[0]?.cells || {})) {
      const s = indexSurfaceOf(h);
      const word = s?.startsWith("wall:") ? `WALL ${s.slice(5)}` : SURFACE_WORD[s];
      const lead = String(h).toUpperCase().trim().split(/\s+/)[0];
      if (word && !LEADING_SURFACES.has(lead)) rename[h] = `${word} ${h}`;
    }
    if (!Object.keys(rename).length) return t;
    const map = (cells) => Object.fromEntries(Object.entries(cells || {}).map(([k, v]) => [rename[k] || k, v]));
    return { ...t, headers: (t.headers || []).map((h) => rename[h] || h), rows: (t.rows || []).map((r) => ({ ...r, cells: map(r.cells) })) };
  });
  return { ...graph, tables };
}

/** @param docs [{key, doc}|{key, error}] in read order; @param remaining sheet keys never reached
 * (cap or deadline) */
export function reconcileResult({ docs = [], remaining = [], graph = null }) {
  const frames = new Map(), sheets = [], unread = [];
  for (const d of graph ? [] : docs) {
    if (d.error) { unread.push({ sheet_id: d.key, reason: d.error }); continue; }
    const W = (d.doc.page_pt?.[0] || 1) * 2, H = (d.doc.page_pt?.[1] || 1) * 2;
    frames.set(d.key, [W, H]);
    if ((d.doc.lines || []).length) sheets.push({ key: d.key, spans: spansFromLines(d.doc.lines, W, H) });
    else unread.push({ sheet_id: d.key, reason: "no text layer (a scan)" });
    if (d.doc.truncated) unread.push({ sheet_id: d.key, reason: "text truncated at the line cap — read it with a crop" });
  }
  const r = reconcileRooms(sheets, graph ? withSurfaceHeaders(graph) : null);
  // the index's bboxes are page fractions already; a text read's are canvas px in its sheet's frame
  const nb = (sheet, b) => { if (graph) return b ? b.map(fr) : null; const f = frames.get(sheet); return f && b ? [fr(b[0] / f[0]), fr(b[1] / f[1]), fr(b[2] / f[0]), fr(b[3] / f[1])] : null; };
  const cite = (c) => (c ? { sheet_id: c.sheet, bbox_norm: nb(c.sheet, c.bbox) } : null);
  const at = (x) => ({ room: x.room, name: x.name, sheet_id: x.sheet, bbox_norm: nb(x.sheet, x.bbox) });
  let unmatched = r.unmatched, ignored = 0;
  if (graph) {
    const shapes = new Set((graph.tables || []).filter((t) => t.kind === "room-finish")
      .flatMap((t) => (t.rows || []).map((row) => shapeOf(row.key)).filter(Boolean)));
    if (shapes.size) {
      unmatched = r.unmatched.filter((x) => shapes.has(shapeOf(x.room)));
      ignored = r.unmatched.length - unmatched.length;
    }
  }
  // with sheets still unread, "scheduled but not drawn" is not yet knowable
  const partial = remaining.length > 0;
  return {
    source: graph ? "plan_index" : "sheet_text",
    sheets_read: graph ? new Set([...(graph.rooms || []), ...(graph.unmatched_tags || [])].map((x) => x.sheet)).size : sheets.length,
    schedules: r.schedules,
    resolved: r.resolved.map((x) => ({ ...at(x), status: x.status, ...(x.reason ? { reason: x.reason } : {}),
      finishes: x.finishes.map((f) => ({ surface: f.surface, code: f.code, cell: cite(f.cell), ...(f.product ? { product: f.product, product_cell: cite(f.product_cell) } : {}) })) })),
    typical: r.typical.map((x) => ({ ...at(x), typical_row: x.typical_row })),
    unmatched: unmatched.map((x) => ({ ...at(x), reason: x.reason })),
    ...(ignored ? { ignored_tags: ignored, ignored_why: "numbers on these plans not shaped like the schedule's room numbers (keyed notes, grid or detail bubbles)" } : {}),
    not_drawn: r.not_drawn.map((x) => ({ room: x.room, schedule_sheet_id: x.sheet })),
    ...(unread.length ? { unread } : {}),
    ...(remaining.length ? { remaining } : {}),
    note: !r.schedules ? (partial ? `no room finish schedule on the sheets read, and ${remaining.length} sheet(s) NOT read yet (see remaining) — re-call with sheet_ids=remaining`
        : "no room finish schedule found on the sheets read — include the schedule sheet in sheet_ids")
      : `${r.resolved.length} drawn room(s) reconciled · ${r.typical.length} covered by a typical row · ${unmatched.length} on the plans with no schedule row · ${r.not_drawn.length} scheduled but not drawn on the sheets read${partial ? ` — ${remaining.length} sheet(s) NOT read yet (see remaining): "not drawn" and "no schedule row" may change; re-call with sheet_ids=remaining` : ""}`,
  };
}
