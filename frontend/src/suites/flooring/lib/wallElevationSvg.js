// The DEVELOPED ELEVATION of one wall, as an SVG string — the same drawing in the canvas's
// Wall elevations panel, on the printable installer sheet, and in the MCP tool's reply.
// Pure (strings only, no DOM), so a node script can print it and a test can read it.
//
// What it draws, in the wall's own frame (u along the wall, v up from the floor, feet):
//   * each FACE as a panel, tinted by its condition, with its tag and tiled SF;
//   * FOLDS at the joints — "IN" / "OUT" corners, "?" when the side is not known;
//   * OPENINGS (door / window / opening), NICHES (frame + the return depth), BENCHES;
//   * the MEMBRANE (hatched) and the KERDI-BAND lines of lib/membranes.js's rule;
//   * every trim EDGE in its profile's colour, with the LF; sealant lines thin grey;
//   * dimensions: each face's width, the heights, each opening;
//   * a CURB as its own developed strip (inside face | top | outside face) under the wall;
//   * the LAID TILE (opts.tiles — lib/tile/tileJob.js regions on this wall): every piece as
//     installed, joints as the gaps, cut pieces and fold-corner pieces tinted, CUT to the faces —
//     each band's own rectangle minus its openings and niche mouths (lib/pieceClip.js, the cut the
//     3D view makes), so a herringbone / diagonal piece ends at the band's edge instead of hanging
//     past it into the band above or below. Pieces are drawn as their cut outlines (paths), not as
//     rotated rectangles behind an SVG clip-path: the geometry is the drawing, in any renderer.
import { dimLabel } from "../../../lib/units.js";
import { EDGE_KINDS, familyLabel } from "./wallProfiles.js";
import { surroundDecor, belowFt } from "./surroundElevation.js";
import { piecePolygon, clipRegion, clipPiece } from "../../../lib/pieceClip.js";

export const PROFILE_COLORS = {
  JOLLY: "#c2410c", RONDEC: "#7c3aed", QUADEC: "#0e7490", SCHIENE: "#4d7c0f", FINEC: "#be185d",
  DECO: "#9d174d", DESIGNLINE: "#9d174d", BULLNOSE: "#a16207", "DILEX-EHK": "#1d4ed8", "DILEX-AHK": "#1d4ed8",
  "DILEX-HKW": "#1d4ed8", "DILEX-HKU": "#1d4ed8", "DILEX-EKE": "#1d4ed8", DILEX: "#1d4ed8",
};
const FACE_FROM = { floor: "the floor on the sheet", turns: "the run's turn", surround: "the surround (tiled inside its U)" };
const esc = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const n1 = (v) => (Math.round(v * 10) / 10).toLocaleString("en-US");
const f2 = (v) => (Math.round(v * 100) / 100).toFixed(2);
const PIECE_FILL = { corner: "#f0a35e", cut: "#f5d48a" };
const pieceFill = (cls) => PIECE_FILL[cls] || "#eef1f5";

// A band's faces as clip regions, in the wall's u (after `uOf`, which mirrors a member traced the
// other way round) and v up from the band's own bottom: each face's rectangle minus its openings
// and niche mouths — the same surface scene3dWalls cuts the 3D pieces to.
export function bandClipRegions(wall, uOf = (u) => u) {
  const span = (a, b) => [Math.min(uOf(a), uOf(b)), Math.max(uOf(a), uOf(b))];
  return (wall.faces || []).filter((f) => f.h > 0 && f.u1 > f.u0).map((f) => {
    const [a, b] = span(f.u0, f.u1);
    const holes = [
      ...(f.openings || []).filter((o) => o.head > o.sill && o.u1 > o.u0).map((o) => [...span(o.u0, o.u1), o.sill, o.head]),
      ...(f.niches || []).filter((n) => n.w > 0 && n.h > 0).map((n) => [...span(n.u0, n.u1 ?? n.u0 + n.w), n.sill || 0, (n.sill || 0) + n.h]),
    ].map(([u0, u1, v0, v1]) => [[u0, v0], [u1, v0], [u1, v1], [u0, v1]]);
    return clipRegion([[a, 0], [b, 0], [b, f.h], [a, f.h]], holes);
  }).filter(Boolean);
}

// One laid strip's pieces, cut to `regions`, as SVG paths: ONE element per laid piece (its parts on
// every face it reaches, holes even-odd), so a piece across a fold still counts once. X / Yv map
// (u, band v) feet to px. Returns [elements, pieces drawn].
function cutPiecesSvg(tiles, regions, uOf, X, Yv) {
  const out = [];
  let drawn = 0;
  for (const t of tiles) {
    for (const p of t.pieces || []) {
      const poly = piecePolygon({ ...p, cx: (t.U0 || 0) + Number(p.cx) });
      if (!poly || !poly.every(([u, v]) => Number.isFinite(u) && Number.isFinite(v))) continue;
      const mapped = poly.map(([u, v]) => [uOf(u), v]);
      const rings = [];
      for (const rg of regions) for (const part of clipPiece(mapped, rg)) rings.push(part.poly, ...(part.holes || []));
      if (!rings.length) continue;
      const d = rings.map((r) => `M${r.map(([u, v]) => `${f2(X(u))} ${f2(Yv(v))}`).join("L")}Z`).join("");
      out.push(`<path d="${d}" fill="${pieceFill(p.cls)}" fill-rule="evenodd" stroke="#6b7480" stroke-width=".5" stroke-linejoin="round" data-piece="${esc(p.cls)}"/>`);
      drawn++;
    }
  }
  return [out, drawn];
}

/**
 * wall: one entry of buildWallModel().walls.
 * opts: { maxWidthPx=900, pxPerFt, condColor(condId), tagOf(condId), title, showBand=true, showDims=true,
 *         tiles: [{ U0, pieces:[{cx,cy,w,h,rot,cls}] }] — the tile job's field strips on this wall }
 */
export function wallElevationSvg(wall, opts = {}) {
  // a WALL STACK (lib/wallModel.js, 2026-09-28): the other bands on this wall line are drawn with it,
  // each at its own AFF, so the elevation reads floor → top like the ID elevation it came from.
  // opts.stackWalls = every member wall (this one included); without them a band draws alone.
  const members = wall.stack && Array.isArray(opts.stackWalls) ? opts.stackWalls.filter((m) => m && wall.stack.walls.includes(m.id)) : [];
  const stacked = members.length > 1;
  const off = stacked ? wall.baseAff || 0 : 0;
  const Hmax = stacked ? Math.max(1, wall.stack.topFt) : Math.max(1, wall.heightFt);
  const L = Math.max(1, wall.lengthFt);
  const curbs = (wall.curbs || []).filter((c) => c.sf);
  const s = opts.pxPerFt || Math.max(8, Math.min(48, ((opts.maxWidthPx || 900) - 120) / L));
  // a surround (lib/surround.js) draws its fixture and the floor under the band, its AFF datums
  // at the left and a plan key top-right (lib/surroundElevation.js) — the frame makes room
  const below = stacked ? 0 : belowFt(wall), deco = !stacked && (!!wall.surround || below > 0);
  const ML = deco ? 150 : 84, MR = deco ? 136 : 76, MT = deco ? 84 : 70, B0 = below * s + (deco ? 8 : 0);
  const curbH = curbs.length ? curbs.reduce((m, c) => m + (2 * c.heightFt + c.depthFt) * s + 34, 0) : 0;
  const W = ML + L * s + MR, H = MT + Hmax * s + 58 + curbH + 34 + B0;
  const X = (u) => ML + u * s, Y = (v) => MT + (Hmax - v - off) * s;
  const YB = MT + Hmax * s;   // the bottom of the drawing (the floor, or the band's datum when it draws alone)
  const condColor = opts.condColor || (() => "#8a8f98");
  const tagOf = opts.tagOf || ((id) => id);
  const out = [];
  out.push(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${f2(W)} ${f2(H)}" width="${f2(W)}" height="${f2(H)}" font-family="ui-monospace, SFMono-Regular, Menlo, monospace" font-size="11" data-wall="${esc(wall.id)}">`);
  out.push(`<defs><pattern id="mem-${esc(wall.index)}" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="8" stroke="#2563eb" stroke-opacity=".28" stroke-width="2"/></pattern></defs>`);
  out.push(`<rect x="0" y="0" width="${f2(W)}" height="${f2(H)}" fill="#fafbfb"/>`);
  if (deco) out.push(surroundDecor(wall, { X, Y, s, L, ML, MT, Hmax, W, H }));
  const title = opts.title || `${wall.name || ""} ${wall.label ? `— ${wall.label}` : ""}`.trim();
  out.push(`<text x="${ML}" y="18" font-size="13" font-weight="700" fill="#1b2a41">${esc(title)}</text>`);
  out.push(`<text x="${ML}" y="34" fill="#555">${esc(`${n1(L)} LF unwrapped · ${wall.closed ? "closed room" : "open run"} · ${wall.faces.length} face${wall.faces.length === 1 ? "" : "s"} · corners by ${FACE_FROM[String(wall.faceFrom).split(",")[0]] || "— (side unknown)"}${String(wall.faceFrom).includes("flipped") ? " (flipped)" : ""}${wall.gap ? ` · door gap ${dimLabel(wall.gap.widthFt)}` : ""}`)}</text>`);
  // the stack's OTHER bands (their faces, finish, AFF and laid tile), under this band's own drawing
  if (stacked) {
    const a0 = wall.faces[0]?.a;
    for (const m of members) {
      if (m.id === wall.id) continue;
      // a member traced the other way round runs u from the other end of the line
      const flip = a0 && m.faces[0]?.a && Math.hypot(m.faces[0].a.x - a0.x, m.faces[0].a.y - a0.y) > 0.3;
      const U = (u) => (flip ? L - u : u);
      const mb = m.baseAff || 0, Ym = (v) => MT + (Hmax - v - mb) * s;
      for (const f of m.faces) {
        const u0 = Math.min(U(f.u0), U(f.u1)), u1 = Math.max(U(f.u0), U(f.u1));
        out.push(`<rect x="${f2(X(u0))}" y="${f2(Ym(f.h))}" width="${f2((u1 - u0) * s)}" height="${f2(f.h * s)}" fill="${esc(condColor(f.run.condId))}" fill-opacity=".16" stroke="#4b5563" stroke-width=".8" data-stack-band="${esc(m.id)}"/>`);
      }
      // its laid tile, cut to ITS band (a herringbone plank at 45° ends at the band joint, it does
      // not hang into this band or the one above) — the member's own rotation, mirrored with u
      const mt = (opts.stackTiles?.[m.id] || []).filter((x) => x && Array.isArray(x.pieces) && x.part === "field");
      if (mt.length) {
        const [els, drawn] = cutPiecesSvg(mt, bandClipRegions(m, U), U, X, Ym);
        out.push(`<g data-stack-tiles="${esc(m.id)}" data-tiles="${drawn}">`, ...els, `</g>`);
      }
      for (const e of m.edges) if (e.kind === "band_joint" || e.kind === "top_exposed" || e.kind === "bottom_exposed") {
        const trim = EDGE_KINDS[e.kind]?.trim && e.profile && e.profile !== "SEALANT";
        out.push(`<line x1="${f2(X(U(e.u0)))}" y1="${f2(Ym(e.v0))}" x2="${f2(X(U(e.u1)))}" y2="${f2(Ym(e.v1))}" stroke="${trim ? PROFILE_COLORS[e.profile] || "#c2410c" : "#1b2a41"}" stroke-width="${trim ? 4 : 1.4}" data-edge="${esc(e.kind)}"/>`);
      }
      const t0 = tagOf(m.faces[0]?.run.condId);
      out.push(`<text x="${f2(X(L) + 6)}" y="${f2(Ym(m.faces[0]?.h / 2 || 0) + 4)}" fill="#374151" font-size="10">${esc(`${m.name} ${t0}`)}</text>`);
    }
    // this band, outlined — it is the one the panel edits
    const bh = Math.max(...wall.faces.map((f) => f.h));
    out.push(`<rect x="${f2(X(0) - 2)}" y="${f2(Y(bh) - 2)}" width="${f2(L * s + 4)}" height="${f2(bh * s + 4)}" fill="none" stroke="#2563eb" stroke-width="1.6" stroke-dasharray="6 3" data-stack-current="1"/>`);
    // AFF at every band boundary, the floor included
    const levels = [...new Set([0, ...wall.stack.bands.flatMap((b) => [b.fromFt, b.toFt])].map((v) => Math.round(v * 100) / 100))].sort((a, b) => a - b);
    for (const v of levels) {
      const y = MT + (Hmax - v) * s;
      out.push(`<path d="M${f2(ML - 20)} ${f2(y)}H${f2(ML - 2)}" stroke="#374151" stroke-width=".8"/><text x="${f2(ML - 24)}" y="${f2(y + 4)}" text-anchor="end" fill="#111827" font-size="10" data-aff="${v}">${esc(v ? `${dimLabel(v)} AFF` : "floor")}</text>`);
    }
  }
  // faces
  for (const f of wall.faces) {
    const x = X(f.u0), y = Y(f.h), w = f.len * s, h = f.h * s;
    out.push(`<rect x="${f2(x)}" y="${f2(y)}" width="${f2(w)}" height="${f2(h)}" fill="${esc(condColor(f.run.condId))}" fill-opacity=".16" stroke="#4b5563" stroke-width=".8"/>`);
    if (f.membrane?.length) out.push(`<rect x="${f2(x)}" y="${f2(y)}" width="${f2(w)}" height="${f2(h)}" fill="url(#mem-${esc(wall.index)})" data-membrane="1"/>`);
  }
  // the laid tile (field strips of this wall), clipped to its faces: full pieces light, cut pieces
  // amber, pieces cut at a fold (a corner) orange — the joint is the face tint showing between
  const tiles = (opts.tiles || []).filter((t) => t && Array.isArray(t.pieces));
  if (tiles.length) {
    const [els, drawn] = cutPiecesSvg(tiles, bandClipRegions(wall), (u) => u, X, Y);
    out.push(`<g data-tiles="${drawn}">`, ...els, `</g>`);
  }
  // openings / niches / benches
  for (const f of wall.faces) {
    for (const o of f.openings || []) {
      const x = X(o.u0), y = Y(o.head), w = (o.u1 - o.u0) * s, h = (o.head - o.sill) * s;
      out.push(`<rect x="${f2(x)}" y="${f2(y)}" width="${f2(w)}" height="${f2(h)}" fill="#fff" stroke="#6b7280" stroke-width="1" ${o.inferred ? 'stroke-dasharray="4 3"' : ""} data-opening="${esc(o.kind)}"/>`);
      if (o.kind === "window") out.push(`<path d="M${f2(x)} ${f2(y)}L${f2(x + w)} ${f2(y + h)}M${f2(x + w)} ${f2(y)}L${f2(x)} ${f2(y + h)}" stroke="#9ca3af" stroke-width=".7"/>`);
      else if (o.kind === "door") out.push(`<path d="M${f2(x)} ${f2(y + h)}A${f2(w)} ${f2(w)} 0 0 1 ${f2(x + w)} ${f2(y + h - Math.min(w, h))}" fill="none" stroke="#9ca3af" stroke-width=".7"/>`);
      out.push(`<text x="${f2(x + w / 2)}" y="${f2(y + h / 2)}" text-anchor="middle" fill="#374151">${esc(o.kind.toUpperCase())}</text>`);
      out.push(`<text x="${f2(x + w / 2)}" y="${f2(y + h / 2 + 12)}" text-anchor="middle" fill="#6b7280" font-size="10">${esc(`${dimLabel(o.u1 - o.u0)} × ${dimLabel(o.head - o.sill)}`)}</text>`);
      if (o.inferred) out.push(`<text x="${f2(x + w / 2)}" y="${f2(y + h / 2 + 24)}" text-anchor="middle" fill="#9a5b00" font-size="9">inferred</text>`);
    }
    for (const nc of f.niches || []) {
      if (!(nc.w > 0 && nc.h > 0)) continue;
      const x = X(nc.u0), y = Y(nc.sill + nc.h), w = nc.w * s, h = nc.h * s, d = Math.min(w, h) * 0.18;
      out.push(`<rect x="${f2(x)}" y="${f2(y)}" width="${f2(w)}" height="${f2(h)}" fill="#f3f4f6" stroke="#6b7280" data-niche="1"/>`);
      out.push(`<rect x="${f2(x + d)}" y="${f2(y + d)}" width="${f2(w - 2 * d)}" height="${f2(h - 2 * d)}" fill="none" stroke="#9ca3af" stroke-dasharray="2 2"/>`);
      out.push(`<text x="${f2(x + w / 2)}" y="${f2(y + h + 12)}" text-anchor="middle" fill="#374151" font-size="9.5">${esc(`NICHE ${dimLabel(nc.w)}×${dimLabel(nc.h)}×${dimLabel(nc.d || 0)}`)}</text>`);
    }
    for (const b of f.benches || []) {
      if (!(b.w > 0)) continue;
      const x = X(b.u0), y = Y(b.h), w = b.w * s, h = b.h * s;
      out.push(`<rect x="${f2(x)}" y="${f2(y)}" width="${f2(w)}" height="${f2(h)}" fill="${esc(condColor(f.run.condId))}" fill-opacity=".38" stroke="#374151" data-bench="1"/>`);
      out.push(`<text x="${f2(x + w / 2)}" y="${f2(y + h / 2 + 4)}" text-anchor="middle" fill="#111827" font-size="10">${esc(`BENCH ${dimLabel(b.w)}×${dimLabel(b.d)}×${dimLabel(b.h)}`)}</text>`);
    }
  }
  // folds
  const foldTopV = stacked ? Math.max(...wall.faces.map((f) => f.h)) : Hmax;
  for (const j of wall.joints) {
    const x = X(j.u);
    const lab = j.kind === "inside" ? "IN" : j.kind === "outside" ? "OUT" : j.kind === "unknown" ? "?" : "";
    out.push(`<line x1="${f2(x)}" y1="${f2(Y(foldTopV) - 6)}" x2="${f2(x)}" y2="${f2(Y(0))}" stroke="#1b2a41" stroke-width=".6" stroke-dasharray="${j.kind === "flat" ? "1 3" : "5 3"}"/>`);
    if (lab) out.push(`<text x="${f2(x)}" y="${f2(Y(foldTopV) - 9)}" text-anchor="middle" font-weight="700" fill="${j.kind === "unknown" ? "#b03a26" : "#1b2a41"}">${lab}</text>`);
  }
  // band (under the edges)
  if (opts.showBand !== false) for (const e of wall.band || []) out.push(`<line x1="${f2(X(e.u0))}" y1="${f2(Y(e.v0))}" x2="${f2(X(e.u1))}" y2="${f2(Y(e.v1))}" stroke="#2563eb" stroke-opacity=".45" stroke-width="7" data-band="${esc(e.bandKind)}"/>`);
  // edges
  for (const e of wall.edges) {
    if (e.drawn === false || e.kind === "niche_inside") continue;
    const trim = EDGE_KINDS[e.kind]?.trim && e.profile && e.profile !== "SEALANT";
    const color = trim ? PROFILE_COLORS[e.profile] || "#c2410c" : e.kind === "unknown_corner" ? "#b03a26" : "#6b7280";
    const width = trim ? 4 : 1.2;
    const dash = e.kind === "opening_frame" ? 'stroke-dasharray="3 2"' : e.carried ? 'stroke-dasharray="9 3"' : "";
    out.push(`<line x1="${f2(X(e.u0))}" y1="${f2(Y(e.v0))}" x2="${f2(X(e.u1))}" y2="${f2(Y(e.v1))}" stroke="${color}" stroke-width="${width}" stroke-linecap="butt" ${dash} data-edge="${esc(e.kind)}" data-profile="${esc(e.profile || "")}"><title>${esc(`${EDGE_KINDS[e.kind]?.label || e.kind} · ${f2(e.lengthFt)} LF${e.profile ? ` · ${familyLabel(e.profile)}${e.carried ? " (carried — decision open)" : ""}` : ""}`)}</title></line>`);
    if (trim) {
      const mx = (X(e.u0) + X(e.u1)) / 2, my = (Y(e.v0) + Y(e.v1)) / 2, vert = Math.abs(e.u1 - e.u0) < 1e-6;
      // a vertical edge at the wall's START labels outside it (left), so it never sits on the face's tag
      const lead = vert && e.u0 < 0.01;
      out.push(`<text x="${f2(vert ? (lead ? mx - 5 : mx + 5) : mx)}" y="${f2(vert ? my : my - 5)}" ${vert ? (lead ? 'text-anchor="end"' : "") : 'text-anchor="middle"'} font-size="9.5" fill="${color}" font-weight="700">${esc(`${n1(e.lengthFt)}'`)}</text>`);
    }
  }
  // labels + dims per face
  for (const f of wall.faces) {
    const cx = X((f.u0 + f.u1) / 2), cy = Y(f.h / 2);
    const tag = tagOf(f.run.condId);
    const mid = (f.u0 + f.u1) / 2, covers = (a, b, lo, hi) => a <= mid && b >= mid && lo <= f.h / 2 + 1 && hi >= f.h / 2 - 1;
    const busy = (f.openings || []).some((o) => covers(o.u0, o.u1, o.sill, o.head))
      || (f.niches || []).some((x) => covers(x.u0, x.u1, (x.sill || 0) - 0.5, (x.sill || 0) + (x.h || 0)));
    const ty = busy ? Y(f.h) + 14 : cy - 4;
    if (f.len * s > 34) {
      const fit = Math.max(3, Math.floor((f.len * s - 6) / 6.8));
      const shown = tag.length > fit ? `${tag.slice(0, fit - 1)}…` : tag;
      out.push(`<text x="${f2(cx)}" y="${f2(ty)}" text-anchor="middle" font-weight="700" fill="#111827"><title>${esc(tag)}</title>${esc(shown)}</text>`);
      out.push(`<text x="${f2(cx)}" y="${f2(ty + 12)}" text-anchor="middle" fill="#374151">${esc(`${n1(f.tiledSf)} SF${f.copies > 1 ? ` ×${f.copies}` : ""}`)}</text>`);
    }
    if (opts.showDims !== false) {
      const y = YB + B0 + 16;
      out.push(`<path d="M${f2(X(f.u0))} ${f2(y - 5)}V${f2(y + 3)}M${f2(X(f.u1))} ${f2(y - 5)}V${f2(y + 3)}M${f2(X(f.u0))} ${f2(y)}H${f2(X(f.u1))}" stroke="#374151" stroke-width=".7" fill="none"/>`);
      if (f.len * s > 26) out.push(`<text x="${f2(cx)}" y="${f2(y + 12)}" text-anchor="middle" fill="#111827">${esc(dimLabel(f.len))}</text>`);
      if (f.len * s > 150) out.push(`<text x="${f2(cx)}" y="${f2(y + 24)}" text-anchor="middle" fill="#6b7280" font-size="9.5">${esc(`F${f.index + 1}${f.header ? " · header" : ""} · top ${f.top === "ceiling" ? "ceiling" : f.topFrom === "unknown" ? "exposed?" : "exposed"}`)}</text>`);
      else if (f.len * s > 20) out.push(`<text x="${f2(cx)}" y="${f2(y + 24)}" text-anchor="middle" fill="#6b7280" font-size="9.5">F${f.index + 1}</text>`);
    }
  }
  // heights (left, and any face that differs)
  const hs = stacked ? [] : [...new Set(wall.faces.map((f) => Math.round(f.h * 100) / 100))];
  for (const h of hs) {
    const x = ML - 14;
    out.push(`<path d="M${x - 4} ${f2(Y(0))}H${x + 4}M${x - 4} ${f2(Y(h))}H${x + 4}M${x} ${f2(Y(0))}V${f2(Y(h))}" stroke="#374151" stroke-width=".7"/>`);
    out.push(`<text x="${x - 4}" y="${f2(Y(h / 2))}" text-anchor="end" fill="#111827" transform="rotate(-90 ${x - 4} ${f2(Y(h / 2))})">${esc(dimLabel(h))}</text>`);
  }
  // ends
  if (!wall.closed && wall.ends) {
    const lab = (k) => (k === "jamb" ? "jamb" : k === "butt" ? "butts wall" : "exposed end");
    out.push(`<text x="${f2(X(0) - 3)}" y="${f2(YB + B0 + 40)}" text-anchor="end" fill="#6b7280" font-size="9.5">${esc(lab(wall.ends.start))}</text>`);
    out.push(`<text x="${f2(X(L) + 3)}" y="${f2(YB + B0 + 40)}" fill="#6b7280" font-size="9.5">${esc(lab(wall.ends.end))}</text>`);
  }
  // curbs: developed inside | top | outside
  let cy0 = YB + B0 + 58;
  for (const c of curbs) {
    const cl = c.lengthFt * s;
    out.push(`<text x="${ML}" y="${f2(cy0 - 4)}" fill="#1b2a41" font-weight="700">${esc(`CURB ${dimLabel(c.lengthFt)} × ${dimLabel(c.heightFt)} h × ${dimLabel(c.depthFt)} d — ${n1(c.sf)} SF`)}</text>`);
    const parts = [["inside", c.heightFt], ["top", c.depthFt], ["outside", c.heightFt]];
    let y = cy0;
    for (const [nm, hh] of parts) {
      out.push(`<rect x="${ML}" y="${f2(y)}" width="${f2(cl)}" height="${f2(hh * s)}" fill="${esc(condColor(c.condId))}" fill-opacity=".2" stroke="#4b5563" stroke-width=".7"/>`);
      out.push(`<text x="${f2(ML + cl + 4)}" y="${f2(y + (hh * s) / 2 + 4)}" fill="#6b7280" font-size="9.5">${nm}</text>`);
      y += hh * s;
    }
    const ce = wall.edges.find((e) => e.curb === c.id);
    const col = ce?.profile && ce.profile !== "SEALANT" ? PROFILE_COLORS[ce.profile] || "#c2410c" : "#6b7280";
    for (const yy of [cy0 + c.heightFt * s, cy0 + (c.heightFt + c.depthFt) * s]) out.push(`<line x1="${ML}" y1="${f2(yy)}" x2="${f2(ML + cl)}" y2="${f2(yy)}" stroke="${col}" stroke-width="4" data-edge="curb_edge"/>`);
    cy0 += (2 * c.heightFt + c.depthFt) * s + 34;
  }
  // legend: LF per profile on this wall
  const byFam = new Map();
  for (const e of wall.edges) if (EDGE_KINDS[e.kind]?.trim && e.profile && e.profile !== "SEALANT") {
    const f = wall.faces.find((x) => x.id === e.face);
    byFam.set(e.profile, (byFam.get(e.profile) || 0) + e.lengthFt * (f ? f.copies : 1));
  }
  let lx = ML;
  const ly = H - 12;
  for (const [fam, lf] of byFam) {
    const txt = `${familyLabel(fam)} ${n1(lf)} LF`;
    out.push(`<line x1="${lx}" y1="${ly - 4}" x2="${lx + 18}" y2="${ly - 4}" stroke="${PROFILE_COLORS[fam] || "#c2410c"}" stroke-width="4"/>`);
    out.push(`<text x="${lx + 22}" y="${ly}" fill="#111827">${esc(txt)}</text>`);
    lx += 30 + txt.length * 6.6;
  }
  if (wall.bandLf > 0) {
    out.push(`<line x1="${lx}" y1="${ly - 4}" x2="${lx + 18}" y2="${ly - 4}" stroke="#2563eb" stroke-opacity=".45" stroke-width="7"/>`);
    out.push(`<text x="${lx + 22}" y="${ly}" fill="#111827">${esc(`seam band ${n1(wall.bandLf)} LF`)}</text>`);
  }
  out.push(`</svg>`);
  return out.join("");
}

// A printable installer sheet: one page per wall (developed elevation + its numbers), then the
// job's profile table. Plain HTML + print CSS — the browser's Save as PDF makes the PDF.
export function wallElevationSheetHtml(model, opts = {}) {
  const { project = "", date = new Date().toISOString().slice(0, 10), condColor, tagOf, tilesByWall = {} } = opts;
  const pages = model.walls.map((w) => {
    const tl = tilesByWall[w.id] || [];
    const stackWalls = w.stack ? model.walls.filter((m) => w.stack.walls.includes(m.id)) : null;
    const svg = wallElevationSvg(w, { maxWidthPx: 980, condColor, tagOf, tiles: tl.filter((t) => t.part === "field"), stackWalls, stackTiles: tilesByWall });
    const trows = tl.map((t) => `<tr><td>${esc(t.part === "field" ? "field" : t.part)}</td><td>${esc(tagOf ? tagOf(t.condId) : t.condId)}</td><td>${dimLabel(t.L)}</td><td>${dimLabel(t.H)}</td><td>${t.counts.full}</td><td>${t.counts.cut}</td><td>${t.counts.corner}</td><td><b>${t.whole ?? t.counts.safe}</b></td><td>${t.copies}</td></tr>`).join("");
    const rows = w.faces.map((f) => `<tr><td>F${f.index + 1}${f.header ? " (header)" : ""}</td><td>${esc(tagOf ? tagOf(f.run.condId) : f.run.condId)}</td><td>${dimLabel(f.len)}</td><td>${dimLabel(f.h)}</td><td>${f.top}${f.topFrom === "unknown" ? " (assumed)" : ""}</td><td>${n1(f.grossSf)}</td><td>${n1(f.openingsSf)}</td><td>${n1(f.nicheReturnSf + f.benchSf)}</td><td><b>${n1(f.tiledSf)}</b></td><td>${f.copies}</td></tr>`).join("");
    const warn = (w.warnings || []).map((x) => `<li>${esc(x.message)}</li>`).join("");
    return `<section class="pg"><header><b>${esc(project)}</b> — wall elevations · ${esc(w.name)} · ${esc(w.sheet_id)}<span>${esc(date)}</span></header>${svg}
<table><thead><tr><th>face</th><th>finish</th><th>width</th><th>height</th><th>top</th><th>gross SF</th><th>openings</th><th>+ returns/bench</th><th>tiled SF</th><th>×</th></tr></thead><tbody>${rows}</tbody></table>
${trows ? `<table><thead><tr><th>tile layout</th><th>finish</th><th>length</th><th>height</th><th>full</th><th>cut</th><th>corner</th><th>tiles bought</th><th>×</th></tr></thead><tbody>${trows}</tbody></table>` : ""}
${warn ? `<ul class="warn">${warn}</ul>` : ""}</section>`;
  }).join("");
  const prow = model.profiles.map((p) => `<tr><td><span class="sw" style="background:${PROFILE_COLORS[p.family] || "#c2410c"}"></span>${esc(p.label)}${p.carried ? " <i>(carried — decision open)</i>" : ""}</td><td>${n1(p.lf)}</td><td>${p.pieces}</td><td>${p.sticks ?? "—"}</td><td>${p.naiveSticks ?? "—"}</td><td>${p.dropLf ?? "—"}</td><td>${esc(Object.entries(p.pieceCounts).map(([k, v]) => `${v} × ${k}`).join("; ") || "—")}${p.fieldJoints ? ` · ${p.fieldJoints} field-mitred` : ""}</td><td>${esc(p.conditions.join(", "))}</td></tr>`).join("");
  return `<!doctype html><html><head><meta charset="utf-8"><title>${esc(project)} — wall elevations</title><style>
body{font:12px ui-monospace,Menlo,monospace;color:#111827;margin:0;background:#fff}
.pg{page-break-after:always;padding:18px 22px}
header{display:flex;justify-content:space-between;border-bottom:2px solid #1b2a41;padding-bottom:6px;margin-bottom:8px;font-size:13px}
table{border-collapse:collapse;margin-top:8px;width:100%}td,th{border:1px solid #d1d5db;padding:3px 6px;text-align:right}td:first-child,th:first-child,td:nth-child(2),th:nth-child(2){text-align:left}
th{background:#f3f4f6}.warn{color:#9a5b00;margin:6px 0 0 16px}.sw{display:inline-block;width:14px;height:4px;margin-right:6px;vertical-align:middle}
svg{max-width:100%;height:auto}@page{size:17in 11in;margin:.4in}
</style></head><body>${pages}<section class="pg"><header><b>${esc(project)}</b> — trim profiles (sticks of ${STICK_TXT})<span>${esc(date)}</span></header>
<table><thead><tr><th>profile</th><th>net LF</th><th>pieces</th><th>sticks (cut plan)</th><th>ceil(LF ÷ stick)</th><th>drop LF</th><th>corner / end pieces</th><th>finishes</th></tr></thead><tbody>${prow || `<tr><td colspan="8">no trim edges</td></tr>`}</tbody></table>
<p>Tiled SF = face area − openings + niche returns + bench faces (+ curbs). Tile pieces and tile waste come from the tile layout engine when the finish opts in: a whole tile for every full piece and every cut. Sticks are a cut plan: a piece is cut from one stick unless it is longer than a stick; the drop is the waste.</p></section></body></html>`;
}
const STICK_TXT = `8'2½" (2.5 m)`;
