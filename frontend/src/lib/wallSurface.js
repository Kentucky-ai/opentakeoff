// Shared developed wall rectangles in feet. No tile, board or framing rules.
import { runSegments } from "./wallGeometry.js";

const positive = (value, name, zero = false) => {
  if (typeof value !== "number" || !Number.isFinite(value) || (zero ? value < 0 : value <= 0)) throw Error(`${name} needs an explicit finite value in feet.`);
  return value;
};

export function unionRectangleArea(rectangles) {
  const xs = [...new Set(rectangles.flatMap(r => [r[0], r[2]]))].sort((a, b) => a - b);
  let area = 0;
  for (let i = 1; i < xs.length; i++) {
    const intervals = rectangles.filter(r => r[0] < xs[i] && r[2] > xs[i - 1]).map(r => [r[1], r[3]]).sort((a, b) => a[0] - b[0]);
    let bottom = null, top = null, height = 0;
    for (const [lo, hi] of intervals) {
      if (bottom === null) { bottom = lo; top = hi; }
      else if (lo <= top) top = Math.max(top, hi);
      else { height += top - bottom; bottom = lo; top = hi; }
    }
    if (bottom !== null) height += top - bottom;
    area += (xs[i] - xs[i - 1]) * height;
  }
  return area;
}

export function wallSurface(shape, dims, upp, heightFt, openings = [], minimumOpeningSf = 0) {
  positive(heightFt, "Wall height"); positive(upp, "Scale");
  positive(dims?.w, "Sheet width"); positive(dims?.h, "Sheet height");
  positive(minimumOpeningSf, "Opening threshold", true);
  if (shape.curved || shape.verts_norm_holes?.length || shape.wall?.surround) throw Error("This wall method supports straight runs without surround or cutout topology.");
  if (!Array.isArray(openings) || openings.length > 100) throw Error("Use at most 100 explicit openings per wall run.");
  const verts = shape.verts_norm;
  if (!Array.isArray(verts) || verts.length < 2 || verts.length > 101 || verts.some(p => !Array.isArray(p) || p.length !== 2 || p.some(v => typeof v !== "number" || !Number.isFinite(v) || v < 0 || v > 1))) throw Error("Use a supported wall run within the sheet.");
  const pts = verts.map(([x, y]) => ({ x: x * dims.w * upp, y: y * dims.h * upp }));
  const segments = runSegments({ pts, heightFt, wall: shape.wall || {} });
  if (segments.length !== verts.length - 1) throw Error("Wall runs cannot contain zero-length segments.");
  const length = segments.at(-1).runU1;
  const ids = new Set();
  const rectangles = openings.map(o => {
    if (!o || typeof o.id !== "string" || !o.id || ids.has(o.id)) throw Error("Each opening needs a unique ID.");
    ids.add(o.id);
    const start = positive(o.start_ft, "Opening start", true), width = positive(o.width_ft, "Opening width");
    const sill = positive(o.sill_ft, "Opening sill", true), head = positive(o.head_ft, "Opening head");
    if (head <= sill || start + width > length + 1e-7 || segments.some(s => s.runU0 < start + width && s.runU1 > start && head > s.h + 1e-7)) throw Error("An opening must fit its developed wall face; split or review unsupported geometry.");
    return [start, sill, start + width, head];
  }).filter(r => (r[2] - r[0]) * (r[3] - r[1]) >= minimumOpeningSf);
  const gross = segments.reduce((n, s) => n + s.len * s.h, 0);
  const deduction = unionRectangleArea(rectangles);
  return { length_ft: length, gross_sf: gross, deduction_sf: deduction, net_sf: Math.max(0, gross - deduction) };
}
