// The canvas's Zoom in / Zoom out buttons at the zoom limits: a press that would not change the zoom is not offered.
// Pure: scripts/test_zoom_limits.mjs.

const EPS = 1e-6;

/** → {canIn, canOut} for a view at `scale` between `min` and `max` (both true while there is no scale yet). */
export function zoomLimits(scale, min, max) {
  if (!(scale > 0)) return { canIn: true, canOut: true };
  return { canIn: scale < max * (1 - EPS), canOut: scale > min * (1 + EPS) };
}
