// Small plotted devices can have hundreds of subpixel chords. Match the ink
// of the whole device, independent of the number of chords the plotter used.
// Coordinates here are the same page pixels as extractVectorGeometry.
const GRID = 20;
const CELLS = GRID * GRID;
const width = (b) => b.x1 - b.x0;
const height = (b) => b.y1 - b.y0;
const side = (b) => Math.max(width(b), height(b));
const center = (b) => [(b.x1 + b.x0) / 2, (b.y1 + b.y0) / 2];

function bounds(s, ids) {
  let x0 = Infinity,
    x1 = -Infinity,
    y0 = Infinity,
    y1 = -Infinity;
  for (const i of ids) {
    x0 = Math.min(x0, s[i], s[i + 2]);
    x1 = Math.max(x1, s[i], s[i + 2]);
    y0 = Math.min(y0, s[i + 1], s[i + 3]);
    y1 = Math.max(y1, s[i + 1], s[i + 3]);
  }
  return { x0, x1, y0, y1 };
}

// A fine cross and a heavy dot can occupy exactly the same signature
// cells inside a large outline. Measure a detached mark in the original
// pen before normalizing. Leave a wire running through the center alone.
function centerMark(s, meta, ids, cx, cy, size) {
  const widths = new Float64Array(16);
  let ink = 0;
  for (const i of ids) {
    const x = s[i] - cx,
      y = s[i + 1] - cy,
      u = s[i + 2] - cx,
      v = s[i + 3] - cy;
    const dx = u - x,
      dy = v - y,
      d2 = dx * dx + dy * dy;
    if (d2 < 0.0001) continue;
    const t = Math.max(0, Math.min(1, -(x * dx + y * dy) / d2));
    if (Math.hypot(x + t * dx, y + t * dy) > size * 0.16) continue;
    if (meta[i / 4] & 4 || Math.max(Math.hypot(x, y), Math.hypot(u, v)) > size * 0.16) return null;
    const len = Math.sqrt(d2);
    widths[meta[i / 4] >> 4] += len;
    ink += len;
  }
  if (!ink) return -1;
  if (ink < size * 0.12 || ink > size * 0.8) return null;
  const pen = widths.findIndex((w) => w > ink * 0.8);
  return pen >= 0 ? pen : null;
}

// Splat samples at equal arc length. Saturation keeps overprinted outlines
// from outweighing interior strokes. A second plane preserves actual fills.
function signature(s, meta, ids, box) {
  const v = new Float32Array(2 * CELLS);
  const [cx, cy] = center(box),
    k = (GRID - 4) / side(box);
  let length = 0,
    fill = 0;
  const widths = new Float64Array(16);
  for (const i of ids) {
    const dx = s[i + 2] - s[i],
      dy = s[i + 3] - s[i + 1];
    const len = Math.hypot(dx, dy);
    if (len < 0.01) continue;
    const n = Math.ceil(len * k * 2),
      weight = (len * k) / n;
    const plane = meta[i / 4] & 4 ? CELLS : 0;
    length += len;
    if (plane) fill += len;
    else widths[meta[i / 4] >> 4] += len;
    for (let j = 0; j < n; j++) {
      const t = (j + 0.5) / n;
      const x = (s[i] + t * dx - cx) * k + (GRID - 1) / 2;
      const y = (s[i + 1] + t * dy - cy) * k + (GRID - 1) / 2;
      const ix = Math.floor(x),
        iy = Math.floor(y);
      if (ix < 0 || iy < 0 || ix >= GRID - 1 || iy >= GRID - 1) continue;
      const p = plane + iy * GRID + ix,
        a = x - ix,
        b = y - iy;
      v[p] += weight * (1 - a) * (1 - b);
      v[p + 1] += weight * a * (1 - b);
      v[p + GRID] += weight * (1 - a) * b;
      v[p + GRID + 1] += weight * a * b;
    }
  }
  let norm = 0;
  for (let i = 0; i < v.length; i++) {
    v[i] = Math.min(1, v[i]);
    norm += v[i] * v[i];
  }
  norm = Math.sqrt(norm);
  if (norm) for (let i = 0; i < v.length; i++) v[i] /= norm;
  // Filled discs in plotted PDFs often consist of a clipping path,
  // a solid rectangle and the stroked perimeter. Internal pipe fragments
  // are invisible under the fill. Require both the full fill and the rim.
  const filled = ids.filter((i) => (meta[i / 4] & 4) !== 0);
  // Some writers split a filled circle into two clipped half-discs.
  const halves = [false, false];
  const solid =
    filled.length &&
    filled.some((i, j) => {
      if (j + 3 >= filled.length || filled[j + 3] !== i + 12) return false;
      const r = bounds(s, filled.slice(j, j + 4));
      if (
        width(r) > side(box) * 0.9 &&
        height(r) > side(box) * 0.38 &&
        height(r) < side(box) * 0.56 &&
        Math.min(Math.abs(r.y0 - cy), Math.abs(r.y1 - cy)) < side(box) * 0.055
      )
        halves[Number((r.y0 + r.y1) / 2 > cy)] = true;
      if (Math.min(width(r), height(r)) < side(box) * 0.89) return false;
      let area = 0;
      for (let p = i; p <= i + 12; p += 4)
        area += (s[p] - cx) * (s[p + 3] - cy) - (s[p + 1] - cy) * (s[p + 2] - cx);
      return Math.abs(area) > 1.65 * width(box) * height(box);
    });
  let rim = 0;
  if (solid || halves.every(Boolean))
    for (const i of ids) {
      if (meta[i / 4] & 4) continue;
      const radius = Math.hypot(s[i] - cx, s[i + 1] - cy);
      if (Math.abs(radius / side(box) - 0.5) > 0.055) continue;
      const bin = Math.floor((Math.atan2(s[i + 1] - cy, s[i] - cx) / Math.PI + 1) * 4 + 0.5) % 8;
      rim |= 1 << bin;
    }
  // Compare weights only on single-pen outlines. Filled regions and
  // mixed-weight hatching frequently change pens inside one symbol.
  const weight = widths.findIndex((n) => n > length * 0.85);
  const mark =
    ids.length >= 20 && !fill && length >= side(box) * 6 ? centerMark(s, meta, ids, cx, cy, side(box)) : null;
  return { v, length, fill, weight, disc: rim === 255, mark };
}

function variants(v) {
  const out = [];
  for (const mirrored of [false, true]) {
    for (let turns = 0; turns < 4; turns++) {
      const rot = new Float32Array(v.length);
      for (let i = 0; i < v.length; i++) {
        let x = i % GRID,
          y = Math.floor((i % CELLS) / GRID);
        if (mirrored) x = GRID - 1 - x;
        for (let r = 0; r < turns; r++) [x, y] = [GRID - 1 - y, x];
        rot[(i >= CELLS ? CELLS : 0) + y * GRID + x] = v[i];
      }
      out.push({ v: rot, rotation: turns * 90, mirrored });
    }
  }
  return out;
}

function closedRim(s, meta, ids, minSize, maxSize = Infinity) {
  let path = [];
  for (const i of ids) {
    if (meta[i / 4] & 4) continue;
    if (path.length && (i !== path.at(-1) + 4 || Math.abs(s[i] - s[i - 2]) + Math.abs(s[i + 1] - s[i - 1]) > 0.05))
      path = [];
    path.push(i);
    if (path.length >= 12 && Math.hypot(s[i + 2] - s[path[0]], s[i + 3] - s[path[0] + 1]) < 0.1) {
      const ring = bounds(s, path);
      if (Math.min(width(ring), height(ring)) > minSize && side(ring) < maxSize) return ring;
      path = [];
    }
  }
  return null;
}

// Use the inner extent of dense strokes to avoid registering an entire
// symbol against a short pipe stub, leader or end of a hatch.
function stableBounds(s, meta, ids) {
  const b = bounds(s, ids);
  if (ids.length < 200) {
    // A triangular body may end in a short retraced stem or round cap.
    // Register on its three sides while comparing all strokes.
    const body = ids.filter((i) => Math.hypot(s[i] - s[i + 2], s[i + 1] - s[i + 3]) > side(b) * 0.32);
    if (
      body.length === 3 &&
      body.every(
        (i) =>
          Math.hypot(s[i] - s[i + 2], s[i + 1] - s[i + 3]) > side(b) * 0.6 &&
          body.some((j) => j !== i && Math.hypot(s[i] - s[j + 2], s[i + 1] - s[j + 3]) < 0.5),
      )
    ) {
      const triangle = bounds(s, body);
      if (side(triangle) > 0.75 * side(b)) return triangle;
    }
  }
  if (ids.length < 20) return b;
  const weights = new Map();
  for (const i of ids) {
    const w = meta[i / 4] >> 4;
    weights.set(w, (weights.get(w) || 0) + Math.hypot(s[i + 2] - s[i], s[i + 3] - s[i + 1]));
  }
  const total = [...weights.values()].reduce((a, b) => a + b, 0);
  const core = ids.filter((i) => weights.get(meta[i / 4] >> 4) >= total * 0.12);
  if (!core.length) return b;
  // A closed rim is a more stable reference than the end of a pipe.
  if (ids.length >= 100 || ids.some((i) => meta[i / 4] & 4)) {
    const rim = closedRim(s, meta, ids, side(b) * (ids.length >= 200 ? 0.75 : 0.86));
    if (rim) return rim;
  }
  const clean = bounds(s, core);
  return side(clean) > side(b) * 0.74 ? clean : b;
}

// An open ring and a grey-filled ring can have identical black linework.
function hasShading(s, meta, lum, ids, pen, box) {
  const [x, y] = center(box),
    r = side(box) * 0.57;
  let length = 0;
  for (const i of ids) {
    if (!(meta[i / 4] & 4) || lum[i / 4] <= pen + 48 || lum[i / 4] >= 200) continue;
    if (Math.max(Math.abs(s[i] - x), Math.abs(s[i + 1] - y), Math.abs(s[i + 2] - x), Math.abs(s[i + 3] - y)) > r)
      continue;
    length += Math.hypot(s[i] - s[i + 2], s[i + 1] - s[i + 3]);
  }
  return length > side(box) * 1.25;
}

// Many plotted dots are nests of stroked circles. Verify their radii
// together so a nearby fine-line fitting cannot turn one into a miss.
function ringProfile(s, meta, ids, box) {
  if (ids.length < 40 || ids.length > 600) return null;
  const [x, y] = center(box),
    size = side(box);
  const radii = [],
    lines = [];
  let path = [];
  for (const i of ids) {
    if (meta[i / 4] & 4) continue;
    if (path.length && (i !== path.at(-1) + 4 || Math.hypot(s[i] - s[i - 2], s[i + 1] - s[i - 1]) > 0.05))
      path = [];
    path.push(i);
    if (path.length < 6 || Math.hypot(s[i + 2] - s[path[0]], s[i + 3] - s[path[0] + 1]) > 0.1) continue;
    const b = bounds(s, path),
      [cx, cy] = center(b);
    const radius = side(b) / 2;
    if (
      Math.hypot(cx - x, cy - y) < size * 0.035 &&
      path.every((j) => Math.abs(Math.hypot(s[j] - cx, s[j + 1] - cy) - radius) < size * 0.04)
    ) {
      radii.push(radius / size);
      lines.push(...path);
    }
    path = [];
  }
  if (radii.length < 4 || Math.max(...radii) < 0.47 || Math.min(...radii) > 0.14) return null;
  const used = new Set(lines);
  const pen = meta[lines[0] / 4] >> 4;
  // Retain distinguishing interior marks in the device's pen.
  if (
    ids.some(
      (i) =>
        !used.has(i) &&
        !(meta[i / 4] & 4) &&
        meta[i / 4] >> 4 === pen &&
        Math.hypot((s[i] + s[i + 2]) / 2 - x, (s[i + 1] + s[i + 3]) / 2 - y) < size * 0.42,
    )
  )
    return null;
  return radii.sort((a, b) => a - b);
}

export function compactSeed({ segs: s, meta, lum, rect }) {
  if (!s || !meta || !lum || meta.length !== s.length / 4 || lum.length !== s.length / 4) return null;
  const [[a, b], [c, d]] = rect;
  const x0 = Math.min(a, c),
    y0 = Math.min(b, d),
    x1 = Math.max(a, c),
    y1 = Math.max(b, d);
  if (![x0, x1, y0, y1].every(Number.isFinite) || Math.max(x1 - x0, y1 - y0) > 52) return null;
  const ids = [];
  let pen = Infinity;
  for (let i = 0; i < s.length; i += 4) {
    if (meta[i / 4] & 2 || lum[i / 4] >= 250 || !Number.isFinite(s[i] + s[i + 1] + s[i + 2] + s[i + 3])) continue;
    if (
      s[i] < x0 ||
      s[i] > x1 ||
      s[i + 1] < y0 ||
      s[i + 1] > y1 ||
      s[i + 2] < x0 ||
      s[i + 2] > x1 ||
      s[i + 3] < y0 ||
      s[i + 3] > y1
    )
      continue;
    if (Math.abs(s[i] - s[i + 2]) + Math.abs(s[i + 1] - s[i + 3]) < 0.01) continue;
    pen = Math.min(pen, lum[i / 4]);
    ids.push(i);
  }

  const ink = ids.filter((i) => lum[i / 4] <= pen + 48);
  if (ink.length < 3 || ink.length > 2000) return null;
  const box = stableBounds(s, meta, ink),
    size = side(box);
  if (size < 5 || size > 40 || Math.min(width(box), height(box)) < 0.45 * size) return null;
  if (ink.length < 6) {
    // Preserve the ordinary refusal for a tick or an open zigzag.
    const closed = ink.every((i) =>
      ink.some(
        (j) =>
          j !== i &&
          Math.min(Math.hypot(s[i] - s[j + 2], s[i + 1] - s[j + 3]), Math.hypot(s[i] - s[j], s[i + 1] - s[j + 1])) <
            0.25,
      ),
    );
    if (!closed) return null;
  }
  const sig = signature(s, meta, ink, box);
  const shaded = hasShading(s, meta, lum, ids, pen, box);
  const rings = ringProfile(s, meta, ink, box);
  if (sig.length < size * 2.5) return null;
  return { ...sig, size, pen, shaded, rings, box, center: center(box), segments: ink.length };
}

export function compactSearch(seed, { segs: s, meta, lum }, source) {
  if (!seed || !s || s.length < 20000 || meta?.length !== s.length / 4 || lum?.length !== s.length / 4) return null;
  const { size, pen } = seed;
  const limit = size * 1.28,
    cells = new Map(),
    parts = [];
  const key = (x, y) => x * 1048576 + y;
  // Join consecutive pen strokes into paths, retaining small closed components.
  for (let i = 0; i < s.length;) {
    const start = i,
      f = meta[i / 4],
      l = lum[i / 4];
    i += 4;
    if (f & 2 || l >= 250) continue;
    while (
      i < s.length &&
      meta[i / 4] === f &&
      lum[i / 4] === l &&
      Math.abs(s[i] - s[i - 2]) + Math.abs(s[i + 1] - s[i - 1]) < 0.05
    )
      i += 4;
    if (i - start > 8000) continue;
    const ids = [];
    for (let j = start; j < i; j += 4) ids.push(j);
    const box = bounds(s, ids);
    if (!Number.isFinite(side(box)) || side(box) < 0.03 || side(box) > limit) continue;
    const [x, y] = center(box),
      gx = Math.floor(x / limit),
      gy = Math.floor(y / limit);
    if (Math.max(Math.abs(gx), Math.abs(gy)) >= 524288) return null;
    const p = { ...box, ids, gx, gy, offPen: Math.abs(l - pen) > 48, shaded: f & 4 && l > pen + 48 && l < 200 };
    parts.push(p);
    const k = key(gx, gy);
    if (!cells.has(k)) cells.set(k, []);
    cells.get(k).push(p);
  }
  // Allow a slightly larger gap between separate hatch strokes.
  const gap = seed.length / size > 8 && seed.length / seed.segments > 1 ? size * 0.17 : 0.65;
  const vv = variants(seed.v);
  const hits = [];
  let considered = 0,
    dropped = 0;
  for (const p of parts) {
    if (p.used) continue;
    const neighbors = [],
      shades = [];
    for (let x = p.gx - 1; x <= p.gx + 1; x++)
      for (let y = p.gy - 1; y <= p.gy + 1; y++) {
        const cell = cells.get(key(x, y));
        if (cell?.length > 4096) return null;
        if (cell)
          for (const q of cell) {
            if (q.shaded) shades.push(q);
            if (!q.used && q.offPen === p.offPen) neighbors.push(q);
          }
      }
    const box = { ...p },
      ids = [...p.ids];
    p.used = true;
    let more = true,
      overflow = false;
    while (more) {
      more = false;
      for (const q of neighbors) {
        if (q.used || q.x0 > box.x1 + gap || q.y0 > box.y1 + gap || q.x1 < box.x0 - gap || q.y1 < box.y0 - gap)
          continue;
        const x0 = Math.min(box.x0, q.x0),
          x1 = Math.max(box.x1, q.x1),
          y0 = Math.min(box.y0, q.y0),
          y1 = Math.max(box.y1, q.y1);
        if (x1 - x0 > limit || y1 - y0 > limit) continue;
        if (ids.length + q.ids.length > 8000) {
          q.used = true;
          overflow = true;
          continue;
        }
        Object.assign(box, { x0, x1, y0, y1 });
        ids.push(...q.ids);
        q.used = true;
        more = true;
      }
    }
    if (overflow) {
      dropped++;
      continue;
    }
    if (ids.length < 3 || side(box) < size * 0.83 || Math.min(width(box), height(box)) < size * 0.4) continue;
    let fitted = stableBounds(s, meta, ids);
    if (side(fitted) > size * 1.1 && (seed.disc || seed.segments >= 100)) {
      fitted = closedRim(s, meta, ids, size * 0.92, size * 1.08) || fitted;
    }
    const at = center(fitted);
    if (source && Math.hypot(at[0] - seed.center[0], at[1] - seed.center[1]) < size * 0.6) continue;
    considered++;
    const sig = signature(s, meta, ids, fitted);
    const shaded =
      shades.length > 0 &&
      hasShading(
        s,
        meta,
        lum,
        shades.flatMap((q) => q.ids),
        pen,
        fitted,
      );
    let best = 0,
      orient;
    for (const variant of vv) {
      let score = 0;
      for (let i = 0; i < sig.v.length; i++) score += sig.v[i] * variant.v[i];
      if (score > best) {
        best = score;
        orient = variant;
      }
    }
    // Dense marks underneath a solid disc can change the stroke score.
    // Require independently verified fill, a full rim and the original size.
    const discMatch = seed.disc && sig.disc && best > 0.68 && Math.abs(side(fitted) / size - 1) < 0.04;
    if (best < 0.77 && !discMatch) continue;
    const rings = seed.rings && best < 0.92 && ringProfile(s, meta, ids, fitted);
    const ringMatch =
      !!rings && rings.length === seed.rings.length && rings.every((r, i) => Math.abs(seed.rings[i] - r) < 0.018);
    const differentWeight = seed.weight >= 0 && sig.weight >= 0 && seed.weight !== sig.weight;
    // Check fine details only for high-similarity candidates. A heavily
    // overprinted hatch can saturate the grid in every occupied cell.
    const differentCenter = seed.mark != null && sig.mark != null && seed.mark !== sig.mark;
    const mixedHatch =
      seed.length > size * 12 &&
      seed.weight >= 0 &&
      sig.weight < 0 &&
      !seed.fill &&
      !sig.fill &&
      sig.length > seed.length * 1.35;
    hits.push({
      differentCenter,
      mixedHatch,
      discMatch,
      ringMatch,
      shaded,
      differentWeight,
      offPen: p.offPen,
      at,
      rotation: orient.rotation,
      mirrored: orient.mirrored,
      score: Math.min(1, best),
      scale: side(fitted) / size,
      fill: sig.fill,
    });
  }
  return { hits, considered, dropped };
}
