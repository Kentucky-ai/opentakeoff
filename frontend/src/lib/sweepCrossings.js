// Ignore neighboring hatches that cannot reach the box, even across a
// dash gap. Keep one overflow entry so tracing can refuse a partial list.
const maxEdges = 320;
export function addNearbyStroke(near, rx, ry, x, y, u, v, id) {
  if (near.length > maxEdges) return;
  if (
    (Math.abs(x) <= rx * 1.35 && Math.abs(y) <= ry * 1.35) ||
    (Math.abs(u) <= rx * 1.35 && Math.abs(v) <= ry * 1.35)
  )
    near.push({ x, y, u, v, id });
}

// Follow ink from outside the selected area to the other side. Geometry
// is in the symbol's local frame. No assumption about the device class,
// draw order of straight strokes, line weight, or shade of a crossing.
// Returns offsets into the original segment array, never edits the PDF.
export function crossingInk(near, rx, ry) {
  // Limit ambiguous branching and the pair search in dense hatches.
  if (near.length < 3 || near.length > maxEdges) return;
  const outside = (x, y) => Math.max(Math.abs(x) / rx, Math.abs(y) / ry) > 1.1;
  const gap = Math.max(1.5, Math.min(6, Math.max(rx, ry) * 0.18));
  const edges = [];
  for (const { x, y, u, v, id } of near) {
    const length = Math.hypot(u - x, v - y);
    if (length < 0.3) continue;
    const dx = (u - x) / length,
      dy = (v - y) / length;
    edges.push({ x, y, u, v, dx, dy, id }, { x: u, y: v, u: x, v: y, dx: -dx, dy: -dy, id });
  }
  const ignore = new Set();
  // A separate lead can also stop at a connection in the middle of
  // a device. Only peel it off if the plotter drew one unbroken path
  // out of the box and independent symbol ink crosses that connection.
  const reach = Math.min(rx, ry);
  const centerTolerance = Math.max(0.35, reach * 0.05);
  const centers = edges.filter((e) => Math.hypot(e.x, e.y) <= centerTolerance);
  if (centers.length === 1) {
    const start = centers[0];
    const through = edges.some(
      (e) =>
        Math.abs(e.id - start.id) > 4 &&
        Math.abs(e.x * e.dy - e.y * e.dx) < centerTolerance &&
        e.x * e.dx + e.y * e.dy < -reach * 0.65 &&
        e.u * e.dx + e.v * e.dy > reach * 0.65,
    );
    if (through) {
      const path = [start];
      let prev = start;
      while (path.length < 32 && !outside(prev.u, prev.v)) {
        const next = edges.find(
          (e) =>
            Math.abs(e.id - prev.id) === 4 &&
            Math.hypot(prev.u - e.x, prev.v - e.y) < 0.32 &&
            e.dx * prev.dx + e.dy * prev.dy > 0.65 &&
            Math.hypot(e.u, e.v) > Math.hypot(prev.u, prev.v),
        );
        if (!next) break;
        path.push(next);
        prev = next;
      }
      if (path.length >= 2 && outside(prev.u, prev.v)) for (const e of path) ignore.add(e.id);
    }
  }
  let budget = 40000;
  for (const start of edges) {
    if (!outside(start.x, start.y) || outside(start.u, start.v) || ignore.has(start.id)) continue;
    const path = [start];
    let prev = start;
    while (path.length < 96) {
      let next,
        cost = Infinity;
      for (const e of edges) {
        if (--budget < 0) return;
        const x = e.x - prev.u,
          y = e.y - prev.v;
        if (Math.abs(x) > gap || Math.abs(y) > gap || e.id === prev.id) continue;
        const dot = e.dx * prev.dx + e.dy * prev.dy;
        // Allow a bend only for successive joined edges of a plotted
        // curve. Never jump from a wire onto a corner it touches.
        const distance = Math.hypot(x, y);
        if (dot < 0.997) {
          if (dot < 0.82 || Math.abs(e.id - prev.id) !== 4 || distance > 0.32) continue;
        } else if (
          distance > gap ||
          Math.abs(x * prev.dy - y * prev.dx) > 0.58 ||
          x * prev.dx + y * prev.dy < -0.35
        )
          continue;
        if (e.dx * start.dx + e.dy * start.dy < 0.25) continue;
        const penalty = distance + 5 * (1 - dot) + (Math.abs(e.id - prev.id) === 4 ? 0 : 0.08);
        if (penalty < cost && !path.includes(e)) {
          next = e;
          cost = penalty;
        }
      }
      if (!next) break;
      path.push(next);
      if (outside(next.u, next.v)) {
        // Require a genuine traversal. Reject U-turns and incidental
        // corners that only graze the margin of the selection.
        if ((start.x / rx) * (next.u / rx) + (start.y / ry) * (next.v / ry) < -0.12) {
          for (const edge of path) ignore.add(edge.id);
        }
        break;
      }
      prev = next;
    }
  }
  // A wall can line up exactly with one side of a device. Preserve
  // edges with an independent corner at both ends in the same drawing
  // sequence. A continuation alone cannot account for those corners.
  if (!ignore.size) return;
  function corner(edge, x, y) {
    return edges.some(
      (e) =>
        !ignore.has(e.id) &&
        Math.abs(edge.id - e.id) <= 32 &&
        Math.abs(e.dx * edge.dy - e.dy * edge.dx) > 0.2 &&
        Math.hypot(e.x - x, e.y - y) < 0.32,
    );
  }
  for (const e of edges) {
    if (ignore.has(e.id) && corner(e, e.x, e.y) && corner(e, e.u, e.v)) ignore.delete(e.id);
  }
  if (ignore.size) return ignore;
}
