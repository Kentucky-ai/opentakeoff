import React, { useEffect, useState } from "react";
import { conditionPatch, SCHEMA } from "./measurement.js";
import { tx } from "../../i18n/index.js";
import { Tx } from "../../i18n/Tx.jsx";
import { conditionHeightFt } from "../../lib/conditionHeight.js";

const fieldStyle = { width: "100%", minWidth: 0, padding: "4px 6px" };
const fields = [["sides", "Sides"], ["layers", "Board layers"], ["sheet_width_ft", "Board width (ft)"],
  ["sheet_length_ft", "Board length (ft)"], ["opening_min_sf", "Minimum deducted opening (SF)"],
  ["insulation_layers", "Insulation layers (0 for none)"], ["waste_percent", "Board waste (%)"]];

export function WallInputs({ condition, enabled, onApply, sources = [] }) {
  const existing = condition.drywall;
  const sourceHeight = conditionHeightFt(condition) ?? "";
  const [form, setForm] = useState(() => ({ wall_type: existing?.wall_type || "", finish_level: existing?.finish_level || "",
    height_ft: sourceHeight,
    requirements_note: existing?.requirements_note || "", ...Object.fromEntries(fields.map(([key]) => [key,
      key === "waste_percent" ? existing ? existing.waste_pct * 100 : "" : existing?.[key] ?? ""])) }));
  useEffect(() => setForm(current => current.height_ft === sourceHeight ? current : { ...current, height_ft: sourceHeight }), [sourceHeight]);
  const [message, setMessage] = useState("");
  const [citation, setCitation] = useState({ file: "", page: "1", fields: ["height_ft", "sides", "layers"] });
  const set = (key, value) => setForm(s => ({ ...s, [key]: value }));
  return <details open={!!existing} style={{ border: "1px solid var(--ink-faint)", padding: 8, marginTop: 8 }}>
    <summary>{tx("Assisted Drywall wall inputs")}</summary>
    <p style={{ fontSize: 11.5 }}>{tx("Use Surface runs with a stated height. Matching sides share one layer configuration and opening policy. Split other configurations into separate conditions. Framing is measured run length; stud and fastener counts are unavailable.")}</p>
    {!enabled && <p role="status">{tx("Editing needs Drywall enabled, project edit permission and this condition’s contractor installation package selected. Saved quantities and exports remain available.")}</p>}
    <fieldset disabled={!enabled} style={{ border: 0, padding: 0 }}>
      <label>{tx("Wall type")}<input aria-label={tx("Drywall wall type")} value={form.wall_type} onChange={e => set("wall_type", e.target.value)} style={fieldStyle} /></label>
      <label>{tx("Default wall height (ft)")}<input type="number" min="0" step="any" aria-label={tx("Drywall default wall height")} value={form.height_ft} onChange={e => set("height_ft", e.target.value)} style={fieldStyle} /></label>
      <p style={{ fontSize: 11 }}>{tx("Height applies to new wall runs. Existing runs keep their drawn height.")}</p>
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 6, marginTop: 6 }}>
        {fields.map(([key, label]) => <label key={key} style={{ fontSize: 11.5 }}>{label}<input type="number" min="0" step="any" aria-label={tx("Drywall {{label}}", { label })} value={form[key]} onChange={e => set(key, e.target.value)} style={fieldStyle} /></label>)}
      </div>
      <label style={{ fontSize: 11.5 }}>{tx("Stated finish level")}<input aria-label={tx("Drywall finish level")} value={form.finish_level} onChange={e => set("finish_level", e.target.value)} style={fieldStyle} /></label>
      <label style={{ fontSize: 11.5 }}>{tx("Estimator requirement decision")}<textarea aria-label={tx("Drywall requirement decision")} value={form.requirements_note} onChange={e => set("requirements_note", e.target.value)} style={fieldStyle} /></label>
      <details><summary>{tx("Optional drawing reference")}</summary>
        <label>{tx("Reference document")}<select aria-label={tx("Drywall reference document")} value={citation.file} onChange={e => setCitation(c => ({ ...c, file: e.target.value }))}>
          <option value="">{tx("No new reference")}</option>{sources.filter(s => s.sha256).map(s => <option key={s.name} value={s.name}>{s.name}</option>)}
        </select></label>
        <label>{tx("Page")}<input aria-label={tx("Drywall reference page")} type="number" min="1" step="1" value={citation.page} onChange={e => setCitation(c => ({ ...c, page: e.target.value }))} /></label>
        <p>{tx("This page supports my entries for:")}</p>
        {[["height_ft", "Height"], ["sides", "Sides"], ["layers", "Board layers"]].map(([key,label]) => <label key={key} style={{ marginRight: 8 }}>
          <input type="checkbox" checked={citation.fields.includes(key)} onChange={e => setCitation(c => ({ ...c, fields: e.target.checked ? [...c.fields,key] : c.fields.filter(k => k !== key) }))} />{label}
        </label>)}
        <p>{tx("The reference records your decision. It does not verify the page’s meaning.")}</p>
      </details>
      <p style={{ fontSize: 11 }}>{tx("These entries record your decision. They do not verify fire or acoustic requirements against the drawing set.")}</p>
      <button type="button" onClick={() => {
        try {
          if (form.height_ft === "" || fields.some(([key]) => form[key] === "")) throw Error(tx("Enter all numeric inputs explicitly, including wall height and zero waste or insulation where appropriate."));
          const spec = { schema_version: SCHEMA, wall_type: form.wall_type, finish_level: form.finish_level,
            requirements_note: form.requirements_note, requirements_origin: "user",
            ...Object.fromEntries(fields.filter(([key]) => key !== "waste_percent").map(([key]) => [key, Number(form[key])])), waste_pct: Number(form.waste_percent) / 100 };
          const patch = conditionPatch(spec, condition, Number(form.height_ft));
          if (citation.file) {
            const source = sources.find(s => s.name === citation.file), page = Number(citation.page);
            if (!source?.sha256 || !Number.isInteger(page) || page < 1 || !citation.fields.length) throw Error(tx("Choose a current source, page and at least one supported input."));
            for (const key of citation.fields) patch.parameter_metadata[key] = {
              ...(patch.parameter_metadata[key] || { dimension: "length", unit: "ft", origin: "user" }),
              source_refs: [{ file: source.name, sheet_id: `${source.name}#${page}`, page, sha256: source.sha256 }] };
          }
          onApply(patch); setMessage(tx("Wall inputs saved. Choose a company assembly to price installed area or board purchases."));
        } catch (error) { setMessage(error.message); }
      }}>{tx("Apply wall inputs")}</button>
    </fieldset>
    {message && <p role="status">{message}</p>}
  </details>;
}

export function WallOpenings({ shape, enabled, onApply }) {
  const [rows, setRows] = useState(() => (shape.drywall_openings || []).map(r => ({ ...r })));
  const [message, setMessage] = useState("");
  return <details style={{ marginTop: 8 }}>
    <summary>{tx("Drywall openings on this run")}</summary>
    <p style={{ fontSize: 11 }}>{tx("Offsets follow the drawn run from its first vertex. All sizes are feet. Overlapping deducted rectangles count once; openings must fit the face. Remove openings before reshaping or splitting the run, then review and reapply their offsets.")}</p>
    <fieldset disabled={!enabled} style={{ border: 0, padding: 0 }}>
      {rows.map((row, index) => <div key={row.id} style={{ borderTop: "1px solid var(--ink-faint)", paddingTop: 4, marginTop: 4 }}>
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 4 }}>
          {[["start_ft", "Start"], ["width_ft", "Width"], ["sill_ft", "Sill"], ["head_ft", "Head"]].map(([key, label]) => <label key={key} style={{ fontSize: 11 }}>{label}{" "}{tx("(ft)")}<input type="number" min="0" step="any" aria-label={tx("Opening {{v1}} {{label}}", { v1: index + 1, label })} value={row[key]} onChange={e => setRows(rs => rs.map(r => r.id === row.id ? { ...r, [key]: e.target.value } : r))} style={fieldStyle} /></label>)}
        </div>
        <button type="button" onClick={() => setRows(rs => rs.filter(r => r.id !== row.id))}>{tx("Remove opening")}</button>
      </div>)}
      <button type="button" disabled={rows.length >= 100} onClick={() => setRows(rs => [...rs, { id: crypto.randomUUID(), start_ft: "", width_ft: "", sill_ft: "", head_ft: "" }])}>{tx("Add opening")}</button>
      <button type="button" onClick={() => {
        try {
          if (rows.some(r => ["start_ft", "width_ft", "sill_ft", "head_ft"].some(k => r[k] === ""))) throw Error(tx("Enter every opening dimension explicitly."));
          onApply(rows.map(row => ({ id: row.id, ...Object.fromEntries(["start_ft", "width_ft", "sill_ft", "head_ft"].map(key => [key, Number(row[key])])) })));
          setMessage(tx("Opening policy applied to this authored wall."));
        } catch (error) { setMessage(error.message); }
      }}>{tx("Apply openings")}</button>
    </fieldset>
    {message && <p role="status">{message}</p>}
    {shape.computed?.drywall_gross_sf != null && <p style={{ fontSize: 11 }}><Tx k={"Gross <0/> SF · deducted <1/> SF · net <2/> SF · installed board <3/> SF. Purchase waste and rounding apply in the estimate."} c={[shape.computed.drywall_gross_sf, shape.computed.drywall_deduction_sf, shape.computed.area_sf, shape.computed.drywall_board_sf]} /></p>}
  </details>;
}
