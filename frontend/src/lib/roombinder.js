// Room binder — v1 pure core (no DOM, no pdfjs; node-testable).
//
// The auto-proposer's text side: a parsed room's NUMBER is the join key between
// the model (rooms + scopes from the parse) and the sheet (pdf.js text items).
// The canvas owns flooding/tracing (One-Click machinery); this module owns:
//   canonRoomNo       normalize a room number for exact matching
//   buildRoomIndex    parsed rooms + scopes → number → {room, tags by surface}
//   findRoomLabels    page text items → matched labels in image px
//   dedupeBindings    collapse re-found regions; resolve number conflicts
//   ringCentroid      anchor point for the same-region test

// trim → uppercase → collapse internal whitespace → strip trailing .,:; —
// leading zeros and letters are load-bearing ("A101", "0101", "1-01").
export function canonRoomNo(s) {
  return String(s == null ? "" : s)
    .trim()
    .toUpperCase()
    .replace(/\s+/g, " ")
    .replace(/\s*[.,:;]+$/, "");
}

// tag equality is case/space-insensitive ("rb-1" ≡ "RB - 1" ≡ "RB-1")
const normTag = (t) => String(t == null ? "" : t).toUpperCase().replace(/\s+/g, "");

// schedule-convention fallback when no scope classifies a tag:
// RB-/WB-/B- prefixes read as wall base, WT-/WC- as wall finishes.
const BASE_TAG_RE = /^(RB|WB|B)-?\d/i;
const WALL_TAG_RE = /^(WT|WC)-?\d/i;

// rooms + scopes → { index: Map<canonRoomNo(number), {room, floorTags, baseTags,
// wallTags, otherTags}>, unnumbered: [rooms with no number] }.
// Per-tag classification order:
//   1. the room's own extraction-time surface split (finish_floor/base/wall) wins;
//   2. else the scope whose finish_tag matches — preferring one that lists this
//      room — classifies by surface/flooring_type (wall → wall; base → base;
//      stairs/transition → other; anything else → floor);
//   3. else the schedule-convention regexes; default floor.
export function buildRoomIndex(rooms, scopes) {
  const index = new Map();
  const unnumbered = [];
  const scopeList = Array.isArray(scopes) ? scopes : [];
  for (const room of rooms || []) {
    if (!room) continue;
    const num = canonRoomNo(room.number);
    if (!num) { unnumbered.push(room); continue; }
    if (index.has(num)) continue;          // duplicate room number — first one wins
    const entry = { room, floorTags: [], baseTags: [], wallTags: [], otherTags: [] };
    const splits = [
      [new Set((room.finish_floor || []).map(normTag)), entry.floorTags],
      [new Set((room.finish_base || []).map(normTag)), entry.baseTags],
      [new Set((room.finish_wall || []).map(normTag)), entry.wallTags],
    ];
    for (const tag of room.finish_tags || []) {
      const k = normTag(tag);
      if (!k) continue;
      const split = splits.find(([set]) => set.has(k));
      if (split) { split[1].push(tag); continue; }
      const matches = scopeList.filter((s) => s && normTag(s.finish_tag) === k);
      const sc = matches.find((s) => (s.room_ids || []).includes(room.id)) || matches[0];
      if (sc) {
        if (sc.surface === "wall") entry.wallTags.push(tag);
        else if (sc.flooring_type === "base") entry.baseTags.push(tag);
        else if (sc.flooring_type === "stairs" || sc.flooring_type === "transition") entry.otherTags.push(tag);
        else entry.floorTags.push(tag);
        continue;
      }
      if (BASE_TAG_RE.test(k)) entry.baseTags.push(tag);
      else if (WALL_TAG_RE.test(k)) entry.wallTags.push(tag);
      else entry.floorTags.push(tag);
    }
    index.set(num, entry);
  }
  return { index, unnumbered };
}

// pdf.js getTextContent().items → matched room labels [{num, x, y}] in image px.
// `vt` is the viewport.transform at the SAME scale the panel rastered at — the
// item's origin projects exactly like sheets.js detectScale / oneclick.js
// textSpansInBox (x = t[4], y = t[5] of vt ∘ item.transform). A label matches
// only when its canonical text EXACTLY equals an index key. The title-block
// region (lower-right: x > W*0.55 && y > H*0.5) is excluded — finish schedules
// and keynote tables repeat room numbers there.
export function findRoomLabels(items, vt, index, W, H) {
  const out = [];
  for (const it of items || []) {
    const num = canonRoomNo(it && it.str);
    if (!num || !index.has(num)) continue;
    const m = it.transform;
    if (!m) continue;
    const x = vt[0] * m[4] + vt[2] * m[5] + vt[4];
    const y = vt[1] * m[4] + vt[3] * m[5] + vt[5];
    if (x > W * 0.55 && y > H * 0.5) continue;   // title block / schedules
    out.push({ num, x, y });
  }
  return out;
}

// ── unit types (apartments / hotels) — measure the exemplar once, ×N ────────

// The unit a room number belongs to: "A101G" → "A101"; "" when it isn't a room
// number at all. MIRRORS `unit_of` in backend/modules/estimator_guide/
// unit_types.py — one rule, two copies that must agree (this file is pinned by
// scripts/test_roombinder.mjs, the Python by tests/test_unit_types.py).
export function unitOf(roomNumber) {
  const num = String(roomNumber == null ? "" : roomNumber)
    .trim().toUpperCase().replace(/[\s-]/g, "");
  const m = /^([A-Z]{0,2}\d{1,4})[A-Z]{0,2}$/.exec(num);
  return m ? m[1] : "";
}

// Which bound rooms get a unit-count multiplier, and which types must NOT get
// one, decided per binder run. `unitTypes` is the model's parsed table
// (model.unit_types), `keptNums` the run's deduped room numbers, `boundNums`
// every room number the binder has already bound anywhere on the canvas.
//
// A type qualifies only when its count comes from the DOCUMENTS and the drawn
// unit is one of the counted ones: a NATIVE exemplar (listed among its own
// instances) with 2+ stated instances. A borrowed exemplar's room set is
// assumed — fine for the parse roster, which says so in notes, but a canvas
// quantity multiplied off an assumed layout is a fabricated takeoff, so it is
// reported in `suppressed` instead, never applied.
//
// And a multiplier double-counts the moment any SIBLING instance of the type
// is traced individually — Unit A ×10 plus units A102–A110 bound one by one is
// nineteen units of flooring on a ten-unit type. So a type whose non-exemplar
// instances appear in keptNums (this run binds the whole floor plan) or in
// boundNums (an earlier run already did) is suppressed, by name, with the
// reason — the estimator picked the trace-every-unit workflow, and the binder
// follows their lead rather than fighting it.
//
// Returns { byNum: Map<roomNum, {count, name}>, applied: [{name, count}],
// suppressed: [{name, reason}] } — byNum covers exactly the kept rooms that
// should mint under a ×N unit condition.
export function unitMultiplierPlan(unitTypes, keptNums, boundNums) {
  const byNum = new Map();
  const applied = [];
  const suppressed = [];
  const kept = [...(keptNums || [])];
  const seen = new Set([...kept, ...(boundNums || [])]);
  const qualifying = (unitTypes || []).filter((t) =>
    t && t.exemplar && (t.instances || []).includes(t.exemplar) && (t.instances || []).length > 1);
  // two types claiming one exemplar can't both multiply the same rooms — ambiguity
  // is suppressed outright rather than resolved by list order
  const exemplarUses = new Map();
  for (const t of qualifying) exemplarUses.set(t.exemplar, (exemplarUses.get(t.exemplar) || 0) + 1);
  // a suppression is only worth SAYING when this run touches the type's rooms —
  // otherwise every binder run on an unrelated sheet would repeat it
  const relevant = (t) => kept.some((num) => {
    const u = unitOf(num);
    return u === t.exemplar || (t.instances || []).includes(u);
  });
  for (const t of (unitTypes || [])) {
    if (!t || !t.name) continue;
    if (!qualifying.includes(t)) {
      if (t.exemplar && (t.instances || []).length > 1 && relevant(t)) {
        suppressed.push({ name: t.name, reason: "its drawn unit belongs to another type — trace its units directly" });
      }
      continue;   // no instances stated (the parse already raised that gap) or ×1 — nothing to do
    }
    if (exemplarUses.get(t.exemplar) > 1) {
      if (relevant(t)) suppressed.push({ name: t.name, reason: `two unit types claim unit ${t.exemplar}` });
      continue;
    }
    const siblings = new Set(t.instances.filter((u) => u !== t.exemplar));
    const traced = [...seen].find((num) => siblings.has(unitOf(num)));
    if (traced) {
      if (relevant(t)) suppressed.push({ name: t.name, reason: `unit ${unitOf(traced)} is traced individually` });
      continue;
    }
    const mine = kept.filter((num) => unitOf(num) === t.exemplar);
    if (!mine.length) continue;
    for (const num of mine) byNum.set(num, { count: t.instances.length, name: t.name });
    applied.push({ name: t.name, count: t.instances.length });
  }
  return { byNum, applied, suppressed };
}

// Shoelace centroid of a closed ring (vertex mean for degenerate rings) — the
// anchor for dedupeBindings' same-region test.
export function ringCentroid(ring) {
  const n = (ring || []).length;
  if (!n) return [0, 0];
  let a = 0, cx = 0, cy = 0;
  for (let i = 0; i < n; i++) {
    const [x1, y1] = ring[i], [x2, y2] = ring[(i + 1) % n];
    const w = x1 * y2 - x2 * y1;
    a += w; cx += (x1 + x2) * w; cy += (y1 + y2) * w;
  }
  if (Math.abs(a) < 1e-9) {
    let sx = 0, sy = 0;
    for (const [x, y] of ring) { sx += x; sy += y; }
    return [sx / n, sy / n];
  }
  return [cx / (3 * a), cy / (3 * a)];
}

// bindings: [{num, ring, areaPx, cx, cy, x, y, …}] after flood+trace (cx,cy =
// region centroid; x,y = the label that seeded it). Two entries are the SAME
// region when their centroids sit within epsPx AND their areas within 2% — the
// flood is deterministic, so a re-found region reproduces both. Same num → a
// plain duplicate (the same room tagged twice); different num → a CONFLICT
// (two numbers claim one region) — the binding whose label sits closest to the
// region centroid wins. Returns {kept, dropped}; dropped entries carry
// reason: "duplicate" | "conflict" and kept_num (the number that kept the region).
export function dedupeBindings(bindings, epsPx = 12) {
  const kept = [];
  const dropped = [];
  const same = (a, b) =>
    Math.hypot(a.cx - b.cx, a.cy - b.cy) <= epsPx &&
    Math.abs(a.areaPx - b.areaPx) <= 0.02 * Math.max(Math.abs(a.areaPx), Math.abs(b.areaPx));
  const labelDist = (b) =>
    (Number.isFinite(b.x) && Number.isFinite(b.y)) ? Math.hypot(b.x - b.cx, b.y - b.cy) : Infinity;
  for (const b of bindings || []) {
    if (!b) continue;
    const i = kept.findIndex((k) => same(k, b));
    if (i === -1) { kept.push(b); continue; }
    const k = kept[i];
    if (k.num === b.num) { dropped.push({ ...b, reason: "duplicate", kept_num: k.num }); continue; }
    if (labelDist(b) < labelDist(k)) {
      kept[i] = b;
      dropped.push({ ...k, reason: "conflict", kept_num: b.num });
    } else {
      dropped.push({ ...b, reason: "conflict", kept_num: k.num });
    }
  }
  return { kept, dropped };
}
