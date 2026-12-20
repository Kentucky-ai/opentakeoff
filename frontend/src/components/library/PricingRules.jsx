// Library → 08 Pricing rules (docs/ui-rewrite/redesign-v2.md §3.6, §2 G-007): the company's markups as ONE ordered
// stack, in the order the estimate applies them, with a worked example priced by the estimate's own math
// (POST /api/library/pricing/example → pricing._legacy_rollup / the markup stack). These are the same company settings
// (Settings › default_*_pct) that company setup edits — one place, read and written through the same API — and every new
// estimate starts from them; a saved estimate keeps its own. Tax jurisdictions sit at the bottom.
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";
import { api } from "../../api.js";
import { formatMoney } from "../../lib/displayFormat.js";
import { pctLabel } from "../../lib/setupModel.js";
import { toast } from "../../lib/toast.js";
import { marginToMarkup } from "../../lib/libraryItems.js";
import CostbookPanel from "../CostbookPanel.jsx";
import { SectionHead, TableSkeleton } from "./parts.jsx";
import { tx } from "../../i18n/index.js";
import { Tx } from "../../i18n/Tx.jsx";

// the stack, top to bottom, as pricing.py applies it
export const STACK = [
  { key: "default_freight_rate_pct", name: tx("Materials handling"), on: tx("On {{base}}.", { base: tx("material cost") }), how: tx("Added to material cost before its margin (freight, handling).") },
  { key: "default_material_margin_pct", name: tx("Material margin"), on: tx("On {{base}}.", { base: tx("material cost + handling") }), how: tx("Gross margin: bid = cost ÷ (1 − margin)."), margin: true },
  { key: "default_labor_margin_pct", name: tx("Labor margin"), on: tx("On {{base}}.", { base: tx("labor cost") }), how: tx("Gross margin: bid = cost ÷ (1 − margin)."), margin: true },
  { key: "default_tax_rate_pct", name: tx("Sales tax"), on: tx("On {{base}}.", { base: tx("marked-up material") }), how: tx("On the material bid, not on labor.") },
  { key: "default_overhead_pct", name: tx("Overhead"), on: tx("On {{base}}.", { base: tx("direct cost") }), how: tx("Labor + material cost, carried at cost (not margined, not taxed).") },
  { key: "default_contingency_pct", name: tx("Contingency"), on: tx("On {{base}}.", { base: tx("direct cost") }), how: tx("Labor + material cost.") },
  { key: "default_profit_pct", name: tx("Profit"), on: tx("On {{base}}.", { base: tx("everything above") }), how: tx("On the bid so far.") },
  { key: "default_bond_pct", name: tx("Bond"), on: tx("On {{base}}.", { base: tx("everything above") }), how: tx("Prices the bid it guarantees.") },
];
const AMOUNT = { default_freight_rate_pct: "freight", default_material_margin_pct: "material_margin", default_labor_margin_pct: "labor_margin",
  default_tax_rate_pct: "tax", default_overhead_pct: "overhead", default_contingency_pct: "contingency", default_profit_pct: "profit", default_bond_pct: "bond" };

/** The amount each step adds, from the example's totals. */
export function stepAmounts(t = {}) {
  const profit = Number(t.profit) || 0;
  return {
    freight: Number(t.freight) || 0,
    material_margin: (Number(t.hard_material_bid) || 0) - (Number(t.hard_material_cost) || 0),
    labor_margin: (Number(t.labor_bid) || 0) - (Number(t.labor_cost) || 0),
    tax: Number(t.tax) || 0, overhead: Number(t.overhead) || 0, contingency: Number(t.contingency) || 0,
    profit: Math.abs(profit) < 0.005 ? 0 : profit, bond: Number(t.bond) || 0,
  };
}

export default function PricingRules({ canEdit, book, setBook, reloadBook, bookError, onRetryBook, currency = "USD" }) {
  const money = (v) => formatMoney(v, currency);
  const [saved, setSaved] = useState(null), [draft, setDraft] = useState(null);
  const [sample, setSample] = useState({ material: "6000", labor: "4000" });
  const [example, setExample] = useState(null), [busy, setBusy] = useState(false), [err, setErr] = useState("");
  const ticket = useRef(0);
  useEffect(() => { api.getSettings().then((s) => { setSaved(s); setDraft(pick(s)); }).catch((e) => setErr(e.message)); }, []);
  useEffect(() => {
    if (!draft) return undefined;
    const mine = ++ticket.current;
    const h = setTimeout(() => {
      api.pricingExample({ material: Number(sample.material) || 0, labor: Number(sample.labor) || 0, markups: numeric(draft) })
        .then((r) => { if (mine === ticket.current) setExample(r); }).catch((e) => { if (mine === ticket.current) setExample({ error: e.message }); });
    }, 200);
    return () => clearTimeout(h);
  }, [draft, sample]);
  const dirty = saved && draft && STACK.some((s) => Number(draft[s.key]) !== Number(saved[s.key]));
  const amounts = useMemo(() => stepAmounts(example?.totals), [example]);
  const cost = (Number(sample.material) || 0) + (Number(sample.labor) || 0);
  async function save() {
    const bad = STACK.find((s) => draft[s.key] === "" || !Number.isFinite(Number(draft[s.key])) || Number(draft[s.key]) < 0 || Number(draft[s.key]) > (s.margin ? 95 : 100));
    if (bad) { setErr(tx("{{name}} must be a percentage between 0 and {{v1}}.", { name: bad.name, v1: bad.margin ? 95 : 100 })); return; }
    setBusy(true); setErr("");
    try {
      const next = await api.saveSettings(numeric(draft));
      setSaved(next); setDraft(pick(next));
      toast.success(tx("Pricing rules saved. New estimates start from them; saved estimates keep their own."));
    } catch (e) { setErr(e.message); }
    setBusy(false);
  }
  let running = cost;
  return (
    <div className="lib-pricing">
      <SectionHead number="08" title={tx("Pricing rules")} lead={tx("One ordered stack: every new estimate starts from these company markups, applied top to bottom. Change a rate and the example re-prices with the estimate's own math.")}>
        {canEdit && <button type="button" className="ot-btn" disabled={!dirty || busy} onClick={() => setDraft(pick(saved))}>{tx("Discard")}</button>}
        {canEdit && <button type="button" className="ot-btn ot-btn-primary" disabled={!dirty || busy} onClick={save}>{busy ? tx("Saving…") : dirty ? tx("Save pricing rules") : tx("Saved")}</button>}
      </SectionHead>
      {err && <p className="ciw-error" role="alert">{err}</p>}
      {!draft ? <TableSkeleton rows={8} label={tx("Loading pricing rules")} /> : (
        <div className="lib-pricing-grid">
          <div className="set-table-wrap">
            <table className="set-table lib-stack" aria-label={tx("Markup stack")}>
              <thead><tr><th data-num="">{tx("Step")}</th><th>{tx("Markup")}</th><th data-num="">{tx("Rate")}</th><th data-num="">{tx("On")}{" "}{money(cost)}</th><th data-num="">{tx("Running")}</th></tr></thead>
              <tbody>
                <tr data-group=""><td data-num="">00</td><td colSpan={2}><b>{tx("Cost")}</b><span className="lib-stack-how"><Tx k={"Material <0/> + labor"} c={[money(Number(sample.material) || 0)]} />{" "} {money(Number(sample.labor) || 0)}</span></td><td data-num="" /><td data-num="">{money(cost)}</td></tr>
                {STACK.map((s, i) => {
                  const add = amounts[AMOUNT[s.key]] || 0;
                  running += add;
                  const v = draft[s.key];
                  return (
                    <tr key={s.key}>
                      <td data-num="">{String(i + 1).padStart(2, "0")}</td>
                      <td><b>{s.name}</b><span className="lib-stack-how">{s.on} {s.how}{s.margin && Number(v) > 0 ? " " + tx("{{pctLabel}} % margin = {{marginToMarkup}} % markup.", { pctLabel: pctLabel(v), marginToMarkup: marginToMarkup(v) }) : ""}</span></td>
                      <td data-num=""><span className="lib-pct"><input className="ot-input lib-num lib-rate" inputMode="decimal" aria-label={tx("{{name}} %", { name: s.name })} value={v} disabled={!canEdit}
                        onChange={(e) => setDraft((d) => ({ ...d, [s.key]: e.target.value }))} /> %</span></td>
                      <td data-num="">{add ? `+ ${money(add)}` : tx("No charge")}</td>
                      <td data-num="">{money(running)}</td>
                    </tr>
                  );
                })}
                <tr data-group=""><td data-num="">{String(STACK.length + 1).padStart(2, "0")}</td><td colSpan={2}><b>{tx("Rounding")}</b><span className="lib-stack-how"><Tx k={"Set per estimate template — <0>09 Templates › Estimate</0>"} c={[<Link to="/library?tab=estimate" />]} /></span></td><td data-num="" /><td data-num="" /></tr>
              </tbody>
              <tfoot><tr><td /><td colSpan={2}>{tx("Bid")}</td><td data-num="">{example?.totals ? tx("{{v12}} % of the bid is markup", { v12: (((example.totals.bid_total - cost) / (example.totals.bid_total || 1)) * 100).toFixed(1) }) : ""}</td><td data-num="">{example?.totals ? money(example.totals.bid_total) : tx("Pricing…")}</td></tr></tfoot>
            </table>
          </div>
          <aside className="lib-example" aria-label={tx("Worked example")}>
            <h2 className="set-h">{tx("Worked example")}</h2>
            <div className="lib-example-in">
              <label className="lib-f"><span>{tx("Material cost")}</span><input className="ot-input lib-num" inputMode="decimal" value={sample.material} onChange={(e) => setSample((s) => ({ ...s, material: e.target.value }))} /></label>
              <label className="lib-f"><span>{tx("Labor cost")}</span><input className="ot-input lib-num" inputMode="decimal" value={sample.labor} onChange={(e) => setSample((s) => ({ ...s, labor: e.target.value }))} /></label>
            </div>
            <p className="lib-example-out">{money(cost)} {" "}<Tx k={"cost <0/> <1/> bid"} c={[<span aria-hidden="true">→</span>, <b>{example?.totals ? money(example.totals.bid_total) : "…"}</b>]} /></p>
            {example?.error && <p className="ciw-error">{example.error}</p>}
            <p className="ciw-muted"><Tx k={"Margin is a share of the price, markup a share of the cost: a 30 % margin is a 42.86 % markup (<0/> cost →"} c={[money(10000)]} />{" "} {money(14285.71)}).</p>
            <h3 className="lib-insp-h">{tx("Where these apply")}</h3>
            <ul className="lib-scope">
              <li><Tx k={"<0>Company</0> — this stack, for every new estimate."} c={[<b />]} /></li>
              <li><Tx k={"<0>Estimate template</0> — can set its own rates (09 Templates › Estimate)."} c={[<b />]} /></li>
              <li><Tx k={"<0>Project</0> — the estimate's own markups, set on the project; a saved estimate keeps its own."} c={[<b />]} /></li>
            </ul>
            <p className="ciw-muted"><Tx k={"Pricing method: <0/>. Change it in <1>Settings › Company</1>"} c={[saved?.pricing_method === "installed" ? tx("installed prices ({{v1}} % margin, {{v2}} % tax)", { v1: saved.installed_margin_pct || 0, v2: saved.installed_tax_pct || 0 }) : tx("material and labor priced separately"), <Link to="/library#company" />]} />.</p>
          </aside>
        </div>
      )}
      <CostbookPanel kinds={["taxes"]} canEdit={canEdit} book={book} setBook={setBook} reload={reloadBook} loadError={bookError} onRetry={onRetryBook} currency={currency} embedded />
    </div>
  );
}

const pick = (s) => Object.fromEntries(STACK.map((x) => [x.key, String(s?.[x.key] ?? 0)]));
const numeric = (d) => Object.fromEntries(Object.entries(d).map(([k, v]) => [k, Number(v) || 0]));
