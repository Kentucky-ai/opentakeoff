// A canvas note as a readable callout (Michael 2026-11-21: agent notes drew as one huge unwrapped orange line across the
// drawing). wrapNote breaks the text into at most `maxLines` lines of about `width` characters, the last one ending in
// "…" when the note is longer; the full text stays on hover (<title>) and in the side panel.
export const NOTE_WIDTH_CH = 40;
export const NOTE_MAX_LINES = 4;

export function wrapNote(text, width = NOTE_WIDTH_CH, maxLines = NOTE_MAX_LINES) {
  const words = String(text ?? "").replace(/\s+/g, " ").trim().split(" ").filter(Boolean);
  const lines = [];
  let cur = "";
  for (let w of words) {
    while (w.length > width) {                 // a single long token (a URL, a code) is cut, never overflows the box
      if (cur) { lines.push(cur); cur = ""; }
      lines.push(w.slice(0, width)); w = w.slice(width);
    }
    if (!cur) cur = w;
    else if (cur.length + 1 + w.length <= width) cur += " " + w;
    else { lines.push(cur); cur = w; }
  }
  if (cur) lines.push(cur);
  const truncated = lines.length > maxLines;
  const out = lines.slice(0, maxLines);
  if (truncated) {
    const last = out[maxLines - 1];
    out[maxLines - 1] = (last.length >= width ? last.slice(0, width - 1) : last).replace(/\s+$/, "") + "…";
  }
  return { lines: out, truncated };
}

/** Where the box goes, in screen px relative to the anchor: up and to the right, clear of the anchor itself. */
export function calloutBox(lines, { fontPx = 12, padPx = 6, offsetPx = 18 } = {}) {
  const charPx = fontPx * 0.58;
  const w = Math.max(...lines.map((l) => l.length), 1) * charPx + padPx * 2;
  const h = lines.length * fontPx * 1.3 + padPx * 2;
  return { dx: offsetPx, dy: -offsetPx - h, w, h, lineH: fontPx * 1.3, padPx, fontPx };
}
