import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { api } from "../api.js";
import { Icon } from "../brand/icons.jsx";
import { appliedAssembly, assemblyPatch, assemblyRollup, listAssembly, listChoices, laborChoices, laborTwin, listPriceNote, LIST_PREFIX, replacedRows } from "../lib/assemblies.js";
import { confirmDialog } from "../lib/dialogs.js";
import { formatMoney } from "../lib/displayFormat.js";
import { editedParameterMetadata } from "../lib/genericConditions.js";
import { useSuite } from "../lib/suites.js";
import { toast } from "../lib/toast.js";
import { plural } from "../lib/vocabulary.js";
import { tx, appLocale, isEnglish } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

// The parameter names a generic condition carries, as shown beside its input.
// i18n: translate values
const PARAM_WORDS = { height_ft: "height ft", thickness_in: "thickness in", depth_ft: "depth ft", multiplier: "multiplier" };
const paramWord = (name) => tx(PARAM_WORDS[name] ?? name.replaceAll("_", " "));
const NUM = { textAlign: "right", whiteSpace: "nowrap", paddingLeft: "var(--sp-2)", verticalAlign: "top" };
const fmtQty = (n) => (n == null ? tx("per formula") : Number(n.toPrecision(4)).toLocaleString(appLocale(), { maximumFractionDigits: 4 }));

// Applying a company assembly to a condition (audit #37): before Apply it shows what one measured unit costs —
// "$/SF = material + labor + other" — and the lines it will create, each with its quantity per unit, unit cost and
// where that cost comes from. After Apply it confirms, keeps any component's typed cost as this condition's price,
// and links to the estimate with the new lines highlighted.
export default function ConditionAssemblyPicker({ condition, onApply }) {
  const { id: projectId } = useParams();
  const navigate = useNavigate();
  const flooringOn = useSuite("flooring");
  const [rows, setRows] = useState(null);
  const [book, setBook] = useState(null);
  const [selected, setSelected] = useState("");
  const [err, setErr] = useState("");
  const [loadErr, setLoadErr] = useState("");
  const [inputs, setInputs] = useState({});
  // the labor the estimator picked for a price-list material when several could go with it (undefined = not asked)
  const [laborPick, setLaborPick] = useState(undefined);
  const wallInputs = new Set(condition.drywall ? ["sides", "layers", "sheet_width_ft", "sheet_length_ft", "insulation_layers"] : []);
  const refresh = () => {
    setLoadErr("");
    api.libraryTemplates("assembly").then((data) => setRows((data.templates || []).filter((row) => row.components?.length))).catch((e) => { setRows([]); setLoadErr(e.message); });
    api.costbook().then(setBook).catch(() => setBook(null));
  };
  useEffect(() => { refresh(); }, []);
  useEffect(() => { setSelected(condition.assembly_id || ""); setErr(""); setInputs(condition.params || {}); }, [condition.id, condition.assembly_id, condition.params]);
  // Price-list items price a condition directly (no assembly per item): "list:<cost item id>" (lib/assemblies listAssembly).
  const items = book?.items || [];
  const listItems = listChoices(items);
  const tag = String(condition.finish_tag || condition.name || "").trim().toLowerCase();
  const matches = tag ? listItems.filter((x) => [x.code, x.name].some((v) => v && (String(v).toLowerCase() === tag || String(v).toLowerCase().startsWith(`${tag} `)))) : [];
  const listItem = selected.startsWith(LIST_PREFIX) ? items.find((x) => `${LIST_PREFIX}${x.id}` === selected) : null;
  const laborOptions = listItem ? laborChoices(listItem, items) : [];
  const chosen = selected.startsWith(LIST_PREFIX)
    ? listAssembly(listItem, items, condition, laborPick === undefined ? {} : { laborId: laborPick })
    : (rows || []).find((row) => row.id === selected);
  const itemLabel = (x) => {
    const labor = laborTwin(x, items);
    const cost = (n) => (n == null ? tx("no price") : formatMoney(n, "USD"));
    return `${x.code ? `${x.code} · ` : ""}${x.name} · ${x.category === "labor" ? `labor ${cost(x.unit_cost)}` : `${cost(x.unit_cost)}${labor ? " " + tx("+ labor {{cost}}", { cost: cost(labor.unit_cost) }) : ""}`} / ${x.unit || "ea"}`;
  };
  const typed = Object.fromEntries(Object.entries(inputs).filter(([name, v]) => !wallInputs.has(name) && v !== "" && Number.isFinite(Number(v))).map(([k, v]) => [k, Number(v)]));
  const shown = appliedAssembly(chosen, condition);   // what the condition prices at now, once it was applied
  const roll = shown ? assemblyRollup(shown, book, typed) : null;
  const money = (n) => (n == null ? "—" : formatMoney(n, "USD"));
  async function apply() {
    // the rows this replaces that the assembly does not bring back (by name): confirmed, never dropped silently
    const coming = new Set((chosen?.components || []).map((c) => String(c.item || "").trim().toLowerCase()));
    const gone = replacedRows(condition, chosen).filter((name) => !coming.has(String(name).trim().toLowerCase()));
    if (gone.length && !(await confirmDialog({ title: tx("Replace {{plural}} on {{v1}}?", { plural: plural(gone.length, "build-up row"), v1: condition.finish_tag || tx("this condition") }),
      body: <div><p style={{ margin: "0 0 6px" }}>{chosen?.name}{" "}{tx("replaces:")}</p><ul style={{ margin: 0, paddingLeft: 18 }}>{gone.map((g, i) => <li key={i}>{g}</li>)}</ul>
        <p className="ot-help" style={{ margin: "6px 0 0" }}>{tx("Rows a trade card measured stay. Undo puts the old rows back.")}</p></div>,
      confirmLabel: tx("Replace and apply") }))) return;
    try {
      const patch = assemblyPatch(condition, chosen, undefined, Object.fromEntries(Object.entries(inputs).filter(([name]) => !wallInputs.has(name))));
      onApply(patch);
      setErr("");
      // A component's own typed cost is this condition's price (scoped to its finish), so the estimate carries it.
      const typedCosts = (chosen.components || []).filter((c) => c.unit_cost != null && c.unit_cost !== "" && !c.cost_item_ref && !c.productivity_ref && c.item);
      if (projectId && condition.finish_tag) for (const c of typedCosts) {
        const labor = c.role === "labor" || c.cost_category === "labor";
        api.edit(projectId, labor ? "labor_override" : "finish_price", { fields: { label: c.item, [labor ? "rate" : "price"]: Number(c.unit_cost), finish_tags: [condition.finish_tag] } })
          .catch((e) => toast.error(tx("{{item}}: its assembly price was not saved — {{message}}", { item: c.item, message: e.message })));
      }
      toast.success(tx("{{name}} applied to {{v1}}: {{plural}}{{v2}}", { name: chosen.name, v1: condition.finish_tag || tx("this condition"), plural: plural(patch.buildup.length, "line"), v2: roll?.total ? " " + tx("· {{money}} per {{unit}}", { money: money(roll.total), unit: roll.unit }) : "" }), {
        key: `assembly-${condition.id}`,
        action: projectId ? { label: tx("See the new lines"), onClick: () => navigate(`/projects/${projectId}?highlight=${encodeURIComponent(condition.finish_tag || "")}#estimate`) } : null,
      });
    } catch (e) { setErr(e.message); }
  }
  return <div style={{ marginTop: 10 }}>
    {rows === null ? <p role="status" className="ot-help">{tx("Loading company assemblies…")}</p>
      : !rows.length && !listItems.length && !loadErr ? <p className="ot-help"><Tx k={"No assemblies or price list yet. <0>Import your price list or build an assembly in the Library</0>"} c={[<Link to={`/library?tab=assembly${projectId ? `&project=${encodeURIComponent(projectId)}` : ""}`} />]} />.</p>
      : <label className="ot-label">{tx("Price with")}<select className="ot-input" aria-label={tx("Company assembly")} value={selected} onChange={(e) => { setSelected(e.target.value); setLaborPick(undefined); setInputs(condition.params || {}); }}>
          <option value="">{tx("Choose an assembly or a price-list item…")}</option>
          {matches.length > 0 && <optgroup label={tx("Matches {{v1}}", { v1: condition.finish_tag || tx("this condition") })}>{matches.map((x) => <option key={`m-${x.id}`} value={`${LIST_PREFIX}${x.id}`}>{itemLabel(x)}</option>)}</optgroup>}
          {rows.length > 0 && <optgroup label={tx("Company assemblies")}>{rows.map((row) => <option key={row.id} value={row.id}>{row.name} · {row.trade || (flooringOn ? "flooring" : tx("no trade"))}</option>)}</optgroup>}
          {listItems.length > 0 && <optgroup label={tx("Your price list (material + its labor)")}>{listItems.map((x) => <option key={x.id} value={`${LIST_PREFIX}${x.id}`}>{itemLabel(x)}</option>)}</optgroup>}
        </select></label>}
    {chosen?.fromList && <p className="ot-help" style={{ marginTop: 4 }}>{listPriceNote(chosen, roll?.unit)}</p>}
    {/* several labor items could go with this material: one click picks it (trade check 2026-11-21) */}
    {chosen?.fromList && laborOptions.length > 1 && <div role="group" aria-label={tx("Labor for this material")} data-labor-choice style={{ display: "flex", flexWrap: "wrap", gap: 4, marginTop: 6, alignItems: "center" }}>
      <span className="ot-help" style={{ margin: 0 }}>{laborPick === undefined ? tx("Which labor goes with it?") : tx("Labor:")}</span>
      {laborOptions.slice(0, 6).map((x) => <button key={x.id} type="button" className="ot-btn ot-btn-sm" aria-pressed={laborPick === x.id} onClick={() => setLaborPick(x.id)}>
        {x.name} · {x.unit_cost == null ? tx("no price") : formatMoney(x.unit_cost, "USD")}/{x.unit || "ea"}</button>)}
      <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" aria-pressed={laborPick === ""} onClick={() => setLaborPick("")}>{tx("No labor")}</button>
    </div>}
    {loadErr && <p role="alert" style={{ color: "var(--c-danger)", fontSize: "var(--fs-s)" }}>{tx("Assemblies could not be loaded:")}{" "}{loadErr} <button type="button" className="ot-btn ot-btn-sm" onClick={refresh}>{tx("Retry")}</button></p>}
    {Object.entries(chosen?.parameter_definitions || {}).filter(([name]) => !wallInputs.has(name)).map(([name, definition]) => <label key={name} className="ot-label" style={{ display: "block", marginTop: 8 }}>{definition.label}{definition.unit !== "1" ? ` (${definition.unit})` : ""}{definition.required ? " · required" : ""}<input className="ot-input" type="number" min="0" aria-label={tx("Assembly parameter") + " " + name} value={inputs[name] ?? ""} onChange={event => setInputs(previous => ({ ...previous, [name]: event.target.value }))} /></label>)}
    {condition.drywall && <p className="ot-help">{tx("Sides, layers and board size come from the wall inputs below.")}</p>}
    {roll && <div className="ot-help" style={{ marginTop: 8, padding: "var(--sp-2)", border: "1px solid var(--ink-faint)", background: "var(--paper-bright)" }} aria-label={shown?.applied ? tx("What this condition prices at now") : tx("What this assembly prices at")}>
      <strong style={{ color: "var(--ink)" }}>{money(roll.total)} / {roll.unit}</strong> {" "}<Tx k={"= material <0/> + labor <1/> + other"} c={[money(roll.material), money(roll.labor)]} />{" "} {money(roll.other)}
      {roll.needsHeight ? <span style={{ color: "var(--c-warning)" }}>{" "}{tx("· enter this condition's wall height to price its wall surface")}</span>
        : roll.missing > 0 && <span style={{ color: "var(--c-warning)" }}> · {plural(roll.missing, "line")}{" "}{tx("with no cost yet")}</span>}
      <table style={{ width: "100%", marginTop: 6, fontSize: "var(--fs-xs)", borderCollapse: "collapse" }}>
        <thead><tr><th style={{ textAlign: "left" }}>{tx("Line it creates")}</th><th style={NUM}>{tx("Per")}{" "}{roll.unit}</th><th style={NUM}>{tx("Unit cost")}</th><th style={NUM}>$ / {roll.unit}</th></tr></thead>
        <tbody>{roll.rows.map((r, i) => <tr key={i} title={r.source}><td>{r.item} <span style={{ color: "var(--text-faint)" }}>· {r.category}</span></td><td style={NUM}>{fmtQty(r.qty)} {r.unit}</td><td style={NUM}>{r.unitCost == null ? "—" : money(r.unitCost)}</td><td style={NUM}>{money(r.perUnit)}</td></tr>)}</tbody>
      </table>
    </div>}
    {/* one row spanning the column: Apply fills it, the reload sits beside it as a square icon button of the same height */}
    <div style={{ display: "flex", gap: "var(--sp-2)", marginTop: "var(--sp-2)" }}>
      <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" disabled={!chosen} style={{ flex: 1, minWidth: 0, justifyContent: "center" }} onClick={apply}>{tx("Apply assembly")}</button>
      <button type="button" className="ot-btn ot-btn-sm" style={{ width: 30, padding: 0, justifyContent: "center", flexShrink: 0 }} onClick={refresh}
        aria-label={tx("Refresh the assembly list")} title={tx("Reload the company assemblies — picks up one you just added in the Library")}><Icon name="refresh" size={14} /></button>
    </div>
    {condition.trade && Object.entries(condition.params || {}).filter(([name]) => !wallInputs.has(name)).map(([name, value]) => <label key={condition.id + "-" + name + "-" + value} className="ot-label" style={{ display: "block", marginTop: 8 }}>{paramWord(name)}<input className="ot-input" aria-label={tx("Condition parameter") + " " + (isEnglish() ? name : paramWord(name))} type="number" min="0" defaultValue={value} onBlur={(e) => { const next = Number(e.target.value); if (!Number.isFinite(next) || next < 0 || e.target.value === "") { setErr(tx("Enter a non-negative parameter value.")); return; } onApply({ params: { ...condition.params, [name]: next }, ...(condition.parameter_metadata?.[name] ? { parameter_metadata: { ...condition.parameter_metadata, [name]: editedParameterMetadata(condition.parameter_metadata[name], value === next) } } : {}) }); setErr(""); }} /></label>)}
    {err && <p role="alert" style={{ color: "var(--c-danger)" }}>{err}</p>}
    {/* My conditions (backend/condition_library.py): a condition you set up or priced here is saved for your next
        project on the next save — this is the per-condition opt-out (turning it off removes the one it saved). */}
    {(["typed", "library"].includes(condition.created_via) || condition.assembly_id || (condition.buildup || []).some((r) => r.cost_item_ref)) &&
      <label className="ot-help" style={{ display: "flex", alignItems: "center", gap: "var(--sp-2)", marginTop: "var(--sp-2)", cursor: "pointer" }}>
        <input type="checkbox" checked={!condition.library_opt_out} onChange={(e) => onApply({ library_opt_out: e.target.checked ? undefined : true })} />
        {condition.library_opt_out ? tx("Not saved to my conditions") : tx("Saved to my conditions — one click on your next project")}
      </label>}
  </div>;
}
