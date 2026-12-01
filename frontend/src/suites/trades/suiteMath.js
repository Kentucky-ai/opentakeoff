// SPDX-License-Identifier: AGPL-3.0-only
// Copyright 2026 Kentucky AI and the OpenTakeoff contributors. Ported from Kentucky-ai/opentakeoff (7e3986b);
// see THIRD-PARTY-NOTICES.md.
// Ported verbatim (types stripped) from the open-source app, Kentucky-ai/opentakeoff web/src/lib/suiteMath.ts at
// 7e3986b. The backend twin is backend/suites/trade_math.py; both replay the same known answers
// (backend/tests/fixtures/oss_trade_math_known_answers.json; scripts/test_trade_suites.mjs). Change all three together.
//
// Trade-suite quantity math — pure, no DOM, no React, no session.
//
// Every function here turns quantities the estimator (or an agent) already
// measured — plan areas, plan lengths, counts, elevation rings — into the
// trade quantities that follow from them: sloped roof area, true hip length,
// lap-siding pieces, soffit area, mullion lengths, wire footage, hangers.
// Nothing here measures a drawing and nothing here invents an input: a value
// the documents must supply (a roof pitch, a soffit depth, a hanger spacing)
// is a required argument, and an allowance is always reported as one.
//
// Units are feet, square feet and inches where named (_in). Points are [x, y]
// with y DOWN (image space), already in feet: multiply image px by the sheet's
// feet-per-px before calling.

import { polygon as turfPolygon, featureCollection } from "@turf/helpers";
import turfDifference from "@turf/difference";
import { tx } from "../../i18n/index.js";

const r2 = (n) => Math.round(n * 100) / 100;
const r3 = (n) => Math.round(n * 1000) / 1000;
const r4 = (n) => Math.round(n * 10000) / 10000;
const ceil = (n) => Math.ceil(n - 1e-9);

/** Length of an open polyline. */
export function polylineLength(pts) {
  let n = 0;
  for (let i = 1; i < pts.length; i++) n += Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
  return n;
}

/** A closed ring without a repeated closing point (one is dropped if present). */
function openRing(pts) {
  if (pts.length > 1) {
    const a = pts[0], b = pts[pts.length - 1];
    if (Math.abs(a[0] - b[0]) < 1e-9 && Math.abs(a[1] - b[1]) < 1e-9) return pts.slice(0, -1);
  }
  return pts;
}

/** Perimeter of a closed ring. */
export function ringPerimeter(pts) {
  const p = openRing(pts);
  return p.length < 2 ? 0 : polylineLength([...p, p[0]]);
}

/** Area of a closed ring (shoelace, absolute). */
export function ringAreaSf(pts) {
  const p = openRing(pts);
  let a = 0;
  for (let i = 0; i < p.length; i++) {
    const [x1, y1] = p[i], [x2, y2] = p[(i + 1) % p.length];
    a += x1 * y2 - x2 * y1;
  }
  return Math.abs(a) / 2;
}

export function bbox(pts) {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const [x, y] of pts) { x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y); }
  return { x0, y0, x1, y1, w: x1 - x0, h: y1 - y0 };
}

// ── Roofing ────────────────────────────────────────────────────────────────

/**
 * A roof pitch as rise per 12 of run. Accepts 6, "6", "6/12", "6:12",
 * "6 in 12", low-slope "1/4 per ft" / "1/4\" per foot" (= 0.25/12),
 * percent ("2%" = 0.24/12), degrees ("22.5 deg", "22.5°"), and
 * ratios ("1:48" = 0.25/12, "1/4:12").
 * Returns null for anything it cannot read — never a guess.
 */
export function parsePitch(raw) {
  if (typeof raw === "number") return Number.isFinite(raw) && raw >= 0 && raw <= 48 ? raw : null;
  if (typeof raw !== "string") return null;
  const s = raw.trim().toLowerCase().replace(/["”″]/g, "");

  // Percent: "2%" -> 2 units rise per 100 run -> rise per 12 is 0.24
  let m = s.match(/^(\d+(?:\.\d+)?)\s*(?:%|pct|percent)$/);
  if (m) return parsePitch(r4(12 * (Number(m[1]) / 100)));

  // Degrees: "22.5 deg", "22.5°" -> rise per 12 is 12 * tan(angle)
  m = s.match(/^(\d+(?:\.\d+)?)\s*(?:°|deg(?:ree)?s?\.?)$/);
  if (m) {
    const deg = Number(m[1]);
    if (deg < 0 || deg >= 90) return null;
    return parsePitch(r3(12 * Math.tan((deg * Math.PI) / 180)));
  }

  // Ratio with fraction rise: "1/4:12", "1/4 in 12", "1/4 / 12"
  m = s.match(/^(\d+)\s*\/\s*(\d+)\s*(?::|\/|in)\s*(\d+(?:\.\d+)?)$/);
  if (m && Number(m[2]) > 0 && Number(m[3]) > 0) {
    const rise = Number(m[1]) / Number(m[2]);
    const run = Number(m[3]);
    return parsePitch(r4(12 * (rise / run)));
  }

  // Low-slope per foot: "1/4 per ft" (= 0.25/12), "1/4\" per foot"
  m = s.match(/^(\d+)\s*\/\s*(\d+)\s*(?:in(?:ch)?\s*)?(?:per|\/)\s*(?:ft|foot|')$/);
  if (m && Number(m[2]) > 0) return parsePitch(Number(m[1]) / Number(m[2]));   // inches of rise per foot = rise per 12

  m = s.match(/^(\d+(?:\.\d+)?)\s*(?:in(?:ch)?\s*)?(?:per|\/)\s*(?:ft|foot|')$/);
  if (m) return parsePitch(Number(m[1]));

  // Ratio: "1:48", "6:12", "4:12" or "1 in 48", "6 in 12"
  m = s.match(/^(\d+(?:\.\d+)?)\s*(?::|in)\s*(\d+(?:\.\d+)?)$/);
  if (m && Number(m[2]) > 0) {
    const rise = Number(m[1]);
    const run = Number(m[2]);
    return parsePitch(r4(12 * (rise / run)));
  }

  // Standard rise over 12: "6/12", "0.25/12"
  m = s.match(/^(\d+(?:\.\d+)?)\s*\/\s*12$/);
  if (m) return parsePitch(Number(m[1]));

  // Plain number: "6", "0" (already rise per 12)
  m = s.match(/^\d+(?:\.\d+)?$/);
  if (m) return parsePitch(Number(s));

  return null;
}

/** Sloped length ÷ plan length for a line running straight up the slope (rakes, and the roof area). */
export const slopeFactor = (risePer12) => Math.sqrt(1 + (risePer12 / 12) ** 2);

/** True ÷ plan length for a hip or valley between two planes of the SAME pitch (45° in plan). */
export const hipValleyFactor = (risePer12) => Math.sqrt(1 + (risePer12 / 12) ** 2 / 2);

export function roofQuantities(inp) {
  const sf = slopeFactor(inp.pitch), hf = hipValleyFactor(inp.pitch);
  const e = inp.edges;
  const cutUp = e.hip + e.valley > 0;
  const waste = inp.waste_pct ?? (cutUp ? 15 : 10);
  const sloped = inp.plan_sf * sf;
  const trueEdges = { eave: e.eave, rake: e.rake * sf, ridge: e.ridge, hip: e.hip * hf, valley: e.valley * hf };
  const iw = inp.ice_water ?? {};
  const iceEave = iw.eave_ft ? trueEdges.eave * iw.eave_ft : 0;
  const iceValley = iw.valley_ft ? trueEdges.valley * iw.valley_ft : 0;
  const notFigured = [];
  if (!iw.eave_ft) notFigured.push("ice & water at eaves (pass ice_water.eave_ft from the spec or code)");
  if (!iw.valley_ft && e.valley > 0) notFigured.push("ice & water in valleys (pass ice_water.valley_ft)");
  return {
    pitch: `${r2(inp.pitch)}/12`,
    slope_factor: r4(sf),
    hip_valley_factor: r4(hf),
    plan_sf: r2(inp.plan_sf),
    sloped_sf: r2(sloped),
    squares: r2(sloped / 100),
    waste_pct: waste,
    waste_source: inp.waste_pct === undefined ? `suite allowance (${cutUp ? "hips or valleys present" : "no hips or valleys"}) — override with your standard` : "stated",
    squares_with_waste: r2((sloped * (1 + waste / 100)) / 100),
    edges_plan_lf: { eave: r2(e.eave), rake: r2(e.rake), ridge: r2(e.ridge), hip: r2(e.hip), valley: r2(e.valley) },
    edges_true_lf: { eave: r2(trueEdges.eave), rake: r2(trueEdges.rake), ridge: r2(trueEdges.ridge), hip: r2(trueEdges.hip), valley: r2(trueEdges.valley) },
    drip_edge_lf: r2(trueEdges.eave + trueEdges.rake),
    starter_lf: r2(trueEdges.eave),
    ridge_cap_lf: r2(trueEdges.ridge + trueEdges.hip),
    underlayment_sf: r2(sloped),
    ...(iceEave + iceValley > 0 ? { ice_water_sf: r2(iceEave + iceValley) } : {}),
    not_figured: notFigured,
  };
}

// ── Siding ─────────────────────────────────────────────────────────────────

/** The bottom edges of an elevation ring: horizontal edges lying on its lowest line (y is down). */
export function bottomEdges(ring, tolFt = 0.5) {
  const p = openRing(ring);
  if (p.length < 3) return [];
  const maxY = Math.max(...p.map((q) => q[1]));
  const out = [];
  for (let i = 0; i < p.length; i++) {
    const a = p[i], b = p[(i + 1) % p.length];
    const flat = Math.abs(a[1] - b[1]) <= tolFt * 0.25 || Math.abs(a[1] - b[1]) <= 0.02 * Math.abs(a[0] - b[0]);
    if (flat && maxY - a[1] <= tolFt && maxY - b[1] <= tolFt) out.push([a, b]);
  }
  return out;
}

/**
 * Starter runs along a wall's bottom edges, with the doors that sit on that
 * line cut out (no starter across a door opening). A bottom edge that lies
 * on another wall shape's edge on the same sheet gets no starter (covers a
 * gable above a wall and a wall split at a floor line). Each run is a 2-point
 * segment in the ring's own units; tol is in those units too.
 */
export function starterRuns(wall, doors, tol, otherWalls = []) {
  const cuts = [];   // [xmin, xmax, y] of each cut
  for (const d of doors) {
    for (const [a, b] of bottomEdges(d, tol)) {
      cuts.push([Math.min(a[0], b[0]), Math.max(a[0], b[0]), (a[1] + b[1]) / 2]);
    }
  }
  for (const w of otherWalls) {
    const p = openRing(w);
    if (p.length < 3) continue;
    const maxY = Math.max(...p.map((q) => q[1]));
    for (let i = 0; i < p.length; i++) {
      const a = p[i], b = p[(i + 1) % p.length];
      const flat = Math.abs(a[1] - b[1]) <= tol * 0.25 || Math.abs(a[1] - b[1]) <= 0.02 * Math.abs(a[0] - b[0]);
      const isBottom = flat && maxY - a[1] <= tol && maxY - b[1] <= tol;
      if (flat && !isBottom && Math.abs(a[0] - b[0]) > 1e-4) {
        cuts.push([Math.min(a[0], b[0]), Math.max(a[0], b[0]), (a[1] + b[1]) / 2]);
      }
    }
  }
  const out = [];
  for (const [a, b] of bottomEdges(wall, tol)) {
    const y = (a[1] + b[1]) / 2;
    let spans = [[Math.min(a[0], b[0]), Math.max(a[0], b[0])]];
    for (const [c0, c1, cy] of cuts) {
      if (Math.abs(cy - y) > tol) continue;
      spans = spans.flatMap(([s0, s1]) => {
        if (c1 <= s0 || c0 >= s1) return [[s0, s1]                    ];
        const keep = [];
        if (c0 > s0) keep.push([s0, c0]);
        if (c1 < s1) keep.push([c1, s1]);
        return keep;
      });
    }
    // y along the edge, so a slightly sloped bottom keeps its own line
    const yAt = (x) => (b[0] === a[0] ? a[1] : a[1] + ((x - a[0]) * (b[1] - a[1])) / (b[0] - a[0]));
    for (const [s0, s1] of spans) if (s1 - s0 >= tol - 1e-6) out.push([[s0, yAt(s0)], [s1, yAt(s1)]]);
  }
  return out;
}

// SF each opening really takes out of the siding (twin of trade_math.opening_cuts): only the part inside a wall of its
// own sheet, never the part another opening already took, nothing for an opening on a field no sided wall covers.
const closed = (ring) => { const p = ring.map((q) => [q[0], q[1]]); const a = p[0], b = p[p.length - 1]; if (a[0] !== b[0] || a[1] !== b[1]) p.push([a[0], a[1]]); return p; };
const polyOf = (ring) => { try { return ring.length >= 3 ? turfPolygon([closed(ring)]) : null; } catch { return null; } };
const geomArea = (f) => {
  if (!f) return 0;
  const g = f.geometry, polys = g.type === "Polygon" ? [g.coordinates] : g.type === "MultiPolygon" ? g.coordinates : [];
  return polys.reduce((n, rings) => n + rings.reduce((m, r, i) => m + (i === 0 ? 1 : -1) * ringAreaSf(r), 0), 0);
};
const minus = (a, b) => { if (!a || !b) return a; try { return turfDifference(featureCollection([a, b])); } catch { return a; } };
export function openingCuts(walls, openings) {
  const wallPolys = walls.map((w) => [w.sheet, polyOf(w.ring)]).filter(([, p]) => p);
  const earlier = new Map();   // sheet -> the openings already drawn there
  return openings.map((o) => {
    const g = polyOf(o.ring);
    if (!g) return 0;
    let rem = g;
    for (const e of earlier.get(o.sheet) || []) { rem = minus(rem, e); if (!rem) break; }
    earlier.set(o.sheet, [...(earlier.get(o.sheet) || []), g]);
    if (!rem) return 0;
    const remArea = geomArea(rem);
    let inside = 0;
    for (const [sheet, wp] of wallPolys) if (sheet === o.sheet) inside += remArea - geomArea(minus(rem, wp));
    return inside;
  });
}

export function sidingQuantities(inp) {
  const walls = inp.walls.map((w) => {
    const gross = ringAreaSf(w.ring);
    const doorRings = inp.openings.filter((o) => o.sides === 3 && o.sheet === w.sheet).map((o) => o.ring);
    const otherWalls = inp.walls.filter((o) => o.id !== w.id && o.sheet === w.sheet).map((o) => o.ring);
    const starter = starterRuns(w.ring, doorRings, 0.5, otherWalls).reduce((n, [a, b]) => n + Math.hypot(b[0] - a[0], b[1] - a[1]), 0);
    const n = w.n || 1;   // x N identical units (the condition's multiplier)
    return { id: w.id, gross_sf: r2(gross * n), starter_lf: r2(starter * n) };
  });
  const cutSf = openingCuts(inp.walls, inp.openings);
  const openings = inp.openings.map((o, i) => {
    const perim = ringPerimeter(o.ring);
    const bottom = o.sides === 3 ? bottomEdges(o.ring).reduce((n, [a, b]) => n + Math.hypot(b[0] - a[0], b[1] - a[1]), 0) : 0;
    const n = o.n || 1;
    const cuts = cutSf[i] > 1e-6 * Math.max(1, ringAreaSf(o.ring));   // nothing inside a sided wall: no deduction, no trim
    return { id: o.id, sf: r2(cutSf[i] * n), sides: o.sides, trim_lf: cuts ? r2((perim - bottom) * n) : 0 };
  });
  const idle = inp.openings.filter((o, i) => openings[i].sf === 0 && ringAreaSf(o.ring) > 0).map((o) => o.id);
  const gross = walls.reduce((n, w) => n + w.gross_sf, 0);
  const open = openings.reduce((n, o) => n + o.sf, 0);
  const net = Math.max(0, gross - open);
  const waste = inp.waste_pct ?? 10;
  const order = net * (1 + waste / 100);
  const pieces = inp.exposure_in && inp.exposure_in > 0 && inp.piece_length_ft && inp.piece_length_ft > 0
    ? ceil(order / ((inp.exposure_in / 12) * inp.piece_length_ft)) : undefined;
  return {
    walls, openings,
    gross_sf: r2(gross), openings_sf: r2(open), net_sf: r2(net),
    squares: r2(net / 100),
    waste_pct: waste,
    waste_source: inp.waste_pct === undefined ? "suite allowance — override with your standard" : "stated",
    order_sf: r2(order), order_squares: r2(order / 100),
    starter_lf: r2(walls.reduce((n, w) => n + w.starter_lf, 0)),
    opening_trim_lf: r2(openings.reduce((n, o) => n + o.trim_lf, 0)),
    outside_corner_lf: r2(inp.outside_corner_lf ?? 0),
    inside_corner_lf: r2(inp.inside_corner_lf ?? 0),
    ...(idle.length ? { idle_openings: idle } : {}),
    ...(pieces !== undefined ? { pieces, piece: `${inp.exposure_in}" reveal × ${inp.piece_length_ft}' piece, waste included` } : {}),
  };
}

// ── Soffit & fascia ────────────────────────────────────────────────────────

export function soffitQuantities(inp) {
  const d = inp.overhang_in / 12;
  const rakeTrue = inp.pitch !== undefined ? inp.rake_plan_lf * slopeFactor(inp.pitch) : inp.rake_plan_lf;
  const eaveSf = inp.eave_lf * d;
  const rakeSf = inp.rake_overhang_in ? rakeTrue * (inp.rake_overhang_in / 12) : 0;
  const cornerSf = (inp.outside_corners ?? 0) * d * d;
  const soffit = eaveSf + rakeSf + cornerSf;
  const waste = inp.waste_pct ?? 10;
  let vent;
  if (inp.vent && inp.vent.attic_sf > 0 && inp.vent.ratio > 0) {
    const share = inp.vent.intake_share ?? 0.5;
    const totalIn2 = (inp.vent.attic_sf / inp.vent.ratio) * 144;
    vent = {
      attic_sf: r2(inp.vent.attic_sf), ratio: `1/${inp.vent.ratio}`, required_nfa_in2: r2(totalIn2),
      intake_share: share, intake_nfa_in2: r2(totalIn2 * share),
      ...(inp.vent.nfa_in2_per_lf && inp.vent.nfa_in2_per_lf > 0 ? { vented_soffit_lf: r2((totalIn2 * share) / inp.vent.nfa_in2_per_lf) } : {}),
    };
  }
  const notFigured = [];
  if (inp.rake_plan_lf > 0 && !inp.rake_overhang_in) notFigured.push("rake soffit (pass rake_overhang_in)");
  if (inp.rake_plan_lf > 0 && inp.pitch === undefined) notFigured.push("true rake length (pass pitch; rake fascia below is plan length)");
  return {
    overhang_in: inp.overhang_in,
    eave_soffit_sf: r2(eaveSf), rake_soffit_sf: r2(rakeSf), corner_sf: r2(cornerSf),
    soffit_sf: r2(soffit),
    waste_pct: waste,
    waste_source: inp.waste_pct === undefined ? "suite allowance — override with your standard" : "stated",
    soffit_order_sf: r2(soffit * (1 + waste / 100)),
    fascia_lf: r2(inp.eave_lf + rakeTrue),
    wall_receiver_lf: r2(inp.eave_lf + (inp.rake_overhang_in ? rakeTrue : 0)),
    ...(vent ? { vent } : {}),
    not_figured: notFigured,
  };
}

// ── Acoustical ceilings ────────────────────────────────────────────────────
//
// An exposed lay-in grid, from the module on the reflected ceiling plan. Main
// runners run at the long side of a 2 × 4 module, or at twice the side of a
// square one (4 ft for both 2 × 2 and 2 × 4; 1200 mm for 600 × 600 and
// 600 × 1200). Long cross tees span between mains at the short side; a square
// module adds a short cross tee at mid-bay between each pair of long ones. Per
// SF of ceiling, with S the main spacing and w the short side:
//   main runner LF = 1/S      long tees = 1/(S·w)      short tees = 1/(S·w)
// For 2 × 2 that is 0.25 + 0.5 + 0.25 = 1 LF of grid per SF, a line every
// 2 ft both ways. These are average-density counts: a layout with many short
// runs cut at the walls orders more mains than area / (S × piece length).

const MODULE_UNIT_FT = { "'": 1, ft: 1, feet: 1, '"': 1 / 12, "″": 1 / 12, in: 1 / 12, inch: 1 / 12, inches: 1 / 12, mm: 1 / 304.8 };
const MODULE_SIDE_FT = [0.5, 10];   // a lay-in tile side is 1 to 5 ft; outside this the text is not a ceiling module
/** A lay-in module as the plan prints it: "2x2", "2' x 4'", '24"x48"', "24in x 48in", "600x1200mm" (a unit on either side
 *  applies to both), or a bare "600x1200" with metric (mm). Sides in feet, short first. Null when it cannot be read AND for
 *  a size no lay-in tile has (a bare "24x48" is 24 ft, not 24 inches: the person says which), never a guess. */
export function parseCeilingModule(text, metric = false) {
  const m = /^\s*(\d+(?:\.\d+)?)\s*('|ft|feet|"|″|in|inch|inches|mm)?\s*[x×]\s*(\d+(?:\.\d+)?)\s*('|ft|feet|"|″|in|inch|inches|mm)?\s*$/i.exec(String(text));
  if (!m) return null;
  const u1 = (m[2] || "").toLowerCase(), u2 = (m[4] || "").toLowerCase();
  if (u1 && u2 && MODULE_UNIT_FT[u1] !== MODULE_UNIT_FT[u2]) return null;
  const unit = u1 || u2;
  const toFt = unit ? MODULE_UNIT_FT[unit] : metric ? 1 / 304.8 : 1;
  const a = Number(m[1]) * toFt, b = Number(m[3]) * toFt;
  if (![a, b].every((v) => v >= MODULE_SIDE_FT[0] && v <= MODULE_SIDE_FT[1])) return null;
  return { w_ft: Math.min(a, b), l_ft: Math.max(a, b) };
}

export function ceilingQuantities(inp) {
  const w = inp.module_w_ft, l = inp.module_l_ft;
  const square = Math.abs(l - w) <= w * 0.01;
  if (!square && Math.abs(l - 2 * w) > w * 0.01) throw new Error(`a lay-in module is square or twice as long as wide; got ${r3(w)} × ${r3(l)} ft`);
  const S = square ? 2 * w : l;                          // main runner spacing
  const area = Math.max(0, inp.area_sf);
  const tileSf = w * l;
  const tiles = ceil(area / tileSf);
  const waste = inp.waste_pct ?? 10;
  const piece = inp.main_piece_ft ?? 12;
  const mainLf = area / S;
  const notFigured = [];
  if (!inp.hanger_spacing_ft) notFigured.push("hanger wires (pass hanger_spacing_ft from the spec)");
  // counts are by average density over the area until a grid is laid out
  notFigured.push("border tiles: counted by area, but each cut border tile uses a whole tile");
  notFigured.push("perimeter hangers, and seismic splay wires and struts where the spec calls for them");
  return {
    tile_sf: r4(tileSf),
    main_spacing_ft: r4(S),
    tiles,
    waste_pct: waste,
    waste_source: inp.waste_pct === undefined ? "suite allowance — override with your standard" : "stated",
    tiles_order: ceil((area / tileSf) * (1 + waste / 100)),
    main_runner_lf: r2(mainLf),
    main_runners: ceil(mainLf / piece),
    main_piece_ft: piece,
    main_piece_source: inp.main_piece_ft === undefined ? "suite allowance — override with the product's length" : "stated",
    cross_tees_long: ceil(area / (S * w)),
    cross_tee_long_ft: r4(S),
    cross_tees_short: square ? ceil(area / (S * w)) : 0,
    cross_tee_short_ft: square ? r4(w) : 0,
    wall_angle_lf: r2(Math.max(0, inp.perimeter_lf)),
    ...(inp.hanger_spacing_ft ? { hangers: ceil(area / (S * inp.hanger_spacing_ft)), hanger_spacing_ft: inp.hanger_spacing_ft } : {}),
    not_figured: notFigured,
  };
}

// ── Glazing ────────────────────────────────────────────────────────────────

export function glazingOpening(o) {
  const b = bbox(o.ring);
  const area = ringAreaSf(o.ring);
  const rect = b.w > 0 && b.h > 0 && Math.abs(area - b.w * b.h) <= 0.02 * b.w * b.h;
  const f = o.sightline_in / 12;
  const liteW = (b.w - (o.bays + 1) * f) / o.bays;
  const liteH = (b.h - (o.rows + 1) * f) / o.rows;
  const lites = o.bays * o.rows;
  const glass = liteW > 0 && liteH > 0 ? lites * liteW * liteH : 0;
  const perim = ringPerimeter(o.ring);
  // equal-spaced mullion lines in the ring's own units — what a derive commits
  const mullions = [];
  for (let i = 1; i < o.bays; i++) { const x = b.x0 + (b.w * i) / o.bays; mullions.push([[x, b.y0], [x, b.y1]]); }
  for (let j = 1; j < o.rows; j++) { const y = b.y0 + (b.h * j) / o.rows; mullions.push([[b.x0, y], [b.x1, y]]); }
  return {
    id: o.id, width_ft: r2(b.w), height_ft: r2(b.h), rectangular: rect,
    frame_sf: r2(area), lites, lite_dlo: liteW > 0 && liteH > 0 ? `${r2(liteW * 12)}" × ${r2(liteH * 12)}"` : "sightlines exceed the opening",
    glass_sf: r2(glass),
    vertical_mullion_lf: r2((o.bays - 1) * b.h), horizontal_mullion_lf: r2((o.rows - 1) * b.w),
    perimeter_lf: r2(perim), sealant_lf: r2(perim * o.sealant_sides),
    mullions,
  };
}

// ── Electrical ─────────────────────────────────────────────────────────────

export function electricalRollup(inp) {
  const runs = inp.runs.map((r) => ({
    tag: r.tag, conduit_lf: r2(r.conduit_lf), conductors: r.conductors, sets: r.sets, slack_pct: r.slack_pct,
    wire_lf: r2(r.conduit_lf * r.conductors * r.sets * (1 + r.slack_pct / 100)),
    couplings: ceil(r.conduit_lf / inp.coupling_every_ft),
    straps: ceil(r.conduit_lf / inp.strap_every_ft),
  }));
  const devices = inp.devices.map((d) => ({ tag: d.tag, ea: d.ea, boxes: d.ea, plates: d.ea }));
  const fixtures = inp.fixtures.map((x) => ({ tag: x.tag, ea: x.ea, whip_ft: x.whip_ft, whip_lf: r2(x.ea * x.whip_ft) }));
  return {
    runs, devices, fixtures,
    totals: {
      conduit_lf: r2(runs.reduce((n, r) => n + r.conduit_lf, 0)),
      wire_lf: r2(runs.reduce((n, r) => n + r.wire_lf, 0)),
      couplings: runs.reduce((n, r) => n + r.couplings, 0),
      straps: runs.reduce((n, r) => n + r.straps, 0),
      boxes: devices.reduce((n, d) => n + d.boxes, 0),
      whip_lf: r2(fixtures.reduce((n, x) => n + x.whip_lf, 0)),
    },
  };
}

// ── Plumbing ───────────────────────────────────────────────────────────────

export function plumbingRollup(inp) {
  const notFigured = [];
  const pipes = inp.pipes.map((p) => {
    if (!p.hanger_every_ft) notFigured.push(`${p.tag}: hangers (pass hanger_every_ft from the spec)`);
    return {
      tag: p.tag, lf: r2(p.lf),
      ...(p.hanger_every_ft ? { hangers: ceil(p.lf / p.hanger_every_ft), hanger_every_ft: p.hanger_every_ft } : {}),
      ...(p.fittings_per_100_lf ? { fittings_allowance: ceil((p.lf * p.fittings_per_100_lf) / 100), fittings_per_100_lf: p.fittings_per_100_lf } : {}),
      ...(p.insulate ? { insulation_lf: r2(p.lf) } : {}),
    };
  });
  // Plan count when the plans tag the mark; the schedule QTY when they never do.
  // A difference is the estimator's to settle, never averaged away.
  const fixtures = inp.fixtures.map((x) => {
    const q = x.schedule_qty;
    const status = q === undefined ? "no_schedule_qty" : x.counted === q ? "match" : x.counted === 0 ? "not_tagged" : "mismatch";
    const carried = status === "not_tagged" ? (q) : x.counted;
    return { tag: x.tag, counted: x.counted, ...(q !== undefined ? { schedule_qty: q } : {}), status, carried };
  });
  return {
    pipes, fixtures,
    needs_you: fixtures.filter((x) => x.status === "mismatch" || x.status === "not_tagged")
      .map((x) => x.status === "mismatch"
        ? tx("{{tag}}: plans count {{counted}}, schedule QTY {{schedule_qty}} — carried the plan count; confirm", { tag: x.tag, counted: x.counted, schedule_qty: x.schedule_qty })
        : tx("{{tag}}: schedule QTY {{schedule_qty}} but no tags counted on the plans — carried the schedule QTY; confirm", { tag: x.tag, schedule_qty: x.schedule_qty })),
    totals: {
      pipe_lf: r2(pipes.reduce((n, p) => n + p.lf, 0)),
      hangers: pipes.reduce((n, p) => n + ((p).hangers ?? 0), 0),
      fixtures: fixtures.reduce((n, x) => n + x.carried, 0),
    },
    not_figured: notFigured,
  };
}
