// SHOULD THIS BE ON THE SHARED PATH? Yes: the tag index (sheetgraph.ts L4) and the plan count read a tag's drafted
// multiplier with this one function. Its own module so a graph builder imports nothing else of the reconcile: the
// graph cache hashes what the builders import (mcp/scripts/sheetGraphCache.mjs), and the reconcile and compile
// change far more often than a graph does.

/**
 * Read an explicit drafting multiplier attached to one tag callout. Both
 * `TYP 8` and a parenthesized quantity inside the reconstructed tag bbox are
 * authored quantity evidence; unrelated numbered notes are ignored.
 */
export function scheduleCountMultiplier(spans, tagBox) {
  const [x0, y0, x1, y1] = tagBox;
  const tagCx = (x0 + x1) / 2;
  const tagH = Math.max(1, y1 - y0);
  for (const span of spans) {
    const match = String(span.str || "").trim().match(/^\((\d{1,3})\)(?:\s|$)/);
    if (!match) continue;
    const count = Number(match[1]);
    if (!Number.isInteger(count) || count < 2 || count > 100) continue;
    const verticalOverlap = Math.min(y1, span.y1) - Math.max(y0, span.y0);
    const horizontalOverlap = Math.min(x1, span.x1) - Math.max(x0, span.x0);
    if (verticalOverlap >= Math.min(tagH, Math.max(1, span.y1 - span.y0)) * 0.7
      && horizontalOverlap > 0) return count;
  }
  for (const span of spans) {
    const match = String(span.str || "").trim().match(/^TYP(?:ICAL)?\.?\s*(?:X\s*)?(\d{1,3})$/i);
    if (!match) continue;
    const count = Number(match[1]);
    if (!Number.isInteger(count) || count < 2 || count > 100) continue;
    const spanCx = (span.x0 + span.x1) / 2;
    const spanH = Math.max(1, span.y1 - span.y0);
    const verticalGap = Math.max(0, span.y0 - y1, y0 - span.y1);
    const horizontalOverlap = Math.min(x1, span.x1) - Math.max(x0, span.x0);
    const aligned = horizontalOverlap >= 0
      || Math.abs(spanCx - tagCx) <= Math.max(x1 - x0, span.x1 - span.x0) * 0.75;
    if (aligned && verticalGap <= Math.max(tagH, spanH) * 1.5) return count;
  }
  return 1;
}
