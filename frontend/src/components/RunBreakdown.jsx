import React, { useMemo } from "react";
import { runSizeWords, fittingWords, runBreakdown } from "../lib/runSizes.js";
import { tx } from "../i18n/index.js";
import { lenVal, lenUnit } from "../lib/units.js";

// A linear condition's runs by system and size as the tracer read them off the drawing (Point at a run, Pick a run,
// lines drawn along a run), their fittings, and the length drawn where no run is. Nothing when none came from a run.
export default function RunBreakdown({ shapes, condId, style, units = "imperial" }) {
  const bd = useMemo(() => runBreakdown(shapes, condId), [shapes, condId]);
  if (!bd) return null;
  const fits = fittingWords(bd.fittings);
  const len = (lf) => `${+lenVal(lf, units).toFixed(1)} ${lenUnit(units)}`;
  return (
    <div data-run-breakdown style={{ padding: "6px 8px", border: "1px solid var(--ink-faint)", fontSize: 12, ...style }}>
      <div style={{ color: "var(--ink-muted)", marginBottom: 2 }}>{tx("Runs by size")}</div>
      {bd.rows.map((r) => (
        <div key={`${r.system}|${r.size}`} style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
          <span>{[r.system, runSizeWords(r.size)].filter(Boolean).join(" ")}{r.runs > 1 ? " " + tx("({{runs}} runs)", { runs: r.runs }) : ""}</span>
          <strong>{len(r.lf)}</strong>
        </div>
      ))}
      {bd.other > 0 && (
        <div data-run-breakdown-other style={{ display: "flex", justifyContent: "space-between", gap: 8, color: "var(--ink-muted)" }}
          title={tx("Lines of this condition drawn where the sheet draws no run, so no system or size was read")}>
          <span>{tx("Not on a drawn run")}</span><strong>{len(bd.other)}</strong>
        </div>
      )}
      {fits && <div style={{ marginTop: 2 }}>{tx("Fittings:")}{" "}<strong>{fits}</strong></div>}
    </div>
  );
}
