import { formatMoney } from "../lib/displayFormat.js";
import { blurNumber } from "../lib/numericInput.js";
import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { costResponsibility, estimateView } from "../lib/estimateView.js";
import { tx } from "../i18n/index.js";
import { toast } from "../lib/toast.js";
import { Tx } from "../i18n/Tx.jsx";
import { SubQuoteAddendaField } from "./AddendumMoney.jsx";

const CATEGORIES = ["labor", "material", "equipment", "subcontract", "other", "travel"];
const norm = (s) => String(s || "").trim().toLowerCase().replace(/\s+/g, " ");
const cell = { padding: 8, borderBottom: "1px solid var(--ink-faint)", textAlign: "left" };
const money = (n, currency = "USD") => formatMoney(n || 0, currency);
// A tax "marked up with it" is taken of cost and carried in the marked-up price, so it runs with the cost steps
// (backend markup.normalize_stack): choosing it moves the step before the margins; leaving it moves it after them.
const inCost = (s) => s.kind === "cost" || (s.kind === "tax" && s.basis === "cost_marked_up");
export function withBasis(stack, i, basis) {
  const step = { ...stack[i], basis }, rest = stack.filter((_, n) => n !== i);
  const at = inCost(step) ? rest.findIndex((s) => !inCost(s)) : rest.findIndex((s) => ["sell", "tax", "round"].includes(s.kind) && !inCost(s));
  const pos = at < 0 ? rest.length : at;
  return [...rest.slice(0, pos), step, ...rest.slice(pos)];
}

export default function EstimatingControls({ id, model, project = {}, priced, onModel, onPriced, onError }) {
  const [book, setBook] = useState(null);
  const [filters, setFilters] = useState({});
  useEffect(() => { setFilters({}); }, [id]);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [pending, setPending] = useState(false);
  const [failed, setFailed] = useState(null);
  const [err, setErr] = useState("");
  const [bookErr, setBookErr] = useState("");
  const [priceErr, setPriceErr] = useState("");
  const [editorVersion, setEditorVersion] = useState(0);
  const busy = useRef(false);
  const previewing = useRef(false);
  const failedSave = useRef(null);
  const scope = useRef(0);
  const bookRequest = useRef(0);
  const priceRequest = useRef(0);
  async function loadBook() {
    const token = ++bookRequest.current; setBookErr("");
    try { const next = await api.costbook(); if (token === bookRequest.current) setBook(next); }
    catch (e) { if (token === bookRequest.current) setBookErr(e.message); }
  }
  useEffect(() => {
    scope.current++; busy.current = false; previewing.current = false; failedSave.current = null;
    setBook(null); setPending(false); setPreviewBusy(false); setFailed(null); setErr(""); setPriceErr(""); loadBook();
    return () => { scope.current++; bookRequest.current++; priceRequest.current++; };
  }, [id]);
  async function refreshPrices(token = scope.current) {
    const request = ++priceRequest.current;
    try { const next = await api.pricedEstimate(id); if (token === scope.current && request === priceRequest.current) { onPriced(next); setPriceErr(""); } }
    catch (e) { if (token === scope.current && request === priceRequest.current) setPriceErr(e.message); }
  }
  async function persist(change) {
    if (busy.current) return;
    const token = scope.current; priceRequest.current++; busy.current = true; setPending(true); setErr("");
    try {
      const next = await api.edit(id, change.target, { fields: change.fields, ...(change.itemId ? { id: change.itemId } : {}) });
      if (token !== scope.current) return;
      onModel(next); failedSave.current = null; setFailed(null);
      if (priced) await refreshPrices(token);
    } catch (e) {
      if (token === scope.current) { failedSave.current = change; setFailed(change); setErr(e.message); }
    } finally { if (token === scope.current) { busy.current = false; setPending(false); } }
  }
  async function commit(target, fields, itemId) {
    if (busy.current) return;   // a failed save keeps its Retry/Discard; other controls stay editable (audit #33)
    await persist({ target, fields, itemId });
  }
  async function discard() {
    if (busy.current) return;
    const token = scope.current; busy.current = true; setPending(true);
    try {
      const next = await api.getModel(id);
      if (token !== scope.current) return;
      onModel(next); failedSave.current = null; setFailed(null); setErr(""); setEditorVersion((n) => n + 1);
      if (priced) await refreshPrices(token);
    } catch (e) { if (token === scope.current) setErr(e.message); }
    finally { if (token === scope.current) { busy.current = false; setPending(false); } }
  }
  if (!book) return <section className="ot-card" aria-label={tx("Pricing controls")}>
    <div className="ot-card-body">{bookErr ? <><p role="alert">{bookErr}</p><button className="ot-btn" onClick={loadBook}>{tx("Retry pricing library")}</button></> : <p role="status">{tx("Loading pricing controls…")}</p>}</div>
  </section>;
  const stack = model.markup_stack?.length ? model.markup_stack : priced?.default_markup_stack || priced?.legacy_markup_stack || [];
  const setStack = (next) => commit("markup", { markup_stack: next });
  async function customizeOrder() {
    if (previewing.current || busy.current) return;
    const token = scope.current;
    previewing.current = true;
    setPreviewBusy(true);
    try {
      const result = priced || await api.pricedEstimate(id);
      if (token !== scope.current) return;
      await setStack(result.default_markup_stack || result.legacy_markup_stack);
    } catch (e) { if (token === scope.current) onError(e.message); }
    finally { if (token === scope.current) { previewing.current = false; setPreviewBusy(false); } }
  }
  const currency = priced?.currency || model.currency || "USD";
  const view = priced ? estimateView(priced, model, project, filters) : null;
  const codes = [{ id: "", name: "Unassigned", code: "" }, ...book.cost_codes];
  const codeSelect = (value, change) => <select className="ot-input" aria-label={tx("Cost code")} value={codes.find((c) => c.id === value || c.code === value)?.id || ""} onChange={(e) => change(e.target.value)} style={{ minWidth: 150 }}>{codes.map((c) => <option key={c.id} value={c.id}>{c.code ? `${c.code} · ` : ""}{c.name}</option>)}</select>;
  return <>
    {err && <p role="alert" style={{ color: "var(--c-danger)" }}>{tx("Not saved:")}{" "}{err}</p>}
    {failed && <div style={{ display: "flex", gap: 8 }}>
      <button className="ot-btn" disabled={pending} onClick={() => persist(failedSave.current)}>{tx("Retry pricing save")}</button>
      <button className="ot-btn" disabled={pending} onClick={discard}>{tx("Discard pricing edit")}</button>
    </div>}
    {priceErr && <div><p role="alert">{priceErr}</p><button className="ot-btn" disabled={pending} onClick={() => refreshPrices()}>{tx("Refresh saved prices")}</button></div>}
    {pending && <p role="status">{tx("Saving pricing change…")}</p>}
    <fieldset key={editorVersion} disabled={pending || previewBusy} style={{ border: 0, padding: 0, margin: 0, minWidth: 0, display: "flex", flexDirection: "column", gap: 18 }}>
    <section className="ot-card">
      <div className="ot-card-head"><div><h2>{tx("Pricing controls")}</h2><p>{tx("Currency, measured units and the order markups are calculated in.")}</p></div></div>
      <div className="ot-card-body">
        <p className="ot-help">{tx("Tax (rate or jurisdiction) and every markup rate are set in Markups (the Markups figure in the totals bar opens them). The order they run in is set here.")}</p>
        <div className="ot-grid-2" style={{ marginTop: 14 }}>
          <label className="ot-label">{tx("Currency")}<input className="ot-input" aria-label={tx("Project currency")} maxLength={3} key={model.currency || "source"} defaultValue={model.currency || ""} placeholder={currency + " " + tx("· price source")} onBlur={(e) => { const value = e.target.value.trim().toUpperCase(); if (value !== (model.currency || "")) commit("markup", { currency: value }); }} /></label>
          <label className="ot-label">{tx("Measured units")}<select className="ot-input" aria-label={tx("Project measured units")} value={model.units_system || "imperial"} onChange={(e) => commit("markup", { units_system: e.target.value })}><option value="imperial">{tx("Imperial")}</option><option value="metric">{tx("Metric")}</option></select></label>
        </div>
        <p className="ot-help">{tx("Currency labels entered amounts; no exchange conversion. Measured display changes only; quoted quantities and unit prices keep their stated units.")}</p>
        <div className="ot-grid-2" style={{ marginTop: 14 }}>
          <label className="ot-label">{tx("Sales tax on materials")}<select className="ot-input" aria-label={tx("Estimate tax basis")} value={model.tax_basis || ""} onChange={(e) => commit("tax_basis", { value: e.target.value })}>
            <option value="">{tx("Company setting")}</option>
            <option value="sell">{tx("After markup (on the marked-up price)")}</option>
            <option value="cost_marked_up">{tx("Before markup (in the material price, no tax line)")}</option>
            <option value="cost">{tx("On cost, not marked up")}</option>
          </select></label>
          <label className="ot-label">{tx("Money rounding")}<select className="ot-input" aria-label={tx("Estimate money rounding")} value={model.rounding_method || ""} onChange={(e) => commit("rounding_method", { value: e.target.value })}>
            <option value="">{tx("Company setting")}</option>
            <option value="per_line">{tx("Each line to the cent")}</option>
            <option value="sheet">{tx("Like a spreadsheet: unrounded to the total")}</option>
            <option value="sheet_rows">{tx("Spreadsheet, printed rows add up to the bid")}</option>
          </select></label>
        </div>
        <details style={{ marginTop: 14 }}><summary>{tx("Advanced markup order")}</summary>
          <p className="ot-help">{tx("Cost steps run before margins. Tax can use cost or sell; rounding runs last.")}</p>
          {!model.markup_stack?.length && <button className="ot-btn ot-btn-sm" disabled={previewBusy} onClick={customizeOrder}>{previewBusy ? tx("Loading…") : tx("Customize order")}</button>}
          {model.markup_stack?.length > 0 && <>
            {stack.map((step, i) => <div key={step.id} style={{ padding: "8px 0", borderBottom: "1px solid var(--ink-faint)", display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
              <span className="ot-badge no-dot">{step.kind}</span><input className="ot-input" aria-label={tx("Markup name {{v1}}", { v1: i + 1 })} defaultValue={step.name} style={{ width: 180 }} onBlur={(e) => { if (e.target.value !== step.name) setStack(stack.map((s, n) => n === i ? { ...s, name: e.target.value } : s)); }} />
              <label>{step.kind === "round" ? tx("Round to") : tx("Rate %")}<input className="ot-input" aria-label={tx("Markup rate {{v1}}", { v1: i + 1 })} type="text" inputMode="decimal" defaultValue={step.kind === "round" ? step.round_to : step.rate_pct} style={{ width: 90 }} onBlur={(e) => { const field = step.kind === "round" ? "round_to" : "rate_pct", value = blurNumber(e, step[field], { min: 0, grouping: field === "round_to" }); if (value != null && value !== step[field]) setStack(stack.map((s, n) => n === i ? { ...s, [field]: value } : s)); }} /></label>
              {step.kind === "tax" || step.kind === "sell" ? <select className="ot-input" aria-label={tx("Markup basis {{v1}}", { v1: i + 1 })} style={{ width: 100 }} value={step.basis || "sell"} onChange={(e) => setStack(withBasis(stack, i, e.target.value))}><option value="cost">{tx("Cost")}</option><option value="sell">{tx("Sell")}</option>{step.kind === "tax" && <option value="cost_marked_up">{tx("Cost, marked up with it")}</option>}{step.kind !== "tax" && <option value="total">{tx("Running total")}</option>}</select> : null}
              {step.kind !== "round" && <details><summary>{tx("Categories")}</summary>{CATEGORIES.map((c) => <label key={c} style={{ marginRight: 10 }}><input type="checkbox" checked={(step.categories || CATEGORIES).includes(c)} onChange={(e) => setStack(stack.map((s, n) => n === i ? { ...s, categories: e.target.checked ? [...(s.categories || CATEGORIES), c] : (s.categories || CATEGORIES).filter((v) => v !== c) } : s))} />{c}</label>)}</details>}
              <button className="ot-btn ot-btn-sm" aria-label={tx("Move {{name}} up", { name: step.name })} disabled={i === 0 || step.kind === "round" || (step.kind !== "cost" && stack[i - 1]?.kind === "cost") || (["tax", "sell"].includes(step.kind) && stack[i - 1]?.kind === "margin")} onClick={() => { const next = [...stack]; [next[i - 1], next[i]] = [next[i], next[i - 1]]; setStack(next); }}>↑</button>
              <button className="ot-btn ot-btn-sm" aria-label={tx("Move {{name}} down", { name: step.name })} disabled={i === stack.length - 1 || stack[i + 1]?.kind === "round" || (step.kind === "cost" && stack[i + 1]?.kind !== "cost") || (step.kind === "margin" && ["sell", "tax"].includes(stack[i + 1]?.kind))} onClick={() => { const next = [...stack]; [next[i + 1], next[i]] = [next[i], next[i + 1]]; setStack(next); }}>↓</button>
              <button className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => setStack(stack.filter((_, n) => n !== i))}>{tx("Remove")}</button>
            </div>)}
            <div style={{ display: "flex", gap: 8, marginTop: 12 }}><button className="ot-btn ot-btn-sm" onClick={() => { const round = stack.filter((s) => s.kind === "round"), rest = stack.filter((s) => s.kind !== "round"); setStack([...rest, { id: `custom-${Date.now()}`, name: "Custom markup", kind: "sell", basis: "total", categories: CATEGORIES, rate_pct: 0 }, ...round]); }}>{tx("Add custom markup")}</button><button className="ot-btn ot-btn-sm" onClick={() => setStack([])}>{tx("Use standard order")}</button></div>
          </>}
        </details>
      </div>
    </section>
    {/* Folded to one line each while there is nothing in them (Estimate tab, 2026-10-23); the controls are one click in. */}
    <details className="ew-settings-group" open={(model.subcontract_quotes || []).length > 0}><summary>{tx("Subcontract quotes")}{" "}<small>{(model.subcontract_quotes || []).length ? `${model.subcontract_quotes.length} quote${model.subcontract_quotes.length === 1 ? "" : "s"}` : "none"}</small></summary>
    <section className="ot-card"><div className="ot-card-head"><div><h2>{tx("Subcontract quotes")}</h2><p>{tx("Compare vendors by package and select one quote for the bid.")}</p></div></div><div className="ot-card-body" style={{ overflowX: "auto" }}>
      {(model.subcontract_quotes || []).map((q) => <div key={q.id} style={{ display: "flex", gap: 8, marginBottom: 10, alignItems: "center", flexWrap: "wrap" }}>
        <input aria-label={tx("Subcontract package")} className="ot-input" defaultValue={q.package} style={{ width: 180 }} onBlur={(e) => e.target.value !== q.package && commit("sub_quote_update", { package: e.target.value }, q.id)} />
        <input aria-label={tx("Subcontract vendor")} className="ot-input" defaultValue={q.vendor} placeholder={tx("Vendor")} style={{ width: 180 }} onBlur={(e) => e.target.value !== q.vendor && commit("sub_quote_update", { vendor: e.target.value }, q.id)} />
        <input aria-label={tx("Subcontract amount")} className="ot-input" type="text" inputMode="decimal" defaultValue={q.amount ?? ""} placeholder={tx("Quote amount")} style={{ width: 130 }} onBlur={(e) => { const blank = e.target.value.trim() === ""; const value = blank ? null : blurNumber(e, q.amount ?? "", { min: 0 }); if (!blank && value == null) { toast.error(tx("Enter the quote amount as a number, like 1250.50 or 1250,50.")); return; } if (value !== q.amount) commit("sub_quote_update", { amount: value }, q.id); }} />
        {codeSelect(q.cost_code, (v) => commit("sub_quote_update", { cost_code: v }, q.id))}
        <SubQuoteAddendaField projectId={id} quote={q} onSave={(v) => commit("sub_quote_update", { addenda: v }, q.id)} />
        <label><input type="radio" name={`package-${q.package}`} checked={!!q.selected} onChange={() => commit("sub_quote_select", {}, q.id)} />{tx("Selected")}</label><label><input type="checkbox" checked={q.taxable !== false} onChange={(e) => commit("sub_quote_update", { taxable: e.target.checked }, q.id)} />{tx("Taxable")}</label>
        <button className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => commit("sub_quote_delete", {}, q.id)}>{tx("Remove")}</button>
      </div>)}
      <button className="ot-btn ot-btn-sm" onClick={() => commit("sub_quote_add", { package: `Package ${(model.subcontract_quotes || []).length + 1}`, vendor: "", amount: null }, `sq-${Date.now().toString(36)}`)}>{tx("Add quote")}</button>
    </div></section></details>
    {priced && <details className="ew-settings-group" data-estimate-section="crews" open={!!priced.totals.crew_hours}><summary>{tx("Labor hours & crews")}{" "}<small>{priced.totals.crew_hours ? `${priced.totals.crew_hours} crew-hours` : tx("no crews set")}</small></summary><section className="ot-card"><div className="ot-card-head"><div><h2>{tx("Labor hours & crews")}</h2><p>{priced.totals.crew_hours || 0} {" "}<Tx k={"crew-hours · <0/> worker-hours · <1/> crew-days (8 hours per day)"} c={[priced.totals.worker_hours || 0, priced.totals.crew_days || 0]} /></p></div></div><div className="ot-card-body" style={{ overflowX: "auto" }}>
      <table style={{ width: "100%", fontSize: 12 }}><thead><tr>{["Labor line", "Qty", "Crew", "Units / crew-hour", "Hours", "Cost"].map((h) => <th key={h} style={cell}>{h}</th>)}</tr></thead><tbody>{priced.lines.filter((l) => l.role === "labor" && !l.addon).map((l) => {
        const binding = model.labor_bindings?.[l.id] || model.labor_bindings?.[norm(l.item)] || {};
        return <tr key={l.id}><td style={cell}>{l.item}</td><td style={cell}>{l.qty ?? "—"} {l.unit}</td><td style={cell}><select className="ot-input" aria-label={tx("Crew for {{item}}", { item: l.item })} value={binding.crew_id || ""} onChange={(e) => commit("labor_binding", e.target.value ? { label: l.item, crew_id: e.target.value, units_per_hour: l.units_per_hour || null, unit: l.production_unit || l.unit } : { label: l.item, clear: true }, l.id)}><option value="">{tx("Company default / unit rate")}</option>{book.crews.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></td><td style={cell}><input className="ot-input" aria-label={tx("Productivity for {{item}}", { item: l.item })} key={`${l.id}-${l.units_per_hour || ""}`} type="number" min="0.001" step="any" defaultValue={binding.units_per_hour ?? l.units_per_hour ?? ""} onBlur={(e) => e.target.value && Number(e.target.value) !== l.units_per_hour && commit("labor_binding", { label: l.item, units_per_hour: Number(e.target.value), crew_id: binding.crew_id || l.crew_id, unit: l.production_unit || l.unit }, l.id)} /><div className="ot-help">{l.production_unit || l.unit}{" "}{tx("/ crew-hour")}</div></td><td style={cell}>{l.hours == null ? "—" : Number(l.hours.toFixed(3))}</td><td style={cell}>{costResponsibility(l) || (l.extended == null ? tx("Unpriced") : money(l.extended, currency))}</td></tr>;
      })}</tbody></table>
    </div></section></details>}
    {priced && <details className="ew-settings-group"><summary>{tx("Categories & cost codes")}{" "}<small>{view.costCodes.filter((c) => c !== "Unassigned").length ? tx("{{length}} cost code(s) assigned", { length: view.costCodes.filter((c) => c !== "Unassigned").length }) : "none assigned"}</small></summary><section className="ot-card"><div className="ot-card-head"><div><h2>{tx("Categories & cost codes")}</h2><p>{tx("Direct component costs for this view. Bid-level travel, freight and markups remain in the complete estimate.")}</p></div></div><div className="ot-card-body" style={{ overflowX: "auto" }}>
      <div style={{ display: "flex", gap: 12, flexWrap: "wrap", marginBottom: 12 }}>
        <label>{tx("Work package")}<select className="ot-input" aria-label={tx("Estimate work package")} value={filters.packageId || ""} onChange={e => setFilters(f => ({ ...f, packageId: e.target.value }))}><option value="">{tx("All work packages")}</option>{view.packages.map(p => <option key={p.id} value={p.id}>{p.label}</option>)}</select></label>
        <label>{tx("Category")}<select className="ot-input" aria-label={tx("Estimate category")} value={filters.category || ""} onChange={e => setFilters(f => ({ ...f, category: e.target.value }))}><option value="">{tx("All categories")}</option>{CATEGORIES.map(c => <option key={c}>{c}</option>)}</select></label>
        <label>{tx("Cost code")}<select className="ot-input" aria-label={tx("Estimate cost code")} value={filters.costCode || ""} onChange={e => setFilters(f => ({ ...f, costCode: e.target.value }))}><option value="">{tx("All cost codes")}</option>{view.costCodes.map(c => <option key={c}>{c}</option>)}</select></label>
        <span style={{ alignSelf: "end" }}>{view.rows.length} {" "}<Tx k={"of <0/> lines · direct cost <1/> · <2/> unpriced · <3/> missing quantity"} c={[view.totalRows, money(view.directCost, currency), view.unpriced, view.missingQuantity]} /></span>
      </div>
      <div style={{ display: "flex", gap: 16, flexWrap: "wrap", marginBottom: 12 }}>{Object.entries(view.byCategory).map(([c, v]) => <span key={c}>{c}: <b>{money(v, currency)}</b></span>)}</div>
      <table style={{ width: "100%", fontSize: 12 }}><thead><tr><th style={cell}>{tx("Line / quantity path")}</th><th style={cell}>{tx("Category")}</th><th style={cell}>{tx("Cost code")}</th><th style={cell}>{tx("Cost")}</th></tr></thead><tbody>{view.rows.map((l) => <tr key={l.id}><td style={cell}>{l.item}<div style={{ fontSize: 11, color: "var(--ink-muted)" }}>{l.package_label}{" "}{tx("· declared")}{" "}{l.scope_ownership.replaceAll("_", " ")}</div>{l.quantity_path && <details><summary>{tx("Quantity and cost path")}</summary><p>{l.quantity_path.rationale}</p><p><Tx k={"Basis quantity: <0/> (<1/>) · waste: <2/>% · coverage: <3/> · order: <4/> <5/> · rate:"} c={[l.quantity_path.net_basis ?? "—", l.quantity_path.basis || "unstated", l.quantity_path.waste_pct * 100, l.quantity_path.coverage ?? "—", l.quantity_path.purchase_quantity ?? "—", l.quantity_path.purchase_unit]} />{" "} {costResponsibility(l) || (l.unit_price == null ? tx("Unpriced") : money(l.unit_price, currency))} / {l.unit}</p>{l.hours != null && <p><Tx k={"Labor: <0/> hours · <1/> units per crew-hour"} c={[l.hours, l.units_per_hour ?? "—"]} /></p>}</details>}{l.rate_issue && <p role="status">{l.rate_issue}</p>}{l.formula_issue && <p role="status">{l.formula_issue}</p>}{l.responsibility_pending ? <p role="status">{l.scope_issue}</p> : l.by_others ? <p role="status">{tx("Excluded from contractor costs and purchase orders.")}</p> : l.scope_ownership === "owner_furnished" && <p role="status">{tx("This package excludes owner-supplied materials. Other components keep their existing cost rules.")}</p>}</td><td style={cell}>{l.cost_category}</td><td style={cell}>{codeSelect(l.cost_code, (v) => commit("cost_code_override", { cost_code: v }, l.id))}</td><td style={cell}>{costResponsibility(l) || (l.extended == null ? tx("Unpriced") : money(l.extended, currency))}</td></tr>)}</tbody></table>
      <div style={{ display: "flex", gap: 16, flexWrap: "wrap", marginTop: 12 }}>{Object.entries(view.byCode).map(([c, v]) => <span key={c}>{book.cost_codes.find((row) => row.id === c || row.code === c)?.name || c}: <b>{money(v, currency)}</b></span>)}</div>
    </div></section></details>}
    </fieldset>
  </>;
}
