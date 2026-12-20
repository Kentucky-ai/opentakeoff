import { useContext, useEffect, useRef, useState } from "react";
import { formatMoney } from "../lib/displayFormat.js";
import { reconcileEstimate, stepName } from "../lib/estimateGrid.js";
import { marginAsMarkup } from "../lib/setupModel.js";
import { Icon } from "../brand/icons.jsx";
import { DraftInput, LiveDraftContext } from "../pages/project/DraftField.jsx";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

// One field per rate, saved on blur; its error sits beside it and the rest of the stack stays editable (audit #33).
// `setting` (the model setting it edits, e.g. labor_margin_pct) makes it a live-draft field: while you type, another
// editor's saved change to the same rate shows beside it ("Robin changed this to 35") and your draft is kept
// (pages/project/DraftField.jsx; ops key model_setting:<setting>:value). The rates used to be live-draft fields before
// they moved into the Markups drawer (e2e estimate-live-fields).
export const shownRate = (v) => (v == null || !Number.isFinite(Number(v)) ? v : +Number(v).toFixed(4));

function Rate({ value: saved, label, max = 100, suffix = "%", onSave, disabled, setting = "" }) {
  const live = useContext(LiveDraftContext).enabled;   // the live-draft field only inside a collaborating project
  // shown to four decimals: a margin saved from a markup is exact (15 % markup = 13.043478260869565 % margin) and
  // leaving the field unchanged keeps the exact value (a blur that re-saved the shown 13.0435 would move the bid)
  const value = shownRate(saved);
  const typed = useRef(String(value ?? 0));
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [epoch, setEpoch] = useState(0);   // Discard remounts the field on the saved value
  async function save(raw) {
    const v = raw === "" ? 0 : Number(raw);
    if (!Number.isFinite(v) || v < 0 || v > max) { setErr(tx("Enter 0 to {{max}}.", { max })); return; }
    if (v === Number(value ?? 0) || v === Number(saved ?? 0)) { setErr(""); return; }
    setBusy(true); setErr("");
    try { await onSave(v); } catch (e) { setErr(e.message || tx("Could not save")); } finally { setBusy(false); }
  }
  const common = { className: `ewg-input${err ? " is-error" : ""}`, type: "text", inputMode: "decimal", "aria-label": label,
    disabled: disabled || busy, "aria-invalid": !!err,
    onChange: (e) => { typed.current = e.target.value; },
    onBlur: (e) => save(e.target.value.trim()), onKeyDown: (e) => { if (e.key === "Enter") e.currentTarget.blur(); } };
  return <span className="ems-rate">
    {setting && live
      ? <DraftInput key={epoch} {...common} entityKind="model_setting" entityId={setting} field="value" value={String(value ?? 0)} />
      : <PlainRate key={epoch} {...common} value={value} />}{suffix}
    {err && <span className="ewg-error" role="alert">{err} <button type="button" className="ewg-link" onClick={() => save(typed.current.trim())}>{tx("Retry")}</button>
      <button type="button" className="ewg-link" onClick={() => { typed.current = String(value ?? 0); setErr(""); setEpoch((n) => n + 1); }}>{tx("Discard")}</button></span>}
  </span>;
}

// the uncontrolled field outside a live project (it follows a saved value while not focused)
function PlainRate({ value, ...props }) {
  const ref = useRef(null);
  useEffect(() => { if (ref.current && document.activeElement !== ref.current) ref.current.value = value ?? 0; }, [value]);
  return <input ref={ref} {...props} defaultValue={value ?? 0} />;
}

const KIND = { cost: tx("added to cost"), margin: tx("margin"), tax: tx("tax"), sell: tx("markup"), round: tx("rounding") };
const ALL = 5;   // a step on every cost category is described by its basis, not a list
// i18n: translate values
const CATEGORY_WORDS = { material: "material", labor: "labor", equipment: "equipment", subcontract: "subcontract", other: "other" };
const catWord = (c) => (Object.hasOwn(CATEGORY_WORDS, c) ? tx(CATEGORY_WORDS[c]) : c);
const list = (cats) => {
  const w = cats.map(catWord);
  return w.length > 1 ? tx("{{list}} and {{last}}", { list: w.slice(0, -1).join(", "), last: w.at(-1) }) : w.join("");
};
// What a step's rate is taken of, in words: "material cost", "material sell", "direct cost", "running total".
export function baseWords(r) {
  const cats = (r.categories || []).filter((c) => c !== "travel");
  const every = cats.length >= ALL;
  if (r.kind === "round") return "";
  if (r.basis === "total") return tx("running total");
  if (r.kind === "cost" || r.kind === "margin" || r.basis === "cost") return every ? tx("direct cost") : tx("{{categories}} cost", { categories: list(cats) });
  return every ? tx("sell so far") : tx("{{categories}} sell", { categories: list(cats) });
}

/** The step in words a contractor checks against the figures beside it (P0-5, e2e round 2): a percentage is "of $X
 *  material cost"; a margin is figured on the selling price, "on $X labor cost → sells for $Y, line by line" (each
 *  line's cost ÷ (1 − m), to the cent, added up). */
export function stepWords(r, money) {
  if (r.settle) return { main: tx("The cents from showing each line to the cent") };
  if (r.kind === "round") return { main: r.rate ? tx("Up to the next {{money}}", { money: money(r.rate) }) : tx("Not rounded") };
  if (r.base == null) return { main: r.running == null ? tx("Applies once priced") : "" };
  // The engine figures each step from the printed figures (backend markup.py): a percentage is its rate × the base
  // beside it, to the cent; a margin prices each line, cost ÷ (1 − margin), to the cent, and sells for their sum — the
  // Labor / Materials figure on the proposal.
  if (r.kind === "margin") return { main: tx("on {{money}} {{base}}", { money: money(r.base), base: baseWords(r) }), then: r.sells != null && r.rate ? tx("→ sells for {{money}}, line by line", { money: money(r.sells) }) : "" };
  return { main: tx("of {{money}} {{base}}", { money: money(r.base), base: baseWords(r) }) };
}

// The bid total, built one step at a time in the order the pricing engine ran it (audit #36): direct cost, the steps
// added to cost, margins, tax, overhead, profit, bond and rounding, each with its rate, what it was taken of and its
// amount. Always open — it is the audit trail of the number on the proposal. The one tax control lives on the tax row
// (a rate, or a company tax jurisdiction that sets it). The order itself is customised in Bid settings ›
// Pricing controls › Advanced markup order.
export default function MarkupStack({ model, pricing, current, book, canEdit = true, onRates, onLaborOnly, onPricingMethod }) {
  const currency = pricing?.currency || model.currency || "USD";
  const money2 = (n) => formatMoney(n, currency);
  const money = (n) => (current && pricing ? money2(n) : "—");
  const signed = (n) => (current && pricing ? `${n < 0 ? "−" : "+"}${money2(Math.abs(n))}` : "—");
  // the screen's one reconciliation (lib/estimateGrid.js): line costs + every step = the bid total, to the cent, and the
  // running total ends on exactly the Bid total the title block, the footer and the proposal print
  const stack = reconcileEstimate(pricing, model);
  const taxes = book?.taxes || [];
  const jurisdiction = taxes.find((t) => t.id === model.tax_jurisdiction);
  const set = (field) => (v) => onRates({ [field]: v });
  const rows = pricing?.totals ? stack.rows : [];
  const hasRow = (id) => rows.some((r) => r.id === id);
  // profit, overhead and bond are always offered, even before a stack exists (an estimate never priced, or legacy totals)
  const missing = [["escalation", "Escalation", "escalation_pct", "cost"], ["equipment_margin", "Equipment margin", "equipment_margin_pct", "margin"],
    ["subcontract_margin", "Subcontract margin", "subcontract_margin_pct", "margin"], ["overhead", "Overhead", "overhead_pct", "sell"],
    ["contingency", "Contingency", "contingency_pct", "sell"], ["profit", "Profit", "profit_pct", "sell"], ["bond", "Bond", "bond_pct", "sell"]]
    .filter(([id]) => !hasRow(id)).map(([id, name, field, kind]) => ({ id, name, kind, rate: model[field] || 0, field, base: null, amount: 0, running: null }));
  return <section className="ot-card ems" data-estimate-section="markups" aria-labelledby="ems-title">
    <div className="ot-card-head"><div><h2 id="ems-title">{tx("How the bid total is built")}</h2>
      <p>{tx("Every markup in the order it is calculated. Each rate applies to the base beside it.")}</p></div></div>
    <div className="ot-card-body">
      <div className="ems-controls">
        <label className="ot-check"><input type="checkbox" checked={!!model.labor_only} disabled={!canEdit} onChange={(e) => onLaborOnly(e.target.checked)} />{tx("Labor only (owner supplies material)")}</label>
        <label className="ems-field">{tx("Pricing method")}
          <select className="ot-input" aria-label={tx("Pricing method for this project")} value={model.pricing_method || ""} disabled={!canEdit} onChange={(e) => onPricingMethod(e.target.value)}>
            <option value="">{tx("Company setting")}</option><option value="separate">{tx("Material cost + labor rate")}</option><option value="installed">{tx("Installed price per unit")}</option>
          </select></label>
      </div>
      <p className="ems-how"><Tx k={"A markup adds its rate of the figure beside it. A <0>margin</0> is figured on the selling price: <1>cost ÷ (1 − margin)</1>, so a 25% margin on <2/> sells for <3/>. Each line is figured to the cent, then the lines are added."} c={[<b />, <span className="ems-nowrap" />, money2(100), money2(133.33)]} /></p>
      <table className="ems-table">
        <colgroup><col className="ems-c-step" /><col className="ems-c-rate" /><col /><col className="ems-c-amt" /><col className="ems-c-run" /></colgroup>
        <thead><tr><th scope="col">{tx("Step")}</th><th scope="col" className="num">{tx("Rate")}</th><th scope="col">{tx("How it is figured")}</th><th scope="col" className="num">{tx("Adds")}</th><th scope="col" className="num">{tx("Running total")}</th></tr></thead>
        <tbody>
          <tr className="ems-sub"><td>{tx("Line costs")}</td><td /><td className="ems-how-cell"><span>{tx("Material, labor and other")}{stack.travel > 0 ? tx(", with {{money}} travel at cost", { money: money(stack.travel) }) : ""}</span></td>
            <td className="num">{money(stack.direct)}</td><td className="num">{money(stack.direct)}</td></tr>
          {[...rows.filter((r) => r.kind !== "round"), ...missing, ...rows.filter((r) => r.kind === "round")].map((r) => {
            const zero = !r.amount;
            const isTax = r.id === "tax";
            const kind = r.settle ? "" : KIND[r.kind] || r.kind;
            const words = current && pricing ? stepWords(r, money) : { main: r.settle ? "" : tx("Applies once priced") };
            const name = stepName(r);
            return <tr key={r.id} className={[zero && "is-zero", r.settle && "ems-settle"].filter(Boolean).join(" ") || undefined} data-step={r.id}>
              <td><span className="ems-name">{name}</span>{kind && !name.toLowerCase().includes(kind.toLowerCase()) && <span className="ems-kind">{kind}</span>}
                {isTax && taxes.length > 0 && <div><select className="ewg-select ems-juris" aria-label={tx("Tax jurisdiction")} disabled={!canEdit}
                  value={model.tax_jurisdiction || ""} onChange={(e) => onRates({ tax_jurisdiction: e.target.value })}>
                  <option value="">{tx("This project's rate")}</option>{taxes.map((t) => <option key={t.id} value={t.id}>{t.name} · {t.rate_pct}%</option>)}</select></div>}
              </td>
              <td className="num">{r.settle ? "" : r.kind === "round"
                ? (r.field && canEdit ? <Rate value={r.rate} label={tx("Round the bid up to")} max={1000000} suffix="" onSave={set(r.field)} setting={r.field} /> : r.rate ? money(r.rate) : "")
                : isTax && jurisdiction ? `${jurisdiction.rate_pct}%`
                : r.field && canEdit ? <Rate value={r.rate} label={tx("{{step}} rate", { step: name })} max={r.kind === "margin" ? 95 : 100} onSave={set(r.field)} setting={r.field} />
                : `${r.rate ?? 0}%`}
                {r.kind === "margin" && (() => { const mk = marginAsMarkup(r.rate); return mk && <div className="ems-markup" data-margin-markup="">
                  <span className="ot-help">= {mk.markup.toFixed(2)}{tx("% markup")}</span>
                  {mk.exactFor != null && r.field && canEdit && <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => set(r.field)(mk.exact)}
                    title={tx("Stored as {{rate}}% margin, which is {{markup2}}% markup", { rate: r.rate, markup2: mk.markup.toFixed(2) })}><Tx k={"Use exactly <0/>% markup"} c={[mk.exactFor]} /></button>}</div>; })()}</td>
              <td className="ems-how-cell"><span>{words.main}</span>{words.then && <span className="ems-then">{words.then}</span>}</td>
              <td className="num">{r.running == null && !r.amount ? "" : signed(r.amount)}</td>
              <td className="num">{r.running == null ? "" : money(r.running)}</td>
            </tr>;
          })}
          <tr className="ems-total"><td>{tx("Bid total")}</td><td /><td className="ems-how-cell"><span>{tx("Line costs and every step")}</span></td>
            <td className="num">{signed(stack.markups)}</td><td className="num">{money(stack.total)}</td></tr>
        </tbody>
      </table>
      {!pricing && <p className="ot-help"><Icon name="info" size={14} />{" "}{tx("Price the estimate to see each step's amount.")}</p>}
    </div>
  </section>;
}
