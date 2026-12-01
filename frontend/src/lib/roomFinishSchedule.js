// Room finish schedule — the drawing's own ROOM → FINISH table, read
// deterministically off the text layer, every value cited to its cell.
//
// The table reader is OpenTakeoff's schedule engine (sheetgraph.ts and its
// helpers, brought in whole): column bands anchored on the header, wrapped
// header words joined, merged rows split, a room number repeated across two
// building blocks kept apart, stacked tables on one sheet each read on its
// own. This module is the thin, pure front end Premium needs:
//
//   spansFromTextContent   pdf.js text → the reader's spans, image px
//   spansFromLines         the backend's sheet-text lines → the same spans
//                          (the MCP's path — no pdf.js there)
//   readRoomFinishSchedules  spans → rooms: number, name, floor / base / wall
//                          (N E S W, or one WALLS column) / ceiling tags and
//                          remarks, each with the cell box it was read from
//   compareWithParsedRooms the schedule vs the rooms the document parse
//                          produced (roombinder's index) — per room and
//                          surface: agrees, differs, schedule-only, parse-only
//   scheduleTags           every finish tag the schedule names, by surface —
//                          what "add the missing conditions" works from
//
// Deterministic and free: no model call, nothing guessed. A cell the reader
// could not place is absent, never invented; "MATCH EXIST", "N/A" and
// "SEE FINISH PLAN" are kept as written and never read as tags.
// the open-source sheet graph's table reader (frontend/src/lib/os, verbatim from Kentucky-ai/opentakeoff): free reading
import { extractTables as extractAllTables } from "./os/sheetgraph.ts";
import { buildRoomIndex, canonRoomNo } from "./roombinder.js";
import { normTag } from "./tags.js";

/** pdf.js getTextContent() → reader spans in image px (viewport frame). */
export function spansFromTextContent(tc, viewport, Util) {
  const out = [];
  for (const it of tc?.items || []) {
    const str = it.str || "";
    if (!str.trim()) continue;
    const t = Util.transform(viewport.transform, it.transform);
    // pdf.js item width/height are user-space units (font size already applied):
    // only the viewport's scale turns them into image px
    const k = viewport.scale || 1;
    const w = (it.width || 0) * k;
    const h = (it.height || 0) * k || Math.hypot(t[2], t[3]);
    const rot = Math.round((Math.atan2(t[1], t[0]) * 180) / Math.PI);
    out.push({ str, x: t[4], y: t[5] - h, w, h, ...(rot ? { rot } : {}) });
  }
  return out;
}

/** Backend sheet-text lines ({text, bbox: normalized [x0,y0,x1,y1]}) →
 * reader spans in px of a W × H frame. */
export function spansFromLines(lines, W, H) {
  return (lines || []).filter((l) => l && l.text && l.bbox).map((l) => ({
    str: l.text, x: l.bbox[0] * W, y: l.bbox[1] * H, w: (l.bbox[2] - l.bbox[0]) * W, h: (l.bbox[3] - l.bbox[1]) * H,
  }));
}

const WALL_DIRS = { NORTH: "N", EAST: "E", SOUTH: "S", WEST: "W", N: "N", E: "E", S: "S", W: "W" };
const norm = (s) => String(s || "").toUpperCase().replace(/[^A-Z]/g, "");

/** Which surface a header names: number | name | floor | base | wall:N.. |
 * walls | ceiling | remarks | null (a column this module does not use). */
export function surfaceOf(header) {
  const h = norm(header);
  if (!h) return null;
  if (/^(ROOM)?(NO|NUM|NUMBER)$|^ROOM$|^RM(NO)?$/.test(h)) return "number";
  if (/^(ROOM)?NAME$|^SPACE(NAME)?$/.test(h)) return "name";
  if (/^FLOOR(ING)?(FINISH|MATERIAL)?$|^FLR$/.test(h)) return "floor";
  if (/^(WALL)?BASE$|^COVEBASE$/.test(h)) return "base";
  if (WALL_DIRS[h.replace(/WALL$/, "")]) return `wall:${WALL_DIRS[h.replace(/WALL$/, "")]}`;
  if (/^WALLS?(FINISH)?$/.test(h)) return "walls";
  if (/^CEIL(ING)?(FINISH)?$|^CLG$/.test(h)) return "ceiling";
  if (/^(REMARKS?|NOTES?|COMMENTS?)$/.test(h)) return "remarks";
  return null;
}

// A finish tag as schedules print them: CPT-1, VCT-1, RB-1, P-1, ACT-2, WSF-1, C.
const TAG_RE = /^[A-Z]{1,5}-?\d{0,3}[A-Z]?$/;
const NOT_TAGS = new Set(["NA", "N/A", "EXIST", "EXISTING", "MATCH", "SEE", "NONE", "TYP", "AS", "NOTED", "TBD"]);

/** "CPT-1/VCT-1" → ["CPT-1","VCT-1"]; "MATCH EXIST" / "N/A" → []. */
export function tagsIn(text) {
  // "N/A" is one word, not two tags; a phrase cell (MATCH EXIST, SEE FINISH PLAN) names no tag
  const clean = String(text || "").toUpperCase().replace(/\bN\s*\/\s*A\b/g, " ");
  const parts = clean.split(/\s*[/,&+]\s*|\s+AND\s+/).map((s) => s.trim()).filter(Boolean);
  return parts.filter((p) => TAG_RE.test(p) && !NOT_TAGS.has(p.replace(/[^A-Z/]/g, "")));
}

// ── header repair (Premium's layer; the vendored sheet graph stays as ported) ──
// The reader's header detection loses three layouts real schedules use:
//   single-letter wall headers   N / E / S / W              -> NORTH / EAST / SOUTH / WEST
//   a NO. column + ROOM NAME     both read as "number"      -> ROOM + NAME
//   stacked wrapped headers      WALL over BASE keeps WALL  -> one "WALL BASE" header
// so the header words are repaired BEFORE the reader sees them. Only spans on a header line
// (the line of a FLOOR / BASE / CEILING header, or the line above it for a wrapped header) are
// touched; data cells never are.
const DIR_NAME = { N: "NORTH", E: "EAST", S: "SOUTH", W: "WEST" };
const FINISH_ANCHOR = /^(FLOOR(ING)?(FINISH|MATERIAL)?|FLR|(WALL)?BASE|COVEBASE|CEIL(ING)?(FINISH)?|CLG)$/;
// the reader keeps only the first word of a multi-word header, so a joined stack is written as the one word it means
const CANON_HEADER = { number: "ROOM", name: "NAME", floor: "FLOOR", base: "BASE", walls: "WALLS", ceiling: "CEILING", remarks: "REMARKS" };
const midY = (sp) => sp.y + sp.h / 2;

export function repairHeaderSpans(spans) {
  const live = spans.filter((sp) => !sp.rot && String(sp.str || "").trim()).map((sp) => ({ ...sp, str: String(sp.str).trim() }));
  const rest = spans.filter((sp) => sp.rot || !String(sp.str || "").trim());
  const anchors = live.filter((sp) => FINISH_ANCHOR.test(norm(sp.str)) || surfaceOf(sp.str) === "ceiling");
  if (!anchors.length) return spans;
  const nearAnchor = (sp, lines) => anchors.some((a) => Math.abs(midY(sp) - midY(a)) <= Math.max(a.h, sp.h) * lines);
  // stacked wrapped headers: two words one above the other (shared column, gap under ~a line)
  // that read as ONE recognised header when joined — WALL/BASE, ROOM/NAME, FLOOR/FINISH
  const gone = new Set();
  for (const top of live) {
    if (gone.has(top) || !nearAnchor(top, 2.2)) continue;
    for (const low of live) {
      if (low === top || gone.has(low) || !(low.y > top.y) || !nearAnchor(low, 2.2)) continue;
      const gap = low.y - (top.y + top.h);
      const xo = Math.min(top.x + top.w, low.x + low.w) - Math.max(top.x, low.x);
      if (gap > Math.max(top.h, low.h) * 0.6 || xo <= 0) continue;
      const joined = `${top.str} ${low.str}`;
      // A group label can repeat the surface of the actual column below
      // (FLOORING over FLOORING MATERIAL). Keep the column, not its group.
      if (surfaceOf(top.str) && (surfaceOf(top.str) === surfaceOf(low.str)
          || surfaceOf(top.str) === "walls" && surfaceOf(low.str)?.startsWith("wall:"))) {
        gone.add(top); break;
      }
      if (xo <= Math.min(top.w, low.w) * 0.4) continue;
      const sj = surfaceOf(joined);
      if (!sj || (surfaceOf(top.str) === sj && surfaceOf(low.str) === sj)) continue;
      const x0 = Math.min(top.x, low.x), x1 = Math.max(top.x + top.w, low.x + low.w);
      top.str = CANON_HEADER[sj] || joined; top.x = x0; top.w = x1 - x0;     // the joined word sits on the header line, level with its neighbours
      if (sj === "ceiling") top.y = low.y;
      gone.add(low);
      break;
    }
  }
  const kept = live.filter((sp) => !gone.has(sp));
  const line = kept.filter((sp) => nearAnchor(sp, 0.75));
  for (const sp of line) {
    // Canonicalize these compound columns only; distinct number-header
    // spellings must survive so duplicate room columns still raise a warning.
    if (/^FLOOR(ING)?MATERIAL$/.test(norm(sp.str))) {
      // The reader anchors a header at its text center. Keeping MATERIAL's
      // width after replacing the phrase shifts FLOOR into its neighbour.
      sp.w *= sp.str.split(/\s+/)[0].length / sp.str.length;
    }
    if (/^(NORTH|EAST|SOUTH|WEST)WALL$/.test(norm(sp.str))) {
      const direction = sp.str.split(/\s+/)[0];
      sp.w *= direction.length / sp.str.length;
      sp.str = direction;
    }
    if (/^FLOOR(ING)?MATERIAL$|^WALLBASE$|^CEIL(ING)?FINISH$/.test(norm(sp.str)))
      sp.str = CANON_HEADER[surfaceOf(sp.str)];
  }
  // single-letter directions, once at least two sit on the header line
  const letters = line.filter((sp) => DIR_NAME[sp.str.toUpperCase()]);
  if (letters.length >= 2) for (const sp of letters) sp.str = DIR_NAME[sp.str.toUpperCase()];
  // a NO. / NUMBER column beside a ROOM NAME (or SPACE NAME) one: number, then name
  const num = line.filter((sp) => /^(NO|NUM|NUMBER)\.?$/i.test(sp.str));
  const nameCol = line.find((sp) => /^(ROOM|SPACE)\s+NAME$/i.test(sp.str));
  if (num.length && nameCol) { for (const n of num) n.str = "ROOM"; nameCol.str = "NAME"; }
  return [...kept, ...rest];
}

/** Header words the reader recognised as a column but did not keep, found on the table's header
 * line — a column that would otherwise vanish without a trace. */
function droppedHeaders(spans, table) {
  const have = new Set(table.headers.map(norm));
  const anchor = spans.find((sp) => FINISH_ANCHOR.test(norm(sp.str)) && table.headers.some((h) => norm(h) === norm(sp.str)));
  if (!anchor) return [];
  const [x0, x1] = table.region ? [table.region[0] - 4, table.region[2] + 4] : [-Infinity, Infinity];
  const seen = new Set();
  return spans.filter((sp) => !sp.rot && Math.abs(midY(sp) - midY(anchor)) <= Math.max(anchor.h, sp.h) * 0.75
      && sp.x + sp.w / 2 >= x0 && sp.x + sp.w / 2 <= x1 && surfaceOf(sp.str) && !have.has(norm(sp.str)))
    .map((sp) => sp.str.trim()).filter((w) => (seen.has(w) ? false : seen.add(w)));
}

// A mostly blank optional REMARKS column can prevent the shared reader from
// recovering the recurring data-column starts. Read the same table without
// that sparse strip, then bind its original text to the unchanged row boxes.
// No room rows or source values are synthesized, and the retry must preserve
// every header and every row before it can replace the first read.
function recoverSparseRemarks(spans, key, table) {
  const remark = table.headers.filter((h) => surfaceOf(h) === "remarks");
  if (remark.length !== 1 || !table.region || table.rows.length < 2) return table;
  const header = remark[0], numbers = table.headers.filter((h) => surfaceOf(h) === "number");
  if (numbers.length !== 1) return table;
  const id = numbers[0], marked = table.rows.filter((r) => r.cells[header]?.bbox);
  if (!marked.length || marked.length === table.rows.length) return table;
  const edge = Math.min(...marked.map((r) => r.cells[header].bbox[0]));
  const height = Math.min(...table.rows.map((r) => r.cells[id]?.bbox)
    .filter(Boolean).map((b) => b[3] - b[1]));
  if (!Number.isFinite(height) || height <= 0) return table;
  const [x0, y0, x1, y1] = table.region;
  const main = spans.filter((s) => s.x >= x0 - height && s.x < edge
    && s.y >= y0 - height && s.y <= y1 + height && surfaceOf(s.str) !== "remarks");
  const core = extractAllTables({ key, sheet_number: null, spans: main }, "room-finish")
    .find((t) => t.rows.length === table.rows.length
      && t.headers.length === table.headers.length - 1
      && t.headers.every((h) => table.headers.includes(h)));
  if (!core) return table;
  const paired = core.rows.map((r) => table.rows.find((old) => old.cells[id]?.bbox && r.cells[id]?.bbox
    && old.cells[id].text === r.cells[id].text
    && Math.abs(old.cells[id].bbox[1] - r.cells[id].bbox[1]) < height * .25));
  if (paired.some((r) => !r) || new Set(paired).size !== table.rows.length) return table;
  const filled = (rows) => rows.reduce((n, r) => n + Object.entries(r.cells)
    .filter(([h, c]) => h !== header && c.text?.trim()).length, 0);
  if (filled(core.rows) <= filled(table.rows)) return table;
  const rows = core.rows.map((r, i) => {
    const top = r.cells[id].bbox[1] - height * .25;
    const bottom = i + 1 < core.rows.length ? core.rows[i + 1].cells[id].bbox[1] - height * .25 : y1;
    const cells = { ...r.cells };
    // Retain adjacent wrapped lines at the existing cell's own left edge.
    // The next keyed row bounds the continuation; a large vertical gap also
    // stops the last row from absorbing unrelated text further down the page.
    for (const [h, cell] of Object.entries(cells)) {
      let bbox = [...cell.bbox], text = cell.text;
      const following = spans.filter((s) => Math.abs(s.x - bbox[0]) <= height * .1
        && s.y >= bbox[3] - height * .25
        && midY(s) < (i + 1 < core.rows.length ? bottom : Infinity))
        .sort((a, b) => a.y - b.y || a.x - b.x);
      for (const s of following) {
        if (s.y - bbox[3] > Math.max(height, s.h) * .6) break;
        text += ` ${s.str}`;
        bbox = [Math.min(bbox[0], s.x), Math.min(bbox[1], s.y),
          Math.max(bbox[2], s.x + s.w), Math.max(bbox[3], s.y + s.h)];
      }
      cells[h] = { ...cell, text, bbox };
    }
    const parts = spans.filter((s) => s.x >= edge - .5 && s.x + s.w <= x1 + height
      && midY(s) >= top && midY(s) < bottom)
      .sort((a, b) => a.y - b.y || a.x - b.x);
    if (!parts.length) return { ...r, cells };
    const bbox = [Math.min(...parts.map((s) => s.x)), Math.min(...parts.map((s) => s.y)),
      Math.max(...parts.map((s) => s.x + s.w)), Math.max(...parts.map((s) => s.y + s.h))];
    return { ...r, cells: { ...cells, [header]: { text: parts.map((s) => s.str).join(" "), bbox } } };
  });
  return { ...core, headers: table.headers, rows, region: table.region, anchors: table.anchors };
}

// One table's rows as Rooms. cols: [[header, surface]] (surface from surfaceOf, null when the column is not one).
function roomRows(t, cols) {
  const rooms = [];
  for (const row of t.rows || []) {
    const room = { number: "", name: "", floor: [], base: [], walls: {}, ceiling: [], remarks: "", as_written: {}, cells: {} };
    for (const [h, surf] of cols) {
      const cell = row.cells?.[h];
      if (!surf || !cell?.text) continue;
      const text = String(cell.text).trim();
      room.as_written[surf] = text;
      if (cell.bbox) room.cells[surf] = cell.bbox;
      if (surf === "number") room.number = text;
      else if (surf === "name") room.name = text;
      else if (surf === "remarks") room.remarks = text;
      else if (surf.startsWith("wall:")) room.walls[surf.slice(5)] = tagsIn(text);
      else if (surf === "walls") room.walls[cols.filter(([, s]) => s === "walls").length > 1 ? h : "all"] = tagsIn(text);
      else room[surf] = tagsIn(text);
    }
    // the index keys each row by its room number even when no column header reads as one
    if (!room.number && row.key && /\d/.test(String(row.key))) room.number = String(row.key);
    // a typical-room row (no number, a name) is kept: "PATIENT ROOMS" applies to every patient room
    if (!room.number && !room.name) room.number = String(row.key || "");
    rooms.push(room);
  }
  return rooms;
}

/**
 * The room finish schedules the PLAN INDEX already read (graph.tables, kind "room-finish": the vector-grid table
 * reader keeps each cell in its own column, which a text-only read of a grouped header — FLOOR FINISHES / MATERIAL,
 * WALL FINISHES N E S W — does not). Same Room shape as readRoomFinishSchedules; bboxes stay in the index's page
 * fractions.
 */
// The index joins a grouped header's words into one name ("FLOORING FLOORING MATERIAL", "FLOOR FINISHES MATERIAL",
// "WALL FINISHES N", "WALL 2"): the strict surfaceOf misses those, so an index header falls back to the surface word
// it contains. Base before walls ("WALL BASE" is the base); a trailing direction makes a wall face.
export function indexSurfaceOf(header) {
  const strict = surfaceOf(header);
  if (strict) return strict;
  const words = String(header || "").toUpperCase().replace(/[^A-Z0-9 ]+/g, " ").split(/\s+/).filter(Boolean);
  const has = (re) => words.some((w) => re.test(w));
  if (has(/^BASE$|^COVEBASE$/)) return "base";
  if (has(/^FLOOR(S|ING)?$|^FLR$/)) return "floor";
  if (has(/^CEIL(ING)?S?$|^CLG$/)) return "ceiling";
  if (has(/^WALLS?$/)) {
    const dir = WALL_DIRS[words[words.length - 1]];
    return dir ? `wall:${dir}` : "walls";
  }
  if (has(/^REMARKS?$|^NOTES?$|^COMMENTS?$/)) return "remarks";
  if (has(/^NAME$/)) return "name";
  if (has(/^(NO|NUM|NUMBER|RM)$/) || words.join(" ") === "ROOM") return "number";
  return null;
}

export function roomFinishTablesFromIndex(indexTables) {
  const tables = [], warnings = [];
  for (const t of indexTables || []) {
    const headers = t.headers || [...new Set((t.rows || []).flatMap((r) => Object.keys(r.cells || {})))];
    const cols = headers.map((h) => [h, indexSurfaceOf(h)]);
    if (!cols.some(([, s]) => s === "floor" || s === "base")) {
      warnings.push(`the indexed schedule "${t.title?.text || t.title || "untitled"}" has no column that reads as FLOOR or BASE (headers: ${headers.join(", ")})`);
    }
    const rooms = roomRows(t, cols);
    if (rooms.length) tables.push({ headers, region: t.region || null, rooms, warnings: [], sheet: t.sheet || null });
  }
  return { tables, warnings };
}

/**
 * Every room finish schedule on a sheet.
 * @param {Array<{str,x,y,w,h,rot?}>} spans image px
 * @param {string} key the sheet key (cells cite it)
 * @returns {{ tables: Array<{ headers: string[], region: number[]|null, rooms: Room[], warnings: string[] }>, warnings: string[] }}
 *   Room = { number, name, floor[], base[], walls: {N,E,S,W}|{all}, ceiling[],
 *            remarks, as_written: {surface: text}, cells: {surface: bbox} }
 *   warnings: layouts the reader cannot place, said out loud instead of dropped (a column
 *   whose header it did not keep, two columns that both read as the room number)
 */
export function readRoomFinishSchedules(spans, key = "sheet") {
  const tables = [], warnings = [];
  const fixed = repairHeaderSpans(spans);
  for (const initial of extractAllTables({ key, sheet_number: null, spans: fixed }, "room-finish")) {
    const t = recoverSparseRemarks(fixed, key, initial);
    const cols = t.headers.map((h) => [h, surfaceOf(h)]);
    if (!cols.some(([, s]) => s === "floor" || s === "base")) continue;    // not a finish table
    const tw = [];
    const dup = cols.map(([, s]) => s).filter((s, i, a) => s && a.indexOf(s) !== i);
    for (const d of new Set(dup)) tw.push(`two columns both read as "${d}" (${cols.filter(([, s]) => s === d).map(([h]) => h).join(" + ")}) — the later one overwrites the earlier; check the header`);
    for (const w of droppedHeaders(fixed, t)) tw.push(`header "${w}" looks like a finish column but was not read — its values are missing from this table`);
    const rooms = roomRows(t, cols);
    if (rooms.length) { tables.push({ headers: t.headers, region: t.region || null, rooms, warnings: tw }); warnings.push(...tw); }
  }
  return { tables, warnings };
}

const wallTags = (r) => [...new Set(Object.values(r.walls).flat())];
// tag identity is tags.js's normTag (CPT 1 == CPT1 == CPT-1); the map keeps the
// first spelling seen so a difference still shows the tag as it was written
const setOf = (xs) => {
  const m = new Map();
  for (const t of xs || []) if (!m.has(normTag(t))) m.set(normTag(t), String(t).toUpperCase().replace(/\s+/g, ""));
  return m;
};
const same = (a, b) => a.size === b.size && [...a.keys()].every((x) => b.has(x));

/**
 * The schedule vs the parsed rooms (model.rooms / scopes, the same index the
 * room binder builds). Per numbered room and surface (floor, base, wall):
 * agree, or a difference naming both readings. A surface the schedule leaves
 * blank or "as existing" is not compared (nothing to disagree with).
 */
export function compareWithParsedRooms(tables, parsedRooms, parsedScopes) {
  const { index } = buildRoomIndex(parsedRooms || [], parsedScopes || []);
  const differs = [], agrees = [], scheduleOnly = [];
  const seen = new Set();
  for (const t of tables) for (const r of t.rooms) {
    const num = canonRoomNo(r.number);
    if (!num || !/\d/.test(num)) continue;          // typical-room rows have no number to join on
    seen.add(num);
    const m = index.get(num);
    if (!m) { scheduleOnly.push({ room: r.number, name: r.name }); continue; }
    for (const [surface, sched, model] of [["floor", r.floor, m.floorTags], ["base", r.base, m.baseTags], ["wall", wallTags(r), m.wallTags]]) {
      if (!sched.length) continue;
      const a = setOf(sched), b = setOf(model);
      if (same(a, b)) agrees.push({ room: r.number, surface });
      else differs.push({ room: r.number, name: r.name, surface, schedule: [...a.values()], parse: [...b.values()], cell: r.cells[surface === "wall" ? Object.keys(r.cells).find((k) => k.startsWith("wall")) : surface] || null });
    }
  }
  const parseOnly = [...index.keys()].filter((k) => !seen.has(k)).map((k) => ({ room: index.get(k).room.number, name: index.get(k).room.name || "" }));
  return { agrees: agrees.length, differs, schedule_only: scheduleOnly, parse_only: parseOnly };
}

/** Every finish tag the schedule names, with the surface(s) it is used on and
 * how many rooms use it — largest first. */
export function scheduleTags(tables) {
  const by = new Map();
  const add = (tag, surface, room) => {
    const k = tag.toUpperCase();
    const e = by.get(k) || { tag: k, surfaces: new Set(), rooms: new Set(), bySurface: new Map() };
    e.surfaces.add(surface); e.rooms.add(room);
    if (!e.bySurface.has(surface)) e.bySurface.set(surface, new Set());
    e.bySurface.get(surface).add(room);
    by.set(k, e);
  };
  for (const t of tables) for (const r of t.rooms) {
    const id = r.number || r.name;
    for (const tag of r.floor) add(tag, "floor", id);
    for (const tag of r.base) add(tag, "base", id);
    for (const tag of wallTags(r)) add(tag, "wall", id);
    for (const tag of r.ceiling) add(tag, "ceiling", id);
  }
  return [...by.values()].map((e) => ({ tag: e.tag, surfaces: [...e.surfaces], rooms: e.rooms.size,
    rooms_by_surface: Object.fromEntries([...e.bySurface].map(([surface, rooms]) => [surface, rooms.size])) }))
    .sort((a, b) => b.rooms - a.rooms || a.tag.localeCompare(b.tag));
}

/** The category a schedule tag seeds a condition with (scheduleParse.js's
 * vocabulary): its first surface; wall / ceiling never default-on. */
export function categoryOfTag(entry) {
  const s = entry.surfaces;
  if (s.includes("floor")) return "floor";
  if (s.includes("base")) return "base";
  if (s.includes("wall")) return "wall";
  return "ceiling";
}

/** Is this schedule tag already a condition? `existing` is a Set of normTag keys (the canvas builds it
 * from its conditions), so CPT-1 finds a condition typed "CPT1" or "cpt 1". */
export const isExistingTag = (existing, tag) => existing.has(normTag(tag));
