// Right-docked roll-layout pop-up (shared by residential + commercial): per roll,
// the to-scale RollDiagram (cuts nested on the roll) plus a numbered list of every
// cut's dimensions. layouts item shape:
//   { key, title, subtitle, rollWidthFt, orderFt, color, hatch,
//     cuts:[{ id, srcId, num, label, laneIndex, laneCount, cutX, cutY,
//             lenFt, widthFt, trueLenFt, trueWidthFt, patternExtraFt, patternOffset,
//             centered ("field" | "accent" | null), band, bandLane, bandLanes }], columnFt?,
//     pattern?: { repeatLengthIn, match, scope, orderFt, plainOrderFt, extraFt }, warnings?: [{code,message}],
//     net?: { qty, orderQty, unit } — the plan's order vs the net the rooms cover, in the sell unit }
import { useState } from "react";
import RollDiagram from "./RollDiagram.jsx";
import { ftIn } from "../../../lib/units.js";
import { fractionLabel } from "../lib/rollgoods.js";
import { tx, appLocale } from "../../../i18n/index.js";
import { Tx } from "../../../i18n/Tx.jsx";

const fmtQty = (v) => (Number(v) || 0).toLocaleString(appLocale(), { maximumFractionDigits: 1, minimumFractionDigits: 1 });

// onReorder(layoutKey, orderedCuts) — when provided, a "Rearrange" toggle lets the
// estimator change the ORDER of cuts on the roll (drag on the diagram, or ▲▼ in the
// list). The caller re-packs cleanly and re-figures. onReset(layoutKey) clears a
// roll's manual order back to the automatic nesting.
export default function RollPanel({ layouts, onClose, onReorder, onReset }) {
  const list = layouts || [];
  const [edit, setEdit] = useState(false);
  const editable = edit && !!onReorder;
  return (
    <div style={{ position: "fixed", top: 0, right: 0, bottom: 0, width: 380, maxWidth: "92vw", zIndex: 400, background: "var(--paper-bright)", borderLeft: "1px solid var(--ink-faint)", boxShadow: "-6px 0 28px rgba(0,0,0,.20)", display: "flex", flexDirection: "column" }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "12px 14px", borderBottom: "1px solid var(--ink-faint)", flexShrink: 0 }}>
        <div className="t-label">{tx("Roll layout")}</div>
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          {onReorder && <button onClick={() => setEdit((v) => !v)} title={tx("Reorder cuts on the roll — drag on the diagram or use ▲▼ in the list. Footage & numbering re-figure on release.")}
            style={{ height: 28, padding: "0 10px", border: `1px solid ${edit ? "var(--cobalt)" : "var(--ink-faint)"}`, background: edit ? "var(--cobalt)" : "transparent", color: edit ? "#fff" : "var(--ink)", cursor: "pointer", fontSize: 12 }}>{tx("Reorder")}</button>}
          <button onClick={onClose} title={tx("Close")}
            style={{ width: 28, height: 28, border: "1px solid var(--ink-faint)", background: "transparent", color: "var(--ink)", cursor: "pointer", fontSize: 14, lineHeight: 1 }}>✕</button>
        </div>
      </div>
      <div style={{ flex: 1, overflowY: "auto", padding: 12 }}>
        {editable && <p style={{ color: "var(--cobalt)", fontSize: 11.5, margin: "0 0 10px" }}>{tx("Drag a cut up/down the roll to change its order, or use ▲▼. The roll re-packs and re-numbers on release.")}</p>}
        {!list.length && <p style={{ color: "var(--ink-soft)", fontSize: 13 }}>{tx("No roll goods figured yet — assign a carpet, sheet-vinyl, or rubber condition to a room/area.")}</p>}
        {list.map((l) => {
          const cuts = l.cuts.slice().sort((a, b) => (a.num || 0) - (b.num || 0));
          // Reorder = move a cut to a new index in the sequence, then commit the
          // whole ordered list; the caller repacks so nothing overlaps.
          const move = (i, j) => {
            if (j < 0 || j >= cuts.length) return;
            const arr = cuts.slice();
            const [x] = arr.splice(i, 1); arr.splice(j, 0, x);
            onReorder(l.key, arr);
          };
          return (
            <div key={l.key} style={{ marginBottom: 16, border: "1px solid var(--ink-faint)", background: "var(--paper-cream)", padding: 10 }}>
              <div style={{ display: "flex", alignItems: "baseline", justifyContent: "space-between", gap: 8 }}>
                <div style={{ fontWeight: 700, fontSize: 13.5 }}>{l.title}</div>
                {editable && onReset && <button onClick={() => onReset(l.key, l.cuts.map((c) => c.srcId))} title={tx("Reset this roll to the automatic nesting")}
                  style={{ fontSize: 11, border: "1px solid var(--ink-faint)", background: "transparent", color: "var(--ink-soft)", cursor: "pointer", padding: "1px 7px" }}>{tx("Reset")}</button>}
              </div>
              {l.subtitle && <div style={{ fontFamily: "var(--f-mono)", fontSize: 10, color: "var(--ink-muted)", marginTop: 2 }}>{l.subtitle}</div>}
              <div style={{ fontWeight: 700, fontSize: 13, margin: "5px 0 8px" }}><Tx k={"order <0/> ft · <1/> cut"} c={[Math.ceil(l.orderFt), cuts.length]} />{cuts.length === 1 ? "" : "s"}{l.rollLengthFt > 0 && l.rollCount ? " " + tx("· {{rollCount}} roll{{v1}} @ {{rollLengthFt}} ft", { rollCount: l.rollCount, v1: l.rollCount === 1 ? "" : "s", rollLengthFt: l.rollLengthFt }) : ""}</div>
              {l.net && l.net.qty > 0 && (
                <div data-roll-plan-net style={{ fontSize: 11.5, marginBottom: 6 }}
                  title={tx("What the estimate's finish line prices: the cut plan's order, with the net the rooms cover alongside. Attic stock is figured on the net.")}>
                  <Tx k={"order <0/> · net"} c={[<b>{fmtQty(l.net.orderQty)} {String(l.net.unit).toUpperCase()}</b>]} />{" "} {fmtQty(l.net.qty)} {String(l.net.unit).toUpperCase()} (+{(((l.net.orderQty / l.net.qty) - 1) * 100).toFixed(1)}%)
                </div>
              )}
              {l.pattern && <div style={{ fontSize: 11.5, marginBottom: 6 }}><Tx k={"pattern match adds <0><1/> ft</0> over plain goods (<2/> ft) — <3/> cut to whole <4/>″ repeats"} c={[<b />, l.pattern.extraFt.toFixed(1), l.pattern.plainOrderFt.toFixed(1), l.pattern.scope === "seamed" ? tx("drops that seam together") : l.pattern.scope === "centered" ? tx("drops that seam together and runs that butt end to end") : tx("every drop"), l.pattern.repeatLengthIn]} />{l.pattern.match === "half_drop" ? tx(", alternate drops offset half a repeat")
                : l.pattern.match === "drop" ? tx(", each drop offset a further {{fractionLabel}} repeat (progressive drop)", { fractionLabel: fractionLabel(l.pattern.dropFraction) })
                : l.pattern.match === "stagger" ? tx(", alternate drops offset {{fractionLabel}} repeat (stagger — every other drop back in line)", { fractionLabel: fractionLabel(l.pattern.dropFraction) }) : ""}</div>}
              {cuts.some((c) => c.centered) && (() => {
                const field = cuts.filter((c) => c.centered === "field").length, accent = cuts.filter((c) => c.centered === "accent").length;
                const across = l.columnFt > 0 ? Math.round(l.rollWidthFt / l.columnFt) : 0;
                return <div data-roll-centered style={{ fontSize: 11.5, marginBottom: 6 }}
                  title={tx("Centered runs: each field run is one width-repeat column of the roll, centered on its run with no side trim; the dashed lines are the column edges. Accent bands pack across the width.")}>
                  {tx("centered runs:")}{field ? <> <Tx k={"<0><1/> field run<2/></0> on <3/> repeat columns (<4/> per width)"} c={[<b />, field, field === 1 ? "" : "s", ftIn(l.columnFt), across]} /></> : null}{field && accent ? " ·" : ""}{accent ? <> <Tx k={"<0><1/> accent band<2/></0> packed across the width"} c={[<b />, accent, accent === 1 ? "" : "s"]} /></> : null}
                </div>;
              })()}
              {(l.warnings || []).map((w) => <div key={w.code} style={{ color: "#b03a26", fontSize: 11, marginBottom: 6 }}>⚠ {w.message}</div>)}
              {(l.flags || []).map((f) => <div key={f.code} data-roll-flag={f.code} style={{ color: "#9a5b00", fontSize: 11, marginBottom: 6 }}>⚑ {f.message}</div>)}
              {cuts.some((c) => c.overRoll) && <div style={{ color: "#b03a26", fontSize: 11, marginBottom: 6 }}>{tx("⚠ a cut is longer than one roll — it needs a cross-seam.")}</div>}
              <div style={{ overflowX: "auto", border: "1px solid var(--ink-faint)", background: "#efe9dc" }}>
                <RollDiagram layouts={[l]} editable={editable} onReorder={onReorder ? (ordered) => onReorder(l.key, ordered) : undefined} />
              </div>
              <div style={{ marginTop: 8, display: "flex", flexDirection: "column", gap: 4 }}>
                {cuts.map((c, i) => (
                  <div key={c.id} style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12, borderBottom: "1px solid var(--ink-faint)", paddingBottom: 3 }}>
                    <span style={{ display: "inline-flex", alignItems: "center", justifyContent: "center", minWidth: 18, height: 18, borderRadius: "50%", background: "#1b2a41", color: "#fff", fontSize: 10, fontWeight: 700, flexShrink: 0 }}>{c.num}</span>
                    <span style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{c.label || "cut"}{c.band != null
                        ? " " + tx("· band {{v1}}{{v2}}", { v1: c.band + 1, v2: c.bandLanes > 1 ? " " + tx("lane {{v1}}/{{bandLanes}}", { v1: c.bandLane + 1, bandLanes: c.bandLanes }) : "" })
                        : c.laneCount > 1 ? " " + tx("· lane {{v1}}/{{laneCount}}", { v1: c.laneIndex + 1, laneCount: c.laneCount }) : ""}{c.centered === "field" ? " " + tx("· centered run") : c.centered === "accent" ? " " + tx("· accent band") : ""}</div>
                      <div style={{ color: "var(--ink-muted)", fontFamily: "var(--f-mono)", fontSize: 10.5 }}>
                        {tx("cut")}{" "}{ftIn(c.lenFt)} × {ftIn(c.widthFt)}{c.trueLenFt != null ? " " + tx("· room {{ftIn}}{{v1}}", { ftIn: ftIn(c.trueLenFt), v1: c.trueWidthFt != null ? " × " + ftIn(c.trueWidthFt) : "" }) : ""}{c.patternExtraFt > 0 ? " " + tx("· +{{ftIn}} pattern{{v1}}", { ftIn: ftIn(c.patternExtraFt), v1: c.patternOffset ? (c.patternOffsetFrac ? " " + tx("(offset {{fractionLabel}})", { fractionLabel: fractionLabel(c.patternOffsetFrac) }) : " " + tx("(half-drop)")) : "" }) : ""}
                      </div>
                    </span>
                    {editable && (
                      <span style={{ display: "flex", flexDirection: "column", gap: 1, flexShrink: 0 }}>
                        <button onClick={() => move(i, i - 1)} disabled={i === 0} title={tx("Move earlier on the roll")}
                          style={{ width: 22, height: 15, lineHeight: 1, padding: 0, border: "1px solid var(--ink-faint)", background: i === 0 ? "transparent" : "var(--paper-bright)", color: "var(--ink)", cursor: i === 0 ? "default" : "pointer", opacity: i === 0 ? 0.35 : 1, fontSize: 9 }}>▲</button>
                        <button onClick={() => move(i, i + 1)} disabled={i === cuts.length - 1} title={tx("Move later on the roll")}
                          style={{ width: 22, height: 15, lineHeight: 1, padding: 0, border: "1px solid var(--ink-faint)", background: i === cuts.length - 1 ? "transparent" : "var(--paper-bright)", color: "var(--ink)", cursor: i === cuts.length - 1 ? "default" : "pointer", opacity: i === cuts.length - 1 ? 0.35 : 1, fontSize: 9 }}>▼</button>
                      </span>
                    )}
                  </div>
                ))}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
