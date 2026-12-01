// A to-scale diagram of one roll with every cut NESTED on it, drawn VERTICALLY —
// the roll stands top→bottom (Y = length down the roll, X = width across it). Each
// cut is filled with its CONDITION's color + hatch pattern (matching how the
// condition reads elsewhere) and its length is called out in the margin beside it.
// When `editable`, dragging a cut REORDERS it on the roll: the drag previews against
// local state (smooth), and on release the new sequence is committed via onReorder —
// the caller re-packs cleanly (no overlaps) and re-figures. Shared res + commercial.
import { useState } from "react";
import { HatchPattern, NO_FILL } from "../../../components/hatches.jsx";
import { ftIn } from "../../../lib/units.js";
import { tx } from "../../../i18n/index.js";
import { Tx } from "../../../i18n/Tx.jsx";

const PXFT = 15;

// layouts: [{ key, rollWidthFt, orderFt, color, fill, hatch, columnFt?,
//   cuts:[{ id, srcId, num, laneIndex, laneCount, cutX, cutY, lenFt, widthFt, centered? }] }]
// columnFt > 0 (centered runs): the roll's repeat columns are drawn as dashed lines down
// the roll, and each centered field run carries its pattern centre line.
// onReorder(orderedCuts): commit a new cut sequence for THIS diagram's layout.
export default function RollDiagram({ layouts, editable = false, onReorder }) {
  const [drag, setDrag] = useState(null); // { key, cutId, cutX, cutY } — live preview
  if (!layouts || !layouts.length) return null;

  // Drag to reorder: the cut follows the pointer (down the roll = order) against
  // local state only. On release we re-sort the cuts by their effective position
  // (dragged cut uses its live spot) and hand that sequence to onReorder, which
  // repacks — so cuts never overlap and numbering follows the new order.
  const startDrag = (e, layout, cut) => {
    if (!editable || !onReorder) return;
    e.stopPropagation(); e.preventDefault();
    const startX = e.clientX, startY = e.clientY;
    const startCutX = cut.cutX || 0, startCutY = cut.cutY || 0;
    const rollLen = Math.max(layout.orderFt, 1);
    let live = { cutX: startCutX, cutY: startCutY };
    const move = (ev) => {
      const cx = Math.max(0, Math.min(rollLen, startCutX + (ev.clientY - startY) / PXFT));
      const cy = Math.max(0, Math.min(layout.rollWidthFt, startCutY + (ev.clientX - startX) / PXFT));
      live = { cutX: cx, cutY: cy };
      setDrag({ key: layout.key, cutId: cut.id, cutX: cx, cutY: cy });
    };
    const up = () => {
      window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up);
      const eff = (c) => (c.id === cut.id ? live : { cutX: c.cutX || 0, cutY: c.cutY || 0 });
      const ordered = layout.cuts.slice().sort((a, b) => {
        const A = eff(a), B = eff(b);
        if (Math.abs(A.cutX - B.cutX) > 1e-6) return A.cutX - B.cutX;
        return A.cutY - B.cutY;
      });
      onReorder(ordered);
      setDrag(null);
    };
    window.addEventListener("pointermove", move); window.addEventListener("pointerup", up);
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14, padding: 8, alignItems: "flex-start" }}>
      {layouts.map((l) => {
        const rollLen = Math.max(l.orderFt, 1);
        const bandRight = 10 + l.rollWidthFt * PXFT;
        const labelX = bandRight + 8;
        const W = bandRight + 74;
        const H = rollLen * PXFT + 20;
        const patId = `rollpat-${String(l.key).replace(/[^a-zA-Z0-9_-]/g, "-")}`;
        const baseFill = l.fill && l.fill !== NO_FILL ? l.fill : l.color;
        const hatchOn = l.hatch && l.hatch !== "solid";
        return (
          <svg key={l.key} width={W} height={H} style={{ display: "block", border: "1px solid var(--ink-faint)", background: "#efe9dc", touchAction: editable ? "none" : undefined }}>
            {hatchOn && <defs><HatchPattern id={patId} type={l.hatch} line={l.color} fill={NO_FILL} /></defs>}
            {/* the physical roll — full width across, order length down */}
            <rect x={10} y={10} width={l.rollWidthFt * PXFT} height={rollLen * PXFT} fill="#e4ded0" stroke="rgba(14,26,46,0.45)" />
            {/* roll boundaries: when a max roll length is set, dashed lines mark where
                one roll ends and the next begins (cuts pack across multiple rolls) */}
            {l.rollLengthFt > 0 && Array.from({ length: Math.max(0, Math.ceil(rollLen / l.rollLengthFt - 1e-6) - 1) }, (_, k) => {
              const yb = 10 + (k + 1) * l.rollLengthFt * PXFT;
              return <g key={`rb${k}`} style={{ pointerEvents: "none" }}>
                <line x1={10} y1={yb} x2={bandRight} y2={yb} stroke="#1b2a41" strokeWidth={1.2} strokeDasharray="5 3" />
                <text x={13} y={yb + 10} fill="#1b2a41" fontSize={8.5} fontWeight="700">{tx("roll")}{" "}{k + 2}</text>
              </g>;
            })}
            {/* repeat columns (centered runs): where a field run's pattern edges fall */}
            {l.columnFt > 0 && Array.from({ length: Math.max(0, Math.round(l.rollWidthFt / l.columnFt) - 1) }, (_, k) => {
              const xc = 10 + (k + 1) * l.columnFt * PXFT;
              return <line key={`col${k}`} x1={xc} y1={10} x2={xc} y2={10 + rollLen * PXFT} stroke="#1b2a41" strokeOpacity={0.55} strokeWidth={1} strokeDasharray="2 3" style={{ pointerEvents: "none" }} />;
            })}
            {l.cuts.map((c) => {
              const dragging = drag && drag.key === l.key && drag.cutId === c.id;
              const cxF = dragging ? drag.cutX : (c.cutX || 0); // along roll length
              const cyF = dragging ? drag.cutY : (c.cutY || 0); // across roll width
              const x = 10 + cyF * PXFT;
              const y = 10 + cxF * PXFT;
              const w = Math.max(0, c.widthFt) * PXFT;  // cut width (across)
              const h = Math.max(0, c.lenFt) * PXFT;    // cut length (down)
              const showNum = c.num != null && w > 15 && h > 15;
              const cy = y + h / 2;
              const stroke = c.overRoll ? "#b03a26" : l.color; // flag cuts longer than a whole roll
              return (
                <g key={c.id} opacity={dragging ? 0.85 : 1}>
                  <rect x={x} y={y} width={w} height={h} fill={baseFill} fillOpacity={0.5} stroke={stroke} strokeWidth={c.overRoll ? 2.5 : dragging ? 2 : 1.2}
                    onPointerDown={editable ? (e) => startDrag(e, l, c) : undefined}
                    style={{ cursor: editable ? "grab" : "default" }}>
                    {c.overRoll && <title><Tx k={"This cut is longer than one roll (<0/>) — it needs a cross-seam."} c={[ftIn(c.lenFt)]} /></title>}
                  </rect>
                  {hatchOn && <rect x={x} y={y} width={w} height={h} fill={`url(#${patId})`} style={{ pointerEvents: "none" }} />}
                  {c.centered === "field" && <line x1={x + w / 2} y1={y} x2={x + w / 2} y2={y + h} stroke={stroke} strokeWidth={1} strokeDasharray="6 3" style={{ pointerEvents: "none" }} />}
                  {showNum && <circle cx={x + 9} cy={y + 9} r={7} fill="#1b2a41" stroke="#fff" strokeWidth={1} style={{ pointerEvents: "none" }} />}
                  {showNum && <text x={x + 9} y={y + 9} fill="#fff" fontSize={9} fontWeight="700" textAnchor="middle" dominantBaseline="central" style={{ pointerEvents: "none" }}>{c.num}</text>}
                  {/* cut LENGTH beside the roll, tied to the cut with a leader line */}
                  {!dragging && <line x1={x + w} y1={cy} x2={labelX - 3} y2={cy} stroke="rgba(14,26,46,0.35)" strokeWidth={1} style={{ pointerEvents: "none" }} />}
                  {!dragging && <text x={labelX} y={cy} fill="#1a1a1a" fontSize={10} fontWeight="600" textAnchor="start" dominantBaseline="central" style={{ pointerEvents: "none" }}>{ftIn(c.lenFt)}</text>}
                </g>
              );
            })}
          </svg>
        );
      })}
    </div>
  );
}
