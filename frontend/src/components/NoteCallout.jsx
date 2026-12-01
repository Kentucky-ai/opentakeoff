// A note on the canvas: a boxed, wrapped callout beside its anchor with a leader line (lib/noteCallout.js). Sizes are in
// SCREEN pixels (divided by the zoom `z`), so a note never grows with the sheet; the anchor stays uncovered.
import { wrapNote, calloutBox } from "../lib/noteCallout.js";

export default function NoteCallout({ x, y, z, text, detail = "", ink, dark, prefix = "", fontPx = 12 }) {
  const shown = `${prefix}${text || ""}`;
  const full = detail ? `${prefix}${detail}` : shown;   // hover shows the whole note
  const { lines } = wrapNote(shown);
  if (!lines.length) return null;
  const b = calloutBox(lines, { fontPx });
  const bx = x + b.dx / z, by = y + b.dy / z;
  return (
    <g data-note-callout="" style={{ pointerEvents: "visiblePainted" }}>
      <title>{full}</title>
      <line x1={x} y1={y} x2={bx} y2={by + b.h / z} stroke={ink} strokeWidth={1.25 / z} />
      <rect x={bx} y={by} width={b.w / z} height={b.h / z} rx={3 / z}
        style={{ fill: "var(--surface, " + (dark ? "#15191a" : "#ffffff") + ")" }} fillOpacity={0.96} stroke={ink} strokeWidth={1 / z} />
      <text fontSize={b.fontPx / z} fontWeight="600" style={{ fill: "var(--ink, " + (dark ? "#eef0ee" : "#0e1a2e") + ")" }}>
        {lines.map((l, i) => <tspan key={i} x={bx + b.padPx / z} y={by + (b.padPx + b.fontPx + i * b.lineH) / z}>{l}</tspan>)}
      </text>
    </g>
  );
}
