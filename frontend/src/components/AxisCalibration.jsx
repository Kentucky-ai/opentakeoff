import { useState } from "react";
import { axesFromReferences, validateAxes } from "../lib/calibration.js";
import { tx } from "../i18n/index.js";

export default function AxisCalibration({ axes, dims, onSave, disabled, inline = false }) {
  let current = null;
  try { current = validateAxes(axes); } catch { /* Historical unsupported scales remain inspectable. */ }
  const [values, setValues] = useState(() => ({ xSpan: "100", ySpan: "100",
    xLength: current ? String(Number((current.units_per_px_x * dims.w).toPrecision(12))) : "",
    yLength: current ? String(Number((current.units_per_px_y * dims.h).toPrecision(12))) : "" }));
  const [confirmed, setConfirmed] = useState(false);
  const [error, setError] = useState("");
  function save() {
    try {
      onSave(axesFromReferences(Number(values.xLength), Number(values.yLength), Number(values.xSpan) / 100, Number(values.ySpan) / 100, dims));
      setError(""); setConfirmed(false);
    } catch (e) { setError(e.message); }
  }
  return <details style={{ position: "relative" }}><summary>{tx("Horizontal & vertical scales")}</summary>
    <section aria-label={tx("Axis calibration")} style={inline ? { padding: "4px 2px 10px", fontSize: 12.5, lineHeight: 1.45 } : { position: "absolute", zIndex: 20, top: "100%", right: 0, width: 420, maxHeight: "65vh", overflow: "auto", background: "var(--paper-bright)", border: "1px solid var(--rule)", padding: 14 }}>
      <p>{tx("Use separate horizontal and vertical references when a straight drawing was stretched differently in each direction. References must follow the displayed sheet’s horizontal and vertical axes.")}</p>
      <p>{tx("This method does not correct skew or perspective. Curves, stairs, cutouts, assisted Drywall, Flooring layouts and whole-sheet tracing remain unavailable. Remove regional scales before applying this method.")}</p>
      {axes && !current && <p role="status">{tx("Saved axis metadata needs review before replacing it with this method.")}</p>}
      {[["xSpan", "Horizontal reference span (% of sheet width)"], ["xLength", "Known horizontal length (ft)"],
        ["ySpan", "Vertical reference span (% of sheet height)"], ["yLength", "Known vertical length (ft)"]].map(([key, label]) => <label key={key} style={{ display: "block", marginBottom: 8 }}>{label}
          <input aria-label={tx("Axis {{label}}", { label })} type="number" min="0" max={key.endsWith("Span") ? 100 : undefined} step="any" value={values[key]}
            onChange={e => { setValues(v => ({ ...v, [key]: e.target.value })); setConfirmed(false); }} />
        </label>)}
      <p><label><input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} />{" "}{tx("I checked both references against the drawing.")}</label></p>
      <button type="button" disabled={!confirmed || disabled} onClick={save}>{tx("Apply axis scales")}</button>
      {axes && <button type="button" disabled={!confirmed || disabled} onClick={() => onSave(null)}>{tx("Remove axis scales and use sheet scale")}</button>}
      {disabled && <p role="status">{tx("Axis editing is unavailable for this sheet or seat.")}</p>}
      {error && <p role="alert">{error}</p>}
    </section>
  </details>;
}
