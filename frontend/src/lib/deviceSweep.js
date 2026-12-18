import { crossingInk, addNearbyStroke } from "./sweepCrossings.js";

// Repeated plan blocks (light fittings, outlets, air devices, plumbing
// fixtures, etc.). Register on strokes within a device rather than growing
// connected components into the wires, walls or ductwork touching it.
const visible = (meta, lum, j) => !(meta[j] & 2) && lum[j] < 250;
const valid = ({ segs, meta, lum }) => segs && meta?.length === segs.length / 4 && lum?.length === meta.length;
const length = (s, i) => Math.hypot(s[i + 2] - s[i], s[i + 3] - s[i + 1]);
const weight = (flag) => flag & 0xf4; // pen weight & fill, independent of curve subdivision
const sum = (lines) => lines.reduce((n, l) => n + l.len, 0);

function line(x, y, u, v, flag, pen) {
  const dx = u - x,
    dy = v - y;
  return { x, y, dx, dy, len: Math.hypot(dx, dy), flag, pen };
}

// A pair of short parallel bars that traverse the body of an outlet
// often terminates just OUTSIDE its marquee. Preserve the interior part.
// Ignore long runs through the block and short stubs around its edges.
function bodyLine(x, y, u, v, flag, pen, rx, ry) {
  const a = Math.max(Math.abs(x), Math.abs(u)) / rx;
  const b = Math.max(Math.abs(y), Math.abs(v)) / ry;
  const l = line(x, y, u, v, flag, pen);
  if (l.len < 0.08 || !Number.isFinite(l.len)) return;
  if (Math.max(a, b) <= 1.015) return l;
  if (Math.max(a, b) > 2.7 || l.len > 4.4 * Math.max(rx, ry)) return;
  const t = -(x * l.dx + y * l.dy) / (l.len * l.len);
  if (t <= 0 || t >= 1) return;
  const r = Math.min(rx, ry);
  const px = x + t * l.dx,
    py = y + t * l.dy;
  if (Math.hypot(px, py) > r * 0.62 || Math.min(t, 1 - t) * l.len < r * 0.53) return;
  const k = (r * 0.76) / l.len;
  return {
    ...line(px - k * l.dx, py - k * l.dy, px + k * l.dx, py + k * l.dy, flag, pen),
    crossing: true,
    full: l,
  };
}

// Fit a lettered device to its actual enclosing frame. The rectangle
// a person drags may contain an adjoining lead or cut a rotated corner.
// Require a closed, single-pen cycle enclosing the selected text center.
function letterFrame(input, word, cx, cy, rx, ry) {
  if (!word || word.includes("/")) return;
  const spans = (input.spans || []).filter(
    (sp) =>
      Math.abs((sp.x0 + sp.x1) / 2 - cx) <= rx &&
      Math.abs((sp.y0 + sp.y1) / 2 - cy) <= ry &&
      (sp.str || "").trim(),
  );
  if (spans.length !== 1) return;
  const tx = (spans[0].x0 + spans[0].x1) / 2,
    ty = (spans[0].y0 + spans[0].y1) / 2;
  const { segs: s, meta, lum } = input,
    edges = [];
  const r = Math.max(rx, ry);
  for (let i = 0; i < s.length; i += 4) {
    if (
      !visible(meta, lum, i / 4) ||
      meta[i / 4] & 4 ||
      Math.abs(s[i] - cx) > rx + r * 0.65 ||
      Math.abs(s[i + 1] - cy) > ry + r * 0.65
    )
      continue;
    const len = length(s, i);
    if (len < r * 0.38 || len > 2.5 * r) continue;
    edges.push([s[i], s[i + 1], s[i + 2], s[i + 3], weight(meta[i / 4]), lum[i / 4]]);
    if (edges.length > 80) return;
  }
  let best,
    bestDist = Infinity;
  for (const first of edges) {
    const path = [first],
      xs = [first[0]],
      ys = [first[1]];
    let x = first[2],
      y = first[3];
    while (path.length <= 8) {
      if (Math.hypot(first[0] - x, first[1] - y) < 0.45) {
        if (path.length < 4) break; // A single side can be plotted as two edges.
        const X = (Math.min(...xs) + Math.max(...xs)) / 2,
          Y = (Math.min(...ys) + Math.max(...ys)) / 2;
        const w = (Math.max(...xs) - Math.min(...xs)) / 2,
          h = (Math.max(...ys) - Math.min(...ys)) / 2;
        const dist = Math.hypot(X - tx, Y - ty);
        if (
          w < rx * 0.4 ||
          h < ry * 0.4 ||
          w > rx * 1.55 ||
          h > ry * 1.55 ||
          dist > Math.min(w, h) * 0.72 ||
          dist >= bestDist
        )
          break;
        const signs = xs.map((a, j) => {
          const k = (j + 1) % xs.length;
          return (a - tx) * (ys[k] - ty) - (xs[k] - tx) * (ys[j] - ty);
        });
        if (!signs.every((v) => v > 0) && !signs.every((v) => v < 0)) break;
        bestDist = dist;
        best = { cx: X, cy: Y, rx: w + 1.1, ry: h + 1.1, flag: first[4], pen: first[5] };
        break;
      }
      const next = edges.find(
        (e) =>
          !path.includes(e) &&
          e[4] === first[4] &&
          e[5] === first[5] &&
          (Math.hypot(e[0] - x, e[1] - y) < 0.45 || Math.hypot(e[2] - x, e[3] - y) < 0.45),
      );
      if (!next) break;
      path.push(next);
      xs.push(x);
      ys.push(y);
      const j = Math.hypot(next[0] - x, next[1] - y) < 0.45 ? 2 : 0;
      x = next[j];
      y = next[j + 1];
    }
  }
  return best;
}

// Use a whole straight edge to locate the symbol even when the PDF
// plotter inserted vertices at intersections. Only join adjacent, touching
// strokes of the same pen. Verification still uses the original geometry.
function edgeEnd({ segs: s, meta, lum }, i, allowed) {
  if (meta[i / 4] & 5) return i;
  let j = i;
  const dx = s[i + 2] - s[i],
    dy = s[i + 3] - s[i + 1],
    len = Math.hypot(dx, dy);
  if (len < 0.35) return i;
  while (j + 4 < s.length && j - i < 44) {
    const k = j + 4;
    if (
      Math.abs(s[k] - s[j + 2]) > 0.12 ||
      Math.abs(s[k + 1] - s[j + 3]) > 0.12 ||
      meta[k / 4] !== meta[i / 4] ||
      lum[k / 4] !== lum[i / 4] ||
      (allowed && !allowed.has(k))
    )
      break;
    const x = s[k + 2] - s[k],
      y = s[k + 3] - s[k + 1];
    if (x * dx + y * dy <= 0 || Math.abs(x * dy - y * dx) > len * Math.min(0.12, Math.hypot(x, y) * 0.012)) break;
    j = k;
  }
  return j;
}

function landmarks(input, body, cx, cy) {
  const { segs: s } = input;
  const allowed = new Set(body.map((l) => l.id)),
    result = [];
  let last = -1;
  for (const l of body) {
    if (l.id <= last) continue;
    last = edgeEnd(input, l.id, allowed);
    result.push(last === l.id ? l : line(l.x, l.y, s[last + 2] - cx, s[last + 3] - cy, l.flag, l.pen));
  }
  return result;
}

export function deviceSeed(input, word) {
  if (!valid(input)) return null;
  const {
    segs: s,
    meta,
    lum,
    rect: [[a, b], [c, d]],
  } = input;
  let cx = (a + c) / 2,
    cy = (b + d) / 2,
    rx = Math.abs(c - a) / 2,
    ry = Math.abs(d - b) / 2;
  const frame = Math.max(rx, ry) <= 105 && letterFrame(input, word, cx, cy, rx, ry);
  if (frame && !(frame.ry < ry * 0.6 && frame.cy - cy > ry * 0.4)) ({ cx, cy, rx, ry } = frame);
  const size = 2 * Math.max(rx, ry);
  if (!(size >= 12 && size <= 210 && Math.min(rx, ry) >= 4)) return null;

  let lines = [];
  const near = [];
  for (let i = 0; i < s.length; i += 4) {
    if (Math.abs(s[i] - cx) > rx * 2.7 || Math.abs(s[i + 1] - cy) > ry * 2.7 || !visible(meta, lum, i / 4))
      continue;
    const l = bodyLine(
      s[i] - cx,
      s[i + 1] - cy,
      s[i + 2] - cx,
      s[i + 3] - cy,
      weight(meta[i / 4]),
      lum[i / 4],
      rx,
      ry,
    );
    if (!(meta[i / 4] & 4))
      addNearbyStroke(near, rx, ry, s[i] - cx, s[i + 1] - cy, s[i + 2] - cx, s[i + 3] - cy, i);
    if (l) lines.push({ ...l, id: i });
    if (lines.length > 2000) return null;
  }
  const crossing = crossingInk(near, rx, ry);
  let cropped;
  if (crossing) {
    const kept = lines.filter((l) => !crossing.has(l.id));
    if (kept.length < lines.length) {
      cropped = {
        segments: lines.length - kept.length,
        share: Math.round(100 * (1 - sum(kept) / sum(lines))) / 100,
      };
      lines = kept;
    }
  }
  // An isolated piece of black pipe may be drawn over a grey plumbing block.
  // Use the darkest substantial group, without absorbing the screened plan.
  const ink = lines.filter((l) => !l.crossing);
  const total = sum(ink);
  let pen = Infinity,
    accumulated = 0;
  for (const l of ink.sort((a, b) => a.pen - b.pen)) {
    accumulated += l.len;
    if (accumulated >= total * 0.24) {
      pen = l.pen;
      break;
    }
  }
  if (frame) pen = frame.pen;
  let main = lines.filter((l) => Math.abs(l.pen - pen) <= 48);
  // Ignore finer service runs across a heavy fixture outline.
  const heavy = Math.max(...main.map((l) => l.flag & 240));
  const bold = main.filter((l) => (l.flag & 240) === heavy);
  const heavyOnly = heavy >= 48 && bold.length >= 6 && sum(bold) > sum(main) * 0.76;
  if (heavyOnly) main = bold;
  // Clipped fills on rotated triangles have a very different rectangular
  // backing path. Register on the actual outline and check fill separately.
  const outline = main.filter((l) => !(l.flag & 4) && !l.crossing && l.len > size * 0.5);
  const triangle =
    outline.length === 3 &&
    main.some((l) => l.flag & 4) &&
    outline.every((l) =>
      outline.some(
        (m) =>
          m !== l &&
          Math.min(Math.hypot(l.x - m.x, l.y - m.y), Math.hypot(l.x - m.x - m.dx, l.y - m.y - m.dy)) < 0.5,
      ),
    );
  if (triangle) main = main.filter((l) => !(l.flag & 4));
  const body = main.filter((l) => !l.crossing);
  if (body.length < 3 || sum(body) < size * 1.7 || body.length > 1500) return null;
  const cross = main.filter((l) => l.crossing);
  const paired =
    !frame &&
    cross.some((l) =>
      cross.some(
        (m) =>
          m !== l &&
          Math.abs(l.dx * m.dy - l.dy * m.dx) < 0.08 * l.len * m.len &&
          Math.hypot(l.x + l.dx / 2 - m.x - m.dx / 2, l.y + l.dy / 2 - m.y - m.dy / 2) > Math.min(rx, ry) * 0.18,
      ),
    );
  const outlet = paired && !word && outletSeed(input, cx, cy, rx, ry);
  const kept = paired ? main : body;
  // Use the full bar to register the symbol, but compare just the part
  // through the body. Wall connections change the ends of the bars.
  const joined = landmarks(input, body, cx, cy);
  // A tiny extension at a fixture corner varies from copy to copy.
  // Prefer original edges unless joining substantially improves the
  // registration baseline.
  const longest = (ls) => ls.reduce((best, l) => Math.max(best, l.len), 0);
  const stable = longest(body) >= 0.9 * longest(joined) ? body : joined;
  const anchors = stable.filter((l) => l.len >= 1.5).sort((a, b) => b.len - a.len);
  if (anchors.length < 3) return null;
  let anchor = anchors[0];
  if (paired && anchor.len < size * 0.15) anchor = cross[0].full;
  if (anchor.len < size * 0.062) return null;
  if (body.length <= 5) {
    const connected = body.filter((l) =>
      body.some(
        (m) =>
          m !== l &&
          Math.min(Math.hypot(l.x - m.x, l.y - m.y), Math.hypot(l.x - m.x - m.dx, l.y - m.y - m.dy)) < 0.45,
      ),
    );
    if (connected.length < 3 || connected.length < body.length - 1) return null;
  }
  const spread = (l) =>
    Math.hypot(l.x + l.dx / 2 - anchor.x - anchor.dx / 2, l.y + l.dy / 2 - anchor.y - anchor.dy / 2);
  const probes = anchors
    .filter((l) => l !== anchor)
    .sort((a, b) => spread(b) * Math.sqrt(b.len) - spread(a) * Math.sqrt(a.len));
  const far = probes[0];
  if (spread(far) < Math.min(rx, ry) * 0.65) return null;
  const shaded = lines.some((l) => l.flag & 4 && l.pen > pen + 48 && l.pen < 200 && l.len > size * 0.25);
  const dominant = kept.every((l) => l.flag === anchor.flag) ? anchor.flag : null;
  return {
    cropped,
    diffuser: diffuser(kept, rx, ry),
    frame,
    outlet,
    triangle,
    heavyOnly,
    heavy,
    shaded,
    dominant,
    center: outlet ? [outlet.x, outlet.y] : [cx, cy],
    rx,
    ry,
    word,
    pen,
    size,
    lines: kept,
    anchor,
    far,
    paired,
    length: sum(kept),
  };
}

// Fraction of the template's ink missing in the other direction. Sample
// along edges instead of comparing segment counts (a curve may be split).
function uncovered(lines, other, tol, radius) {
  let miss = 0,
    longest = 0,
    inner = 0;
  for (const l of lines) {
    const n = Math.min(16, Math.ceil(l.len / tol));
    let bad = 0;
    sample: for (let j = 0; j < n; j++) {
      const t = (j + 0.5) / n,
        x = l.x + t * l.dx,
        y = l.y + t * l.dy;
      for (const m of other) {
        if ((l.flag & 4) !== (m.flag & 4)) continue;
        const u = Math.max(0, Math.min(1, ((x - m.x) * m.dx + (y - m.y) * m.dy) / (m.len * m.len)));
        const dx = x - m.x - u * m.dx,
          dy = y - m.y - u * m.dy;
        if (dx * dx + dy * dy <= tol * tol) continue sample;
      }
      bad++;
      if (x * x + y * y < radius * radius) inner += l.len / n;
    }
    miss += (l.len * bad) / n;
    if (bad >= n * 0.55) longest = Math.max(longest, l.len);
  }
  return { miss, longest, inner };
}

function diffuser(lines, rx, ry) {
  if (Math.abs(rx - ry) > 1.5 || rx < 14 || lines.length < 6 || lines.some((l) => l.flag & 4)) return null;
  const r = (rx + ry) / 2;
  let spokes = 0,
    sides = 0,
    hub = 0,
    details = 0;
  for (const { x, y, dx, dy, len } of lines) {
    const u = x + dx,
      v = y + dy;
    if (len > r * 1.65 && Math.min(Math.abs(dx), Math.abs(dy)) < r * 0.06) {
      if (Math.abs(dx) > Math.abs(dy) && Math.abs(y) > 0.8 * r) sides |= y > 0 ? 1 : 2;
      else if (Math.abs(dy) > Math.abs(dx) && Math.abs(x) > 0.8 * r) sides |= x > 0 ? 4 : 8;
      else return null;
    } else if (
      Math.abs(Math.abs(dx) - Math.abs(dy)) < r * 0.06 &&
      Math.abs(x * dy - y * dx) < r * len * 0.06 &&
      len > r * 0.73
    ) {
      for (const [a, b, c, d] of [
        [x, y, u, v],
        [u, v, x, y],
      ]) {
        if (
          Math.min(Math.abs(a), Math.abs(b)) < 0.8 * r ||
          Math.max(c * Math.sign(a), d * Math.sign(b)) > 0.45 * r
        )
          continue;
        spokes |= 1 << ((a > 0 ? 1 : 0) + (b > 0 ? 2 : 0));
        if (Math.sign(c) === Math.sign(a) && Math.hypot(c, d) > 0.2 * r) hub++;
      }
    } else {
      if (len > r * 0.72 || Math.max(Math.abs(x), Math.abs(y), Math.abs(u), Math.abs(v)) > r * 1.02) return null;
      details += len;
    }
  }
  if (sides !== 15 || spokes !== 15 || details > r * 6) return null;
  if (hub === 4 && details >= r * 1.4) return "hub";
  if (!hub && details > r && details < r * 5) return "cross";
  return null;
}

function compare(seed, local) {
  const tol = Math.max(0.48, Math.min(1.25, seed.size * 0.023));
  const len = sum(local);
  if (len < seed.length * 0.48 || len > seed.length * 2.4) return 0;
  const missing = uncovered(seed.lines, local, tol, Math.min(seed.rx, seed.ry) * 0.65);
  if (missing.miss > seed.length * 0.22) return 0;
  const extra = uncovered(local, seed.lines, tol, Math.min(seed.rx, seed.ry) * 0.65);
  // Flexible duct crossing a four-way diffuser varies from copy to
  // copy. Require the frame, all four spokes and the same center detail
  // before discounting a different routing of short duct strokes.
  if (
    seed.diffuser &&
    Math.max(missing.longest, extra.longest) < seed.size * 0.35 &&
    extra.miss / len < 0.24 &&
    diffuser(local, seed.rx, seed.ry) === seed.diffuser
  )
    return 0.96;
  const feature =
    seed.lines.length < 100 &&
    Math.max(missing.longest, extra.longest, missing.inner, extra.inner) > Math.max(seed.rx, seed.ry) * 0.55;
  return 1 - Math.max(missing.miss / seed.length, extra.miss / len, feature ? 0.12 : 0);
}

export function findDevices(seed, input, source) {
  if (!seed || !valid(input)) return null;
  const { segs: s, meta, lum } = input;
  const { anchor: a, far, rx, ry, size, pen } = seed;
  const cell = size * 0.55,
    grid = new Map(),
    probes = new Map(),
    anchors = [];
  const key = (x, y) => x * 1048576 + y;
  const thin = Math.max(rx, ry) > Math.min(rx, ry) * 2.1;
  const tol = thin ? a.len * 0.055 : Math.max(0.28, Math.min(1.3, a.len * 0.035));
  const eps = thin ? size * 0.105 : Math.min(2, Math.max(0.65, size * 0.034));
  const probeTol = thin ? 2 * eps : tol;
  function register(i, j, len) {
    if (Math.abs(len - a.len) <= tol && (meta[i / 4] & 4) === (a.flag & 4)) anchors.push(i, j);
    if (Math.abs(len - far.len) > probeTol) return;
    const x = (s[i] + s[j + 2]) / 2,
      y = (s[i + 1] + s[j + 3]) / 2;
    const k = key(Math.floor(x / cell), Math.floor(y / cell));
    if (!probes.has(k)) probes.set(k, []);
    probes.get(k).push(x, y);
  }
  for (let i = 0; i < s.length; i += 4) {
    if (!visible(meta, lum, i / 4)) continue;
    const len = length(s, i);
    if (!(len >= 0.08 && len <= size * 2.2)) continue;
    const x = Math.floor((s[i] + s[i + 2]) / (2 * cell)),
      y = Math.floor((s[i + 1] + s[i + 3]) / (2 * cell));
    if (Math.max(Math.abs(x), Math.abs(y)) >= 524288) return null;
    const k = key(x, y);
    if (!grid.has(k)) grid.set(k, []);
    grid.get(k).push(i);
    if (seed.outlet) continue;
    register(i, i, len);
    if (len < Math.max(a.len + tol, far.len + probeTol)) {
      const j = edgeEnd(input, i);
      if (j !== i) register(i, j, Math.hypot(s[j + 2] - s[i], s[j + 3] - s[i + 1]));
    }
    if (anchors.length > 80000) return null;
  }
  if (seed.outlet) return matchOutlets(seed, input, grid, key, cell, source);

  const hits = [],
    checked = new Map();
  let considered = 0,
    work = 0;
  for (let index = 0; index < anchors.length; index += 2) {
    const i = anchors[index],
      end = anchors[index + 1];
    const dx = s[end + 2] - s[i],
      dy = s[end + 3] - s[i + 1],
      len = Math.hypot(dx, dy);
    for (const mirror of [1, -1])
      for (const sign of [1, -1]) {
        const k = sign / (a.len * len);
        let cos = (mirror * a.dx * dx + a.dy * dy) * k,
          sin = (mirror * a.dx * dy - a.dy * dx) * k;
        // Avoid amplifying small plotting errors in short chords.
        if (Math.abs(sin) < 0.015) {
          cos = Math.sign(cos);
          sin = 0;
        }
        if (Math.abs(cos) < 0.015) {
          sin = Math.sign(sin);
          cos = 0;
        }
        const xx = mirror * cos,
          yx = mirror * sin;
        const x = (s[i] + s[end + 2]) / 2 - xx * (a.x + a.dx / 2) + sin * (a.y + a.dy / 2);
        const y = (s[i + 1] + s[end + 3]) / 2 - yx * (a.x + a.dx / 2) - cos * (a.y + a.dy / 2);
        if (source && Math.hypot(x - seed.center[0], y - seed.center[1]) < Math.min(rx, ry)) continue;
        const px = x + xx * (far.x + far.dx / 2) - sin * (far.y + far.dy / 2);
        const py = y + yx * (far.x + far.dx / 2) + cos * (far.y + far.dy / 2);
        let found = false;
        search: for (let col = Math.floor((px - eps) / cell); col <= Math.floor((px + eps) / cell); col++)
          for (let row = Math.floor((py - eps) / cell); row <= Math.floor((py + eps) / cell); row++) {
            const bucket = probes.get(key(col, row));
            if (!bucket) continue;
            if (bucket.length > 12000) return null;
            for (let j = 0; j < bucket.length; j += 2) {
              if (Math.abs(bucket[j] - px) > eps || Math.abs(bucket[j + 1] - py) > eps) continue;
              found = true;
              break search;
            }
          }
        if (!found) continue;
        const id = key(Math.round(x * 2), Math.round(y * 2));
        if ((checked.get(id)?.score || 0) >= 0.999) continue;
        if (++considered > 32000) return null;
        let local = [];
        const near = [];
        let shaded = false,
          fill = 0;
        const offPen = Math.abs(lum[i / 4] - pen) > 48;
        const targetPen = offPen ? lum[i / 4] : pen;
        const gx = Math.floor(x / cell),
          gy = Math.floor(y / cell);
        for (let u = gx - 2; u <= gx + 2; u++)
          for (let v = gy - 2; v <= gy + 2; v++) {
            const bucket = grid.get(key(u, v));
            if (!bucket) continue;
            for (const j of bucket) {
              const shade = meta[j / 4] & 4 && lum[j / 4] > targetPen + 48 && lum[j / 4] < 200;
              const ax = s[j] - x,
                ay = s[j + 1] - y,
                bx = s[j + 2] - x,
                by = s[j + 3] - y;
              const x0 = ax * xx + ay * yx,
                y0 = ay * cos - ax * sin,
                x1 = bx * xx + by * yx,
                y1 = by * cos - bx * sin;
              if (!(meta[j / 4] & 4)) addNearbyStroke(near, rx, ry, x0, y0, x1, y1, j);
              if (!shade && Math.abs(lum[j / 4] - targetPen) > 48) continue;
              const l = bodyLine(x0, y0, x1, y1, weight(meta[j / 4]), lum[j / 4], rx, ry);
              if (!l) continue;
              if (shade) {
                if (l.len > size * 0.25) shaded = true;
                continue;
              }
              if (seed.triangle && l.flag & 4) {
                fill += l.len;
                continue;
              }
              if (seed.heavyOnly && (l.flag & 240) < seed.heavy && !(l.flag & 4)) continue;
              if (l.crossing && !seed.paired) continue;
              l.id = j;
              local.push(l);
            }
          }
        if (local.length > 2000 || (seed.triangle && fill < size)) continue;
        work += local.length * seed.lines.length;
        if (work > 250000000) return null;
        // Strip proven crossings before scoring either direction. A
        // background wire must not supply a missing bar on a look-alike.
        const crossing = local.length >= 3 && crossingInk(near, rx, ry);
        const cropped = crossing && local.some((l) => crossing.has(l.id));
        if (cropped) local = local.filter((l) => !crossing.has(l.id));
        const score = compare(seed, local);
        if (score < 0.78 || score <= (checked.get(id)?.score || 0)) continue;
        const differentWeight = seed.dominant !== null && local.every((l) => l.flag !== seed.dominant);
        const hit = {
          cropped,
          differentWeight,
          shaded,
          at: [x, y],
          rotation: ((Math.atan2(sin, cos) * 180) / Math.PI + 360) % 360,
          mirrored: mirror < 0,
          offPen,
          score,
          scale: 1,
          method: "device",
          rx: Math.abs(cos) * rx + Math.abs(sin) * ry,
          ry: Math.abs(sin) * rx + Math.abs(cos) * ry,
        };
        checked.set(id, hit);
      }
  }
  // Nearly symmetric symbols can have two perfect fits a few pixels
  // apart. Favor the orientation of the example over the first edge
  // encountered in PDF order.
  const turn = (h) => Math.min(h.rotation, 360 - h.rotation);
  const ranked = [...checked.values()].sort(
    (a, b) => b.score - a.score || Number(a.mirrored) - Number(b.mirrored) || turn(a) - turn(b),
  );
  for (const h of ranked) {
    if (!hits.some((q) => Math.hypot(h.at[0] - q.at[0], h.at[1] - q.at[1]) < Math.min(rx, ry) * 0.8)) hits.push(h);
  }
  return { hits, considered };
}

// A round device's parallel bars may run past the selected box all the
// way to a wall. Locate the rim independently, then measure the pattern
// of chords relative to it, regardless of the polygon's starting vertex.
function rims({ segs: s, meta, lum }, accept) {
  for (let j = 0; j < s.length;) {
    const i = j;
    j += 4;
    if (meta[i / 4] & 6 || !visible(meta, lum, i / 4)) continue;
    while (
      j < s.length &&
      meta[i / 4] === meta[j / 4] &&
      lum[i / 4] === lum[j / 4] &&
      Math.hypot(s[j] - s[j - 2], s[j + 1] - s[j - 1]) < 0.08 &&
      Math.hypot(s[j - 2] - s[i], s[j - 1] - s[i + 1]) > 0.08
    )
      j += 4;
    const n = (j - i) / 4;
    if (n < 10 || n > 128 || Math.hypot(s[j - 2] - s[i], s[j - 1] - s[i + 1]) > 0.08) continue;
    let x = 0,
      y = 0;
    for (let k = i; k < j; k += 4) {
      x += s[k];
      y += s[k + 1];
    }
    x /= n;
    y /= n;
    let min = Infinity,
      max = 0;
    for (let k = i; k < j; k += 4) {
      const r = Math.hypot(s[k] - x, s[k + 1] - y);
      min = Math.min(min, r);
      max = Math.max(max, r);
    }
    if (min < max * 0.92 || min < 3) continue;
    accept({ x, y, r: (max + min) / 2, pen: lum[i / 4], flag: weight(meta[i / 4]) });
  }
}

function barsAt(input, rim, ids) {
  const { segs: s, meta, lum } = input;
  const { x, y, r, pen } = rim;
  const bars = [];
  let filled = false,
    sides = 0,
    outerRing = 0;
  for (const i of ids) {
    const dx = s[i + 2] - s[i],
      dy = s[i + 3] - s[i + 1],
      len = Math.hypot(dx, dy);
    if (len > r * 4.6) continue;
    const u = s[i] - x,
      v = s[i + 1] - y;
    if (meta[i / 4] & 4) {
      if (lum[i / 4] < 200 && Math.max(Math.abs(u), Math.abs(v), Math.abs(u + dx), Math.abs(v + dy)) < r * 1.2)
        filled = true;
      continue;
    }
    if (Math.abs(lum[i / 4] - pen) > 48) continue;
    if (len < r * 1.35) {
      if (Math.abs(Math.hypot(u, v) / r - 1.5) < 0.16 && Math.abs(Math.hypot(u + dx, v + dy) / r - 1.5) < 0.16)
        outerRing += len;
      continue;
    }
    const t = -(u * dx + v * dy) / len;
    if (Math.min(t, len - t) < r * 0.6) continue;
    const a = (u + (t * dx) / len) / r,
      b = (v + (t * dy) / len) / r;
    const distance = Math.hypot(a, b);
    if (distance > 0.86 && distance < 1.2 && len > 1.65 * r && len < 2.4 * r) sides++;
    if (distance > 0.72) continue;
    const ux = dx / len,
      uy = dy / len;
    if (!bars.some((m) => Math.hypot(m.a - a, m.b - b) < 0.06 && Math.abs(ux * m.uy - uy * m.ux) < 0.07))
      bars.push({ a, b, ux, uy, flag: weight(meta[i / 4]) });
    if (bars.length > 6) return null;
  }
  const pairs = [];
  for (let j = 0; j < bars.length; j++)
    for (const m of bars.slice(j + 1)) {
      const l = bars[j];
      if (Math.abs(l.ux * m.uy - l.uy * m.ux) > 0.07 || Math.hypot(l.a + m.a, l.b + m.b) > 0.12) continue;
      const span = Math.hypot(m.a - l.a, m.b - l.b);
      if (span >= 0.28) pairs.push({ span, angle: Math.atan2(l.uy, l.ux), flag: l.flag });
    }
  if (!pairs.length) return null;
  return { n: bars.length, pairs, filled, boxed: sides >= 3, outerRing: outerRing > r * 6 };
}

function outletSeed(input, cx, cy, rx, ry) {
  if (Math.min(rx, ry) < 6 || Math.max(rx, ry) > 40) return;
  const { segs: s, meta, lum } = input;
  let best;
  rims(input, (rim) => {
    if (
      Math.hypot(rim.x - cx, rim.y - cy) > 0.8 * rim.r ||
      rim.r < Math.max(rx, ry) * 0.48 ||
      rim.r > Math.min(rx, ry) * 1.05
    )
      return;
    if (!best || rim.r > best.r) best = rim;
  });
  if (!best) return;
  const ids = [];
  for (let i = 0; i < s.length; i += 4) {
    if (
      Math.abs(s[i] - best.x) < best.r * 5 &&
      Math.abs(s[i + 1] - best.y) < best.r * 5 &&
      visible(meta, lum, i / 4)
    )
      ids.push(i);
  }
  const bars = barsAt(input, best, ids);
  if (!bars || bars.n !== 2 * bars.pairs.length || bars.n > 4) return;
  return { ...best, ...bars };
}

function matchOutlets(seed, input, grid, key, cell, source) {
  const ref = seed.outlet,
    hits = [];
  let considered = 0,
    overflow = false;
  rims(input, (rim) => {
    if (overflow) return;
    const { x, y, r } = rim;
    if (Math.abs(r / ref.r - 1) > 0.095 || (source && Math.hypot(x - ref.x, y - ref.y) < r)) return;
    if (hits.some((h) => Math.hypot(h.at[0] - x, h.at[1] - y) < r * 0.55)) return;
    if (++considered > 8000) {
      overflow = true;
      return;
    }
    const ids = [];
    for (let a = Math.floor((x - r * 2.4) / cell); a <= Math.floor((x + r * 2.4) / cell); a++)
      for (let b = Math.floor((y - r * 2.4) / cell); b <= Math.floor((y + r * 2.4) / cell); b++) {
        const bucket = grid.get(key(a, b));
        if (bucket) {
          if (ids.length + bucket.length > 10000) {
            overflow = true;
            return;
          }
          for (const i of bucket) ids.push(i);
        }
      }
    const bars = barsAt(input, rim, ids);
    if (!bars) return;
    const pair = bars.pairs.find((m) => Math.abs(m.span - ref.pairs[0].span) < 0.1);
    if (!pair) return;
    const same =
      bars.boxed === ref.boxed &&
      bars.outerRing === ref.outerRing &&
      bars.n === ref.n &&
      bars.pairs.length === ref.pairs.length &&
      bars.filled === ref.filled &&
      bars.pairs.every((m) => ref.pairs.some((l) => Math.abs(l.span - m.span) < 0.1));
    hits.push({
      at: [x, y],
      score: same ? 1 : 0.8,
      offPen: Math.abs(rim.pen - ref.pen) > 48,
      differentWeight: rim.flag !== ref.flag || pair.flag !== ref.pairs[0].flag,
      shaded: seed.shaded,
      rotation: (((pair.angle - ref.pairs[0].angle) * 180) / Math.PI + 360) % 360,
      mirrored: false,
      scale: r / ref.r,
      method: "device",
      rx: r,
      ry: r,
    });
  });
  return overflow ? null : { hits, considered };
}
