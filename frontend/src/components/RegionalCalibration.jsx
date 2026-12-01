import { useState } from "react";
import { regionFromReference, validateRegions, REGION_SCHEMA } from "../lib/calibration.js";
import { tx } from "../i18n/index.js";
const inputNumber = value => String(Number(value.toPrecision(12)));
const FT_PER_M = 1 / 0.3048;

// The list of a sheet's viewport (regional) scales, for review, fine-tuning and removal. New viewports are drawn on
// the sheet (Scale → Viewport scale, UI rewrite 2026-10-30, audit #49); the numbers here are the same boxes, and the
// known width follows the project's units (it was "(ft)" even on a metric job).
export default function RegionalCalibration({ regions, dims, onSave, disabled, inline = false, units = "imperial" }) {
  const metric = units === "metric";
  const toShown = (ft) => (metric ? ft / FT_PER_M : ft), toFeet = (v) => (metric ? v * FT_PER_M : v);
  const supported = Array.isArray(regions) && regions.every(row => row.schema_version === REGION_SCHEMA);
  const [rows, setRows] = useState(() => supported ? regions.map(row => ({ id: row.id,
    bounds: row.bounds_norm.map(v => inputNumber(v * 100)), width: inputNumber(toShown(row.units_per_px * (row.bounds_norm[2] - row.bounds_norm[0]) * dims.w)) })) : []);
  const [confirmed, setConfirmed] = useState(false);
  const [error, setError] = useState("");
  const edit = (index, update) => { setRows(current => current.map((row, n) => n === index ? { ...row, ...update } : row)); setConfirmed(false); };
  function save() {
    try {
      if (rows.some(row => row.bounds.some(value => !String(value).trim()))) throw Error(tx("Enter all four region boundaries explicitly."));
      const next = rows.map(row => regionFromReference(row.id, row.bounds.map(v => Number(v) / 100), toFeet(Number(row.width)), dims));
      if (next.length) validateRegions(next);
      onSave(next); setError(""); setConfirmed(false);
    } catch (e) { setError(e.message); }
  }
  const unit = metric ? "m" : "ft";
  return <details open={inline || undefined} style={{ position: "relative" }}>
    <summary>{tx("Viewport scales on this sheet")}</summary>
    <section aria-label={tx("Viewport scales")} style={inline ? { padding: "4px 2px 10px", fontSize: "var(--fs-s)", lineHeight: 1.45 } : { position: "absolute", zIndex: 20, top: "100%", right: 0, width: 420, maxHeight: "65vh", overflow: "auto", background: "var(--paper-bright)", border: "1px solid var(--rule)", padding: 14 }}>
      <p>{tx("Each viewport is a box on the sheet with its own scale; straight takeoffs fully inside it use that scale. Draw new ones with Scale → Viewport scale; fine-tune or remove them here.")}</p>
      <p>{tx("Takeoffs that cross a box edge need splitting and review. Whole-sheet tracing, Flooring layouts, curves and axes stay unavailable on a sheet with viewports.")}</p>
      {!supported && regions?.length > 0 && <p role="status">{tx("Saved regional metadata needs review before replacing it with this method.")}</p>}
      {rows.map((row, index) => <fieldset key={index} style={{ marginBottom: 8 }}>
        <legend>{tx("Viewport")}{" "}{index + 1}</legend>
        <label>{tx("Name")}{" "}<input aria-label={tx("Viewport {{v1}} name", { v1: index + 1 })} value={row.id} onChange={e => edit(index, { id: e.target.value })} /></label>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 6 }}>{["Left", "Top", "Right", "Bottom"].map((edge, n) => <label key={edge}>{edge}{" "}{tx("edge (% of sheet)")}
          <input aria-label={tx("Viewport {{v1}} {{edge2}} edge", { v1: index + 1, edge2: edge.toLowerCase() })} type="number" min="0" max="100" step="any" value={row.bounds[n]} onChange={e => edit(index, { bounds: row.bounds.map((v, k) => k === n ? e.target.value : v) })} />
        </label>)}</div>
        <label>{tx("Known width across the box (")}{unit}) <input aria-label={tx("Viewport {{v1}} known width in {{v2}}", { v1: index + 1, v2: metric ? tx("meters") : tx("feet") })} type="number" min="0" step="any" value={row.width} onChange={e => edit(index, { width: e.target.value })} /></label>
        <button type="button" onClick={() => { setRows(current => current.filter((_, n) => n !== index)); setConfirmed(false); }}>{tx("Remove viewport")}</button>
      </fieldset>)}
      <button type="button" disabled={rows.length >= 100 || disabled} onClick={() => { setRows(current => [...current, { id: `viewport_${current.length + 1}`, bounds: ["0", "0", "100", "100"], width: "" }]); setConfirmed(false); }}>{tx("Add a viewport by numbers")}</button>
      <p><label><input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} />{" "}{tx("I checked these boxes and widths against the drawing. Removing every viewport returns the sheet to its own scale.")}</label></p>
      <button type="button" disabled={!confirmed || disabled} onClick={save}>{tx("Save viewport changes")}</button>
      {disabled && <p role="status">{tx("Viewport editing is unavailable for this sheet or seat.")}</p>}
      {error && <p role="alert">{error}</p>}
    </section>
  </details>;
}
