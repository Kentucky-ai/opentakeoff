// Viewport culling for the canvas's shape overlay (TakeoffCanvas). Render only the shapes whose box meets the visible
// part of the sheet plus a margin. Pure geometry: hit-testing, snapping, the marquee, select-all, exports and quantities
// read the shape DATA and never the painted elements, so what is painted does not change them.

export const CULL_MIN_SHAPES = 1500;   // below this a full paint is cheap: nothing is culled
export const CULL_MARGIN = 0.35;       // the window is the viewport plus 35% of its size on every side

// The visible rectangle in stage coordinates, grown by the margin: [x0, y0, x1, y1]. The stage is drawn with
// `translate(tf.x, tf.y) scale(tf.scale)`, so a screen point p is the stage point (p - t) / scale.
export function cullWindow(tf, width, height, margin = CULL_MARGIN) {
  if (!tf || !(tf.scale > 0) || !(width > 0) || !(height > 0)) return null;
  const x0 = -tf.x / tf.scale, y0 = -tf.y / tf.scale;
  const w = width / tf.scale, h = height / tf.scale;
  return [x0 - w * margin, y0 - h * margin, x0 + w * (1 + margin), y0 + h * (1 + margin)];
}

// The visible rectangle itself (no margin), to ask "has the view left the painted window?"
export function visibleRect(tf, width, height) {
  return cullWindow(tf, width, height, 0);
}

export function rectInside(inner, outer) {
  return !!inner && !!outer && inner[0] >= outer[0] && inner[1] >= outer[1] && inner[2] <= outer[2] && inner[3] <= outer[3];
}

// A shape's box in stage coordinates: its normalised vertices times the panel's image size, plus the panel's x offset.
// A shape with no usable vertices has no box (null) and is always painted, as it was.
export function shapeBox(shape, imgW, imgH, xOffset = 0) {
  const v = shape?.verts_norm;
  if (!Array.isArray(v) || !v.length) return null;
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const p of v) {
    const x = p?.[0], y = p?.[1];
    if (!Number.isFinite(x) || !Number.isFinite(y)) return null;
    if (x < x0) x0 = x; if (x > x1) x1 = x;
    if (y < y0) y0 = y; if (y > y1) y1 = y;
  }
  return [x0 * imgW + xOffset, y0 * imgH, x1 * imgW + xOffset, y1 * imgH];
}

// Keep the shapes to paint. `always(shape)` marks the ones painted wherever they are (selected, hovered). A box that
// meets the window is kept; so is any shape without a box. `pad` widens each box (stroke width, count marker, badge)
// in stage units so an edge-straddling stroke is never clipped by the cull.
export function cullShapes(shapes, win, imgW, imgH, xOffset, always, pad = 0) {
  if (!win || shapes.length < CULL_MIN_SHAPES) return shapes;
  const out = [];
  for (const s of shapes) {
    if (always && always(s)) { out.push(s); continue; }
    const b = shapeBox(s, imgW, imgH, xOffset);
    if (!b || (b[2] + pad >= win[0] && b[0] - pad <= win[2] && b[3] + pad >= win[1] && b[1] - pad <= win[3])) out.push(s);
  }
  return out;
}
