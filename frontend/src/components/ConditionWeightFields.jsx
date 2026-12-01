import { useState } from "react";
import { api } from "../api.js";
import { weightSummary, weightUnit } from "../lib/steelWeight.js";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

/** Steel is bought by weight. A run gets "Weight (lb/ft)" (typed, or filled from a designation such as W14X30: the weight is
 * in a W/S/C/MC/M/HP name, and a small table holds common HSS, angle, pipe sizes); a count gets "Each weighs (lb)". Ton and
 * lb priced rows read them. A designation that prints no weight (W14X(NWD)) leaves the field empty: the line says it needs
 * a weight, never a guess. */
export default function ConditionWeightFields({ condition, onChange, lf = 0, ea = 0 }) {
  const [note, setNote] = useState("");
  const linear = condition.measure_kind === "linear";
  const counted = condition.measure_kind === "count" || condition.measure_kind === "each";
  const steel = condition.trade === "structural steel" || (condition.buildup || []).some((r) => weightUnit(r?.unit));
  if (!(linear || (counted && steel))) return null;
  const set = (patch) => onChange(patch);
  const num = (v) => (v === "" ? null : Number(v));
  async function look(designation) {
    const d = String(designation || "").trim();
    if (!d) { setNote(""); set({ weight_designation: "" }); return; }
    try {
      const r = await api.steelWeight(d);
      set({ weight_designation: r.designation || d, ...(r.weight_lb_per_ft ? { weight_lb_per_ft: r.weight_lb_per_ft } : {}) });
      setNote(r.weight_lb_per_ft ? tx("{{designation}}: {{weight_lb_per_ft}} lb/ft ({{v1}})", { designation: r.designation, weight_lb_per_ft: r.weight_lb_per_ft, v1: r.source === "designation" ? tx("in the name") : r.source === "formula" ? tx("plate, 490 lb/ft³") : tx("AISC table") }) : `${r.designation || d}: ${r.reason || tx("enter the weight")}`);
    } catch (e) { setNote(tx("Not looked up: {{message}}", { message: e.message })); }
  }
  const sum = weightSummary(condition, { lf, ea });
  return <div data-weight-fields style={{ marginTop: 10, display: "grid", gap: 6 }}>
    {linear && <>
      <label className="ot-label"><Tx k={"Member designation <0>optional</0>"} c={[<span className="ot-help" />]} />
        <input className="ot-input" aria-label={tx("Member designation")} placeholder={tx("W14X30, HSS6X6X1/4, L4X4X3/8")} defaultValue={condition.weight_designation || ""}
          onBlur={(e) => look(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); look(e.currentTarget.value); } }} /></label>
      <label className="ot-label">{tx("Weight (lb/ft)")}
        <input className="ot-input" type="number" min="0" step="any" aria-label={tx("Weight (lb/ft)")} value={condition.weight_lb_per_ft ?? ""} placeholder={tx("enter the weight")}
          onChange={(e) => set({ weight_lb_per_ft: num(e.target.value) })} /></label>
    </>}
    {counted && <label className="ot-label">{tx("Each weighs (lb)")}
      <input className="ot-input" type="number" min="0" step="any" aria-label={tx("Each weighs (lb)")} value={condition.each_lb ?? ""} placeholder={tx("enter the weight")}
        onChange={(e) => set({ each_lb: num(e.target.value) })} /></label>}
    {note && <p className="ot-help" role="status" style={{ margin: 0 }}>{note}</p>}
    {sum.text && <p className="ot-help" data-weight-summary style={{ margin: 0, ...(sum.missing ? { color: "var(--amber)" } : {}) }}>{sum.text}</p>}
  </div>;
}
