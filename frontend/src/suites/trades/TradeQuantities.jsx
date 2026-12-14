import React, { useEffect, useMemo, useState, useSyncExternalStore } from "react";
import { INSULATION_KINDS } from "./insulationMath.js";
import { CONCRETE_KINDS, SITEWORK_KINDS, siteworkKind, insulationKind, masonryOpeningsCondition, conditionSuite, EDGE_ROLES, figureCondition, isMeasureOnly, LEAVE_OUT, pendingFor, planRowWrites, roofEdgeSources, rowPrice, savedTradeInputs, suiteById } from "./tradeSuites.js";
import { api } from "../../api.js";
import { listChoices } from "../../lib/assemblies.js";
import { replaceTradeInputs, setTradeInput, subscribeTradeInputs, tradeInputs } from "./tradeInputs.js";
import { tx } from "../../i18n/index.js";
import { Tx } from "../../i18n/Tx.jsx";

// The trade suites' quantity card under a condition's materials (2026-11-20): the inputs the documents give (a pitch, a
// soffit depth, a ceiling module, a hanger spacing), the quantities they make from what this canvas measured, and one
// button that writes them as build-up rows so they reach the estimate. Nothing is figured from a missing input: the card
// names it instead. The rows are the same ones the Assistant's tools write (same source ids), so either updates the other.
const FIELDS = {
  siding: [["exposure_in", "Lap exposure, in", "product"], ["piece_length_ft", "Piece length, ft", "product"], ["waste_pct", "Waste %", "suite allowance"],
    ["outside_corner_lf", "Outside corner LF", "SD-OSC lines"], ["inside_corner_lf", "Inside corner LF", "SD-ISC lines"]],
  glazing: [["sightline_in", "Sightline, in", "spec (2 carried)"], ["sealant_sides", "Sealant beads", "2"]],
  roofing: [["pitch", "Pitch", "6/12"], ["waste_pct", "Waste %", "suite allowance"], ["ice_eave_ft", "Ice & water at eaves, ft", "spec / code"],
    ["ice_valley_ft", "Ice & water in valleys, ft", "spec / code"]],
  soffit_fascia: [["overhang_in", "Soffit depth, in", "wall section"], ["rake_overhang_in", "Rake soffit depth, in", "optional"],
    ["pitch", "Pitch (true rakes)", "6/12"], ["outside_corners", "Outside corners", "0"], ["waste_pct", "Waste %", "suite allowance"]],
  acoustical_ceilings: [["module", "Module", "2x2, 600x600mm"], ["hanger_spacing_ft", "Hanger spacing, ft", "spec"],
    ["main_piece_ft", "Main runner piece, ft", "12"], ["waste_pct", "Waste %", "suite allowance"]],
  electrical: [["conductors", "Conductors per set", "3"], ["sets", "Sets", "1"], ["slack_pct", "Slack %", "10"],
    ["coupling_every_ft", "Conduit stick, ft", "10"], ["strap_every_ft", "Support spacing, ft", "10"], ["whip_ft", "Whip per fixture, ft", "fixtures only"]],
  plumbing: [["hanger_every_ft", "Hanger spacing, ft", "spec"], ["fittings_per_100_lf", "Fittings per 100 LF", "allowance"],
    ["schedule_qty", "Schedule QTY", "fixtures"]],
};
// the concrete card's inputs by pour kind: what the section, the footing schedule and the rebar callouts state
const BAR = [["bar_size", "Bar size", "#4"], ["lap_pct", "Lap %", "spec"]];
const MAT = [["spacing_x_in", "Bar spacing one way, in", "12"], ["spacing_y_in", "Bar spacing other way, in", "12"]];
// a lap as a splice length on a bar length (OpenTakeoff #662), beside the lap %
const SPLICE = () => [["lap_in", tx("Lap splice, in (instead of %)"), tx("structural notes")], ["stock_ft", tx("Bar length, ft"), "20"]];
const CONCRETE_FIELDS = {
  slab: [["thickness_in", "Slab thickness, in", "condition depth"], ["waste_pct", "Pour waste %", "5"], ...MAT, ...BAR],
  placement: [["thickness_in", "Depth, in", "condition depth"], ["waste_pct", "Pour waste %", "5"], ...MAT, ...BAR],
  footing: [["width_in", "Footing width, in", "schedule"], ["depth_in", "Footing depth, in", "schedule"], ["waste_pct", "Pour waste %", "5"],
    ["bars", "Bars in the run", "3"], ...BAR],
  pad: [["length_ft", "Pad length, ft", "schedule"], ["width_ft", "Pad width, ft", "schedule"], ["depth_ft", "Pad depth, ft", "schedule"],
    ["waste_pct", "Pour waste %", "5"], ...MAT, ...BAR],
};
// what OpenTakeoff #662 adds to the card: a cast wall, and welded wire and a base course under a slab
const concreteFields = (kind) => {
  if (kind === "wall") return [["thickness_in", tx("Wall thickness, in"), tx("section / schedule")], ["height_ft", tx("Wall height, ft (runs only)"), tx("wall section")],
    ["waste_pct", "Pour waste %", "5"], ["spacing_x_in", tx("Horizontal bars every, in"), "12"], ["spacing_y_in", tx("Vertical bars every, in"), "12"],
    ["curtains", tx("Curtains (1 or 2)"), "1"], ...BAR, ...SPLICE()];
  const base = CONCRETE_FIELDS[kind] || CONCRETE_FIELDS.slab;
  if (kind !== "slab") return [...base, ...SPLICE()];
  return [...base, ...SPLICE(), ["mesh_roll_width_ft", tx("Welded wire roll width, ft"), tx("product")], ["mesh_lap_in", tx("Welded wire side lap, in"), tx("spec")],
    ["base_depth_in", tx("Base course depth, in"), tx("section")]];
};
// the masonry card's inputs (OpenTakeoff #663): what the wall type, the structural notes and the unit data state
const masonryFields = () => [["unit", tx("Unit face"), "16x8"], ["joint", tx("Joint (actual size)"), "3/8"],
  ["waste_pct", tx("Unit waste %"), tx("5 (allowance)")], ["mortar_cf_per_100", tx("Mortar, CF per 100 units"), tx("spec / product")],
  ["joint_reinf_in", tx("Joint reinforcement every, in"), tx("structural notes")], ["bar_spacing_in", tx("Vertical bars every, in"), tx("structural notes")],
  ["grout_spacing_in", tx("Grouted cells every, in"), tx("structural notes")], ["grout_cell_in2", tx("Grout per cell, in²"), tx("unit data")],
  ["lintel_bearing_in", tx("Lintel bearing each side, in"), "8"], ["height_ft", tx("Wall height, ft (faces only)"), tx("wall section")]];

// the sitework card's inputs by mode (open-source PR #671): what the trench detail, the paving section and the geotechnical
// report state. The cross sections' stations are their own table below.
const SITEWORK_FIELDS = {
  sections: [["h_scale", tx("Section horizontal scale"), "1\"=10'"], ["v_scale", tx("Section vertical scale"), "1\"=5'"],
    ["swell_pct", tx("Swell % (cut hauled loose)"), tx("geotech")], ["shrink_pct", tx("Shrink % (fill compacted)"), tx("geotech")],
    ["max_gap_ft", tx("Longest gap between stations, ft"), "500"]],
  trench: [["tr_width_ft", tx("Trench width, ft"), tx("trench detail")], ["tr_depth_ft", tx("Trench depth, ft"), tx("trench detail")],
    ["bedding_in", tx("Bedding depth, in"), tx("detail")], ["pipe_od_in", tx("Pipe OD, in"), tx("pipe")], ["swell_pct", tx("Swell %"), tx("geotech")]],
  slab_paving: [["thickness_in", tx("Paving thickness, in"), tx("paving section")], ["base_thickness_in", tx("Subbase thickness, in"), tx("paving section")],
    ["tons_per_cy", tx("Subbase tons per CY"), tx("supplier / spec")]],
  footing: [["ftg_width_ft", tx("Footing width, ft"), tx("schedule")], ["ftg_depth_ft", tx("Footing depth, ft"), tx("schedule")],
    ["working_space_ft", tx("Working space each side, ft"), "0"], ["excavation_depth_ft", tx("Excavation depth, ft"), tx("footing depth")]],
};
const STATION_COLS = [["station", tx("Station"), "14+50"], ["cut_sf", tx("Cut SF"), "0"], ["fill_sf", tx("Fill SF"), "0"],
  ["printed_cut_cy", tx("Printed cut CY"), "—"], ["printed_fill_cy", tx("Printed fill CY"), "—"]];

const INSULATION_FIELDS = {
  wall_batt: [["height_ft", "Wall height, ft", "wall type / section"], ["r_value", "R-value", "wall type / spec"], ["thickness_in", "Thickness, in", "3.5"], ["waste_pct", "Waste %", "suite allowance"]],
  roof_board: [["pitch", "Pitch", "4/12"], ["r_value", "R-value", "assembly / spec"], ["thickness_in", "Thickness, in", "4"], ["waste_pct", "Waste %", "suite allowance"]],
  spray_foam: [["thickness_in", "Thickness, in", "detail / spec"], ["r_value", "R-value", "spec"], ["waste_pct", "Waste %", "suite allowance"]],
};

export default function TradeQuantities({ cond, conditions, shapes, onAddSupportRow, onUpdateBuildupRow, onApplyRows, onSaveInputs, onSetEdgeRole, onSetMultiplier, ringFt, lineFt, metric = false }) {
  const suite = conditionSuite(cond);
  // shared by every card of this condition on the page (lib: tradeInputs.js)
  const live = useSyncExternalStore(subscribeTradeInputs, () => tradeInputs(cond?.id), () => tradeInputs(cond?.id));
  // the condition keeps what was typed (it rides autosave): the card reads it back after a reload (plumbing)
  const inputs = useMemo(() => savedTradeInputs(cond, live), [cond, live]);
  // an undo / redo puts back the condition's earlier inputs: the card follows it (the typed set would otherwise win)
  useEffect(() => {
    if (!cond?.id || !onSaveInputs) return;
    const saved = cond.trade_inputs || {}, cur = tradeInputs(cond.id);
    if (Object.keys(cur).some((k) => JSON.stringify(cur[k]) !== JSON.stringify(saved[k]))) replaceTradeInputs(cond.id, saved);
  }, [cond?.id, cond?.trade_inputs, onSaveInputs]);
  const [done, setDone] = useState("");
  const fig = useMemo(() => (suite ? figureCondition(cond, conditions, shapes, inputs, { ringFt, lineFt, metric }) : null), [suite, cond, conditions, shapes, inputs, ringFt, lineFt, metric]);
  // the cost list a row can be priced from: the same items the condition's "Price with" offers (material + its labor)
  const [items, setItems] = useState(null);
  useEffect(() => { let live = true; if (suite) api.costbook().then((b) => { if (live) setItems(b?.items || []); }).catch(() => { if (live) setItems([]); });
    return () => { live = false; }; }, [suite]);
  if (!suite || !fig) return null;
  const S = suiteById(suite);
  // a row keeps the item it was written with; a pick on the card replaces it (doors); an unpicked material row takes the
  // one list item that names it (plumbing, inside planRowWrites)
  const written = Object.fromEntries((cond?.buildup || []).filter((r) => r?.source?.suite === suite && r.cost_item_ref && !String(r.source.row).endsWith(":labor"))
    .map((r) => [r.source.row, r.cost_item_ref]));
  const picks = { ...written, ...(inputs.price || {}) };
  const plan = planRowWrites(cond, suite, S.tool, fig.rows, { picks, items: items || [] });
  const choices = listChoices(items || []);
  const apply = () => {
    if (onApplyRows) onApplyRows(plan);     // one undo step for the whole Add
    else {
      for (const row of plan.add) onAddSupportRow?.(row);
      for (const u of plan.update) onUpdateBuildupRow?.(u.key, u.patch);
    }
    setDone(tx("{{length}} row(s) added, {{length2}} updated{{v1}}{{v2}}{{v3}}.", { length: plan.add.length, length2: plan.update.length, v1: plan.same.length ? tx(", {{length}} unchanged", { length: plan.same.length }) : "", v2: plan.held.length ? tx(", {{length}} held", { length: plan.held.length }) : "", v3: plan.left.length ? tx(", {{length}} left out", { length: plan.left.length }) : "" }));
  };
  const set = (k, v) => { setDone(""); setTradeInput(cond?.id, k, v); onSaveInputs?.({ ...inputs, [k]: v }); };
  // the card figures accepted takeoff, as the estimate and the Takeoffs panel count it; suggestions only when asked
  const pendingN = pendingFor(cond, shapes);
  return (
    <section data-trade-quantities={suite} aria-label={`${S.label} quantities`} style={{ margin: "6px 10px 8px", padding: "6px 8px", border: "1px solid var(--ink-faint)", fontSize: 12 }}>
      <div style={{ fontWeight: 600, marginBottom: 4 }}>{S.label}{" "}{tx("quantities")}</div>
      {metric && (
        <div data-trade-imperial role="note" style={{ margin: "0 0 4px", color: "var(--ink-muted)" }}>
          {tx("This project shows metric, but this card works in feet, inches, SF and LF: type inputs in feet / inches, and read its figures (and the rows it adds) as SF and LF, not m² or m.")}
        </div>
      )}
      {pendingN > 0 && (
        <label data-trade-pending style={{ display: "flex", gap: 6, marginBottom: 4 }}>
          <input type="checkbox" name="trade-include-pending" checked={inputs.include_pencil === true}
            onChange={(e) => set("include_pencil", e.target.checked)} />
          <Tx k={"Include <0/> pending suggestion"} c={[pendingN]} />{pendingN === 1 ? "" : "s"}
        </label>
      )}
      {suite === "insulation" && (
        <label style={{ display: "flex", justifyContent: "space-between", gap: 8, marginBottom: 2 }}>
          <span>{tx("Insulation")}</span>
          <select name="trade-kind" value={insulationKind(cond, inputs)} onChange={(e) => set("kind", e.target.value)} style={{ fontSize: 12, maxWidth: 170 }}>
            {INSULATION_KINDS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
          </select>
        </label>
      )}
      {suite === "concrete" && (
        <label style={{ display: "flex", justifyContent: "space-between", gap: 8, marginBottom: 2 }}>
          <span>{tx("Pour")}</span>
          <select name="trade-kind" value={inputs.kind || fig.kind || "slab"} onChange={(e) => set("kind", e.target.value)} style={{ fontSize: 12, maxWidth: 170 }}>
            {/* a run-drawn footing needs a linear condition; a pour drawn as an area never offers it */}
            {CONCRETE_KINDS.filter(([k]) => k !== "footing" || fig.kind === "footing").map(([k, label]) => <option key={k} value={k}>{label}</option>)}
          </select>
        </label>
      )}
      {suite === "masonry" && (() => {
        // the openings come off the wall: deducts on this condition, and an openings condition's areas (M-OPEN unless picked);
        // a lintel count condition is checked against the openings that take a lintel
        const areas = (conditions || []).filter((c) => c.id !== cond.id && ["", "area"].includes(String(c.measure_kind || "")));
        const counts = (conditions || []).filter((c) => ["count", "each"].includes(String(c.measure_kind || "")));
        const openC = masonryOpeningsCondition(cond, conditions, inputs);
        return <>
          <label style={{ display: "flex", justifyContent: "space-between", gap: 8, marginBottom: 2 }}>
            <span>{tx("Openings on")}</span>
            <select name="trade-openings_condition" aria-label={tx("Openings measured on")} value={openC?.id || "none"}
              onChange={(e) => set("openings_condition", e.target.value)} style={{ width: 120, maxWidth: "55%", fontSize: 12, flexShrink: 0 }}>
              <option value="none">{tx("deducts on this wall only")}</option>
              {areas.map((c) => <option key={c.id} value={c.id}>{c.finish_tag || c.id}</option>)}
            </select>
          </label>
          <label style={{ display: "flex", justifyContent: "space-between", gap: 8, marginBottom: 2 }}>
            <span>{tx("Lintels on")}</span>
            <select name="trade-lintel_condition" aria-label={tx("Lintels counted on")} value={inputs.lintel_condition || ""}
              onChange={(e) => set("lintel_condition", e.target.value)} style={{ width: 120, maxWidth: "55%", fontSize: 12, flexShrink: 0 }}>
              <option value="">{tx("not checked")}</option>
              {counts.map((c) => <option key={c.id} value={c.id}>{c.finish_tag || c.id}</option>)}
            </select>
          </label>
        </>;
      })()}
      {suite === "sitework" && (
        <label style={{ display: "flex", justifyContent: "space-between", gap: 8, marginBottom: 2 }}>
          <span>{tx("Figure as")}</span>
          <select name="trade-kind" value={siteworkKind(cond, inputs)} onChange={(e) => set("kind", e.target.value)} style={{ fontSize: 12, flex: "0 1 auto", minWidth: 0, maxWidth: "62%" }}>
            {SITEWORK_KINDS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
          </select>
        </label>
      )}
      {(suite === "sitework" ? SITEWORK_FIELDS[siteworkKind(cond, inputs)] : suite === "concrete" ? concreteFields(fig.kind || "slab") : suite === "masonry" ? masonryFields() : suite === "insulation" ? INSULATION_FIELDS[insulationKind(cond, inputs)] : FIELDS[suite] || []).map(([k, label, hint]) => (
        <label key={k} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, marginBottom: 2 }}>
          <span>{label}</span>
          <input name={`trade-${k}`} aria-label={label} value={inputs[k] ?? ""} placeholder={k === "pitch" && Number(cond?.pitch_rise) > 0 ? `${cond.pitch_rise}/12 (condition)` : hint} onChange={(e) => set(k, e.target.value)}
            style={{ width: 84, fontSize: 12, flexShrink: 0 }} />
        </label>
      ))}
      {suite === "sitework" && siteworkKind(cond, inputs) === "sections" && (() => {
        // the station table (PR #671 Section View): each station's end areas as the section sheet prints them, plus the
        // stations traced on the sheet (an EW-EG and an EW-FG line labelled with the station), figured on the two scales
        const rows = Array.isArray(inputs.stations) ? inputs.stations : [];
        const edit = (i, k, v) => set("stations", rows.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
        const traced = fig.traced?.lines || [];
        const aea = fig.quantities?.stations || [];
        const byStation = new Map(aea.map((r) => [r.station, r]));
        return <div data-sitework-stations style={{ margin: "4px 0" }}>
          <div style={{ color: "var(--ink-muted)", marginBottom: 4 }}>{tx("Section scales blank: the sheet's own scale(s) are used.")}</div>
          <div style={{ fontWeight: 600 }}>{tx("Stations (typed end areas)")}</div>
          {/* one small block per station: the card is narrow, so the five fields wrap two to a line with their names */}
          {rows.map((r, i) => {
            const field = ([k, label, hint], span = 1) => (
              <label key={k} style={{ display: "flex", flexDirection: "column", gridColumn: `span ${span}`, minWidth: 0, fontSize: 10.5, color: "var(--ink-muted)" }}>
                {label}
                <input name={`sitework-${k}-${i}`} aria-label={tx("{{v1}}, row {{v2}}", { v1: label, v2: i + 1 })} value={r?.[k] ?? ""} placeholder={hint}
                  onChange={(e) => edit(i, k, e.target.value)} style={{ width: "100%", minWidth: 0, fontSize: 12, boxSizing: "border-box" }} />
              </label>);
            return (
              <div key={i} data-sitework-station={i} style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "2px 6px", padding: "4px 0", borderTop: "1px solid var(--ink-faint)" }}>
                <div style={{ gridColumn: "span 2", display: "flex", gap: 6, alignItems: "flex-end" }}>
                  <div style={{ flex: 1, minWidth: 0, display: "grid" }}>{field(STATION_COLS[0])}</div>
                  <button type="button" aria-label={tx("Remove station row {{v1}}", { v1: i + 1 })} title={tx("Remove this station")}
                    onClick={() => set("stations", rows.filter((_, j) => j !== i))} style={{ fontSize: 11 }}>×</button>
                </div>
                {STATION_COLS.slice(1).map((c) => field(c))}
              </div>);
          })}
          <button type="button" name="sitework-add-station" className="ot-btn ot-btn-sm" onClick={() => set("stations", [...rows, { station: "", cut_sf: "", fill_sf: "" }])}
            style={{ margin: "3px 0" }}>{tx("+ Station")}</button>
          <div data-sitework-traced style={{ marginTop: 4, color: "var(--ink-muted)" }}>
            {traced.length
              ? <><div style={{ fontWeight: 600, color: "var(--ink)" }}>{tx("Traced on the sheet")}</div>
                {traced.map((t) => <div key={t.station}>{tx("{{v1}}: cut {{v2}} SF, fill {{v3}} SF across {{v4}} ft", { v1: t.station, v2: t.cut_sf, v3: t.fill_sf, v4: t.width_ft })}{t.unpaired_ft > 0 ? " " + tx("({{v1}} ft of line past the other not counted)", { v1: t.unpaired_ft }) : ""}</div>)}</>
              : tx("To trace a station: draw its existing ground as a line on EW-EG and its proposed grade on EW-FG, each labelled with the station (Label, e.g. 14+50).")}
          </div>
          {aea.length > 0 && (
            <table data-sitework-aea style={{ width: "100%", marginTop: 4, borderCollapse: "collapse" }}>
              <thead><tr>{[tx("Station"), tx("Cut CY"), tx("Fill CY"), tx("Check")].map((h) => <th key={h} style={{ fontWeight: 400, color: "var(--ink-muted)", textAlign: "left", fontSize: 11 }}>{h}</th>)}</tr></thead>
              <tbody>{[...byStation.values()].map((r) => (
                <tr key={r.station} title={r.source === "traced" ? tx("traced") : tx("typed")}>
                  <td>{r.station}</td><td>{r.cut_cy}</td><td>{r.fill_cy}</td>
                  <td style={{ color: r.differs ? "var(--c-warning)" : "var(--ink-muted)" }}>{r.differs == null ? "" : r.differs ? tx("differs from printed") : tx("matches printed")}</td>
                </tr>
              ))}</tbody>
            </table>
          )}
        </div>;
      })()}
      {suite === "roofing" && (() => {
        // the edges come from linear conditions: the card shows which, and the estimator gives any one a role (saved on
        // that condition); a role with no build-up is "measure only" and stays out of the bid
        const from = roofEdgeSources(conditions, inputs, shapes);
        const linear = (conditions || []).filter((c) => c.measure_kind === "linear");
        const name = (c) => `${c.finish_tag}${isMeasureOnly(c) ? " " + tx("· measure only") : ""}`;
        const label = { eave: "Eaves", rake: "Rakes", ridge: "Ridges", hip: "Hips", valley: "Valleys", wall: "Walls (step / counter flashing)" };
        return <fieldset data-roof-edges style={{ margin: "4px 0", padding: 0, border: 0 }}>
          <legend style={{ fontWeight: 600 }}>{tx("Roof edges measured on")}</legend>
          {EDGE_ROLES.map((k) => (
            <label key={k} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, marginBottom: 2 }}>
              <span>{label[k]}{fig.sources?.[k]?.value ? " " + tx("· {{value}} LF plan", { value: fig.sources[k].value }) : ""}</span>
              <select name={`trade-${k}_condition`} aria-label={tx("{{v1}} measured on", { v1: label[k] })} value={inputs[`${k}_condition`] === "none" ? "none" : ""}
                onChange={(e) => {
                  const v = e.target.value;
                  set(`${k}_condition`, v === "none" ? "none" : "");
                  if (v && v !== "none") onSetEdgeRole?.(v, k);
                  else if (from[k]?.edge_role === k) onSetEdgeRole?.(from[k].id, "");
                }}
                style={{ width: 150, fontSize: 12, flexShrink: 0 }}>
                <option value="">{from[k] ? name(from[k]) : "none found"}</option>
                <option value="none">{tx("none on this roof")}</option>
                {linear.filter((c) => c.id !== from[k]?.id).map((c) => <option key={c.id} value={c.id}>{name(c)}</option>)}
              </select>
            </label>
          ))}
        </fieldset>;
      })()}
      {fig.choices?.doors?.length > 0 && (
        <fieldset data-trade-doors style={{ margin: "4px 0", padding: 0, border: 0 }}>
          <legend style={{ fontWeight: 600 }}>{tx("Which openings are doors?")}</legend>
          {fig.choices.doors.map((d) => (
            <label key={d.id} style={{ display: "flex", gap: 6 }}>
              <input type="checkbox" name={`trade-door-${d.id}`} checked={d.door} onChange={(e) => {
                const cur = new Set(inputs.doors || fig.choices.doors.filter((x) => x.door).map((x) => x.id));
                if (e.target.checked) cur.add(d.id); else cur.delete(d.id);
                set("doors", [...cur]);
              }} />
              <span>{d.name || d.id}{d.sf != null ? " " + tx("· {{sf}} SF", { sf: d.sf }) : ""}{d.onGround && !d.door ? " " + tx("· on the wall bottom") : ""}</span>
            </label>
          ))}
        </fieldset>
      )}
      {fig.choices?.frames?.length > 0 && (
        <div data-trade-frames style={{ margin: "4px 0" }}>
          <div style={{ fontWeight: 600 }}>{tx("Frames: bays across x rows up")}</div>
          {fig.choices.frames.map((f) => (
            <div key={f.id} style={{ display: "flex", justifyContent: "space-between", gap: 4, marginBottom: 2 }}>
              <span title={tx("{{width_ft}} x {{height_ft}} ft · {{lites}} lite(s) · DLO {{lite_dlo}} · {{glass_sf}} SF glass", { width_ft: f.width_ft, height_ft: f.height_ft, lites: f.lites, lite_dlo: f.lite_dlo, glass_sf: f.glass_sf })}>{f.name || f.id} ({f.width_ft}×{f.height_ft}{" "}{tx("ft)")}</span>
              <span style={{ whiteSpace: "nowrap" }}>
                <input name={`trade-bays-${f.id}`} aria-label={tx("Bays for {{v1}}", { v1: f.name || f.id })} value={inputs.grid?.[f.id]?.bays ?? ""} placeholder="1" style={{ width: 34, fontSize: 12 }}
                  onChange={(e) => set("grid", { ...(inputs.grid || {}), [f.id]: { ...(inputs.grid?.[f.id] || {}), bays: e.target.value } })} />
                {" × "}
                <input name={`trade-rows-${f.id}`} aria-label={tx("Rows for {{v1}}", { v1: f.name || f.id })} value={inputs.grid?.[f.id]?.rows ?? ""} placeholder="1" style={{ width: 34, fontSize: 12 }}
                  onChange={(e) => set("grid", { ...(inputs.grid || {}), [f.id]: { ...(inputs.grid?.[f.id] || {}), rows: e.target.value } })} />
              </span>
            </div>
          ))}
        </div>
      )}
      {suite === "plumbing" && (
        <label style={{ display: "flex", gap: 6 }}><input type="checkbox" name="trade-insulate" checked={!!inputs.insulate}
          onChange={(e) => set("insulate", e.target.checked)} />{" "}{tx("Insulate")}</label>
      )}
      {fig.rows.length > 0 && (
        <table data-trade-rows style={{ width: "100%", marginTop: 4, borderCollapse: "collapse" }}>
          <tbody>
            {fig.rows.map((r) => {
              const unit = String(r.unit).toLowerCase();
              const fits = choices.filter((x) => String(x.unit || "ea").toLowerCase() === unit);
              const pr = rowPrice(r, picks[r.row], items || []);
              return (
                <React.Fragment key={r.row}>
                  <tr title={r.how}>
                    <td>{r.item}</td>
                    <td style={{ textAlign: "right", whiteSpace: "nowrap" }}><strong>{r.qty}</strong> {r.unit.toUpperCase()}</td>
                  </tr>
                  {(choices.length > 0 || pr?.leaveOut) && (
                    <tr>
                      <td colSpan={2} style={{ paddingBottom: 3 }}>
                        <select name={`trade-price-${r.row}`} aria-label={tx("Price {{item}} with", { item: r.item })} value={picks[r.row] || ""} style={{ width: "100%", fontSize: 11 }}
                          onChange={(e) => set("price", { ...(inputs.price || {}), [r.row]: e.target.value })}>
                          <option value="">{picks[r.row] ? tx("Keep its price") : tx("Not priced: pick from your price list…")}</option>
                          {fits.length > 0 && <optgroup label={tx("Priced per {{unit2}}", { unit2: r.unit.toUpperCase() })}>{fits.map((x) => <option key={x.id} value={x.id}>{x.code ? `${x.code} · ` : ""}{x.name}</option>)}</optgroup>}
                          <option value={LEAVE_OUT}>{tx("Leave out of the estimate")}</option>
                        </select>
                        {pr?.item && <div style={{ color: "var(--ink-muted)" }}>{pr.item.code || pr.item.name}{pr.labor ? " " + tx("+ its labor") : ""}</div>}
                      </td>
                    </tr>
                  )}
                </React.Fragment>
              );
            })}
          </tbody>
        </table>
      )}
      {fig.facts?.length > 0 && (
        <ul data-trade-facts style={{ margin: "4px 0", paddingLeft: 16 }}>
          {fig.facts.map((f) => <li key={f}>{f}</li>)}
        </ul>
      )}
      {fig.needs.length > 0 && (
        <ul data-trade-needs style={{ margin: "4px 0", paddingLeft: 16, color: "var(--ink-muted)" }}>
          {fig.needs.map((n) => <li key={n}>{n}</li>)}
        </ul>
      )}
      {fig.multiplierConflict != null && onSetMultiplier && (
        <button type="button" data-trade-fix-multiplier onClick={onSetMultiplier} style={{ fontSize: 12, margin: "0 0 4px" }}>
          {tx("Use the card's slope (set multiplier to 1)")}
        </button>
      )}
      {plan.mismatched.length > 0 && (
        <ul data-trade-mismatch role="alert" style={{ margin: "4px 0", paddingLeft: 16, color: "var(--c-warning)" }}>
          {plan.mismatched.map((m) => <li key={m.row}>{m.why}</li>)}
        </ul>
      )}
      {plan.held.length > 0 && (
        <ul data-trade-held style={{ margin: "4px 0", paddingLeft: 16, color: "var(--ink-muted)" }}>
          {plan.held.map((h) => <li key={h.row}>{h.why}</li>)}
        </ul>
      )}
      {plan.stale.length > 0 && (
        <ul data-trade-stale style={{ margin: "4px 0", paddingLeft: 16, color: "var(--ink-muted)" }}>
          {plan.stale.map((x) => <li key={x.key}>"{x.item}" ({x.qty}{tx(") is no longer figured from these inputs: it is still in the build-up. Remove it if the spec dropped it.")}</li>)}
        </ul>
      )}
      {fig.rows.length > 0 && (
        <button type="button" name="trade-apply" className="ot-btn ot-btn-sm" disabled={!plan.add.length && !plan.update.length} onClick={apply}>
          {plan.add.length || plan.update.length ? tx("Add to estimate") : tx("Rows up to date")}
        </button>
      )}
      {done && <div role="status">{done}</div>}
    </section>
  );
}
