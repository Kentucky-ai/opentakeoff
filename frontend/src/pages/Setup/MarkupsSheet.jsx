// G-007 Markups & tax: ONE ordered stack, in the order every new estimate applies it (backend markup.default_stack):
// waste on quantities → labor burden in the loaded rate → materials handling → labor and material margins → sales tax
// → overhead → contingency → profit → bond → rounding. Margin vs markup is a toggle with the difference explained; the
// admin minimum margin is a guard readiness warns on. The preview is the real engine run on $10,000 of cost
// (POST /company/setup/markup-example), so the example can never disagree with a bid. Tax and profit live here and
// only here (audit area 1 #2/#3: tax in four places, profit missing from Settings).
import { useEffect, useRef, useState } from "react";
import { api } from "../../api.js";
import { formatMoney } from "../../lib/displayFormat.js";
import { MARKUP_KEYS, marginToMarkup, markupBasisSwitch, markupErrors, markupPatch, exampleStepLabel, regionById, savedMarkupBasis, savedMarkupExact, savedMarkupValue, STACK } from "../../lib/setupModel.js";
import { toast } from "../../lib/toast.js";
import { companyDoes } from "../../lib/companyTrades.js";
import { Field, Segmented, SetupSheet, SheetFoot, SheetSkeleton, UnitInput, useSheetDraft } from "./parts.jsx";
import { saveSettings } from "./setupStore.js";
import { tx } from "../../i18n/index.js";
import { Tx } from "../../i18n/Tx.jsx";

const str = (v) => (v == null ? "" : String(v));
const TAX = "default_tax_rate_pct";
// Sales tax is the company's own number: it shows blank until the company has saved one (the server default is 0, so a blank is
// never presented as theirs; the region names the tax as a hint, not a value). Blank saves as no tax, so what the
// sheet shows is exactly what new estimates apply (e2e P2).
// How the company figures tax, rounds money and treats waste on a tile layout (backend settings.CHOICES). Every
// company does these differently; the defaults are the common way, and each label says what it does to a number.
const methodsOf = (d) => ({ tax_basis: d.tax_basis || "sell", rounding_method: d.rounding_method || "per_line", tile_waste_rule: d.tile_waste_rule || "larger" });
const TAX_BASIS = [
  { value: "sell", label: tx("After markup"), title: tx("Tax on the marked-up material price: 100 of cost at 30 % margin and 6 % tax sells for 151.43") },
  { value: "cost_marked_up", label: tx("Before markup"), title: tx("Tax on material cost, marked up with it: the same 151.43, carried inside the material price with no separate tax line") },
  { value: "cost", label: tx("On cost, not marked up"), title: tx("Tax on material cost, added at cost: 100 of cost at 30 % margin and 6 % tax sells for 148.86") },
];
const ROUNDING = [
  { value: "per_line", label: tx("Each line to the cent"), title: tx("Every line is rounded; sections are the sums of their lines") },
  { value: "sheet", label: tx("Like a spreadsheet"), title: tx("Quantities and prices carried unrounded to the total; each figure rounded once") },
  { value: "sheet_rows", label: tx("Spreadsheet, rows add up"), title: tx("Line costs to the cent, each proposal row rounded once, the bid is the sum of the rows") },
];
const TILE_WASTE = [
  { value: "larger", label: tx("Layout or waste %, whichever is more") },
  { value: "layout", label: tx("Layout only") },
];
const fromSaved = (s, saved = null, basis = savedMarkupBasis(s)) => ({
  pricing_method: s.pricing_method || "separate", basis,
  tax_basis: s.tax_basis || "sell", rounding_method: s.rounding_method || "per_line", tile_waste_rule: s.tile_waste_rule || "larger",
  // A saved list fetched before this sheet's own save does not name the tax yet (test 2026-11-21 ISSUE-01: 6 % saved,
  // sheet read "Not set"). The server default is 0, so a nonzero rate in settings is always the company's own.
  values: Object.fromEntries(MARKUP_KEYS.map((k) => [k, k === TAX && saved && !saved.includes(TAX) && !(Number(s[k]) > 0) ? "" : savedMarkupValue(k, str(s[k]), basis)])),
  min_margin_pct: str(s.min_margin_pct), installed_margin_pct: str(s.installed_margin_pct), installed_tax_pct: str(s.installed_tax_pct),
  // the margins the labor and material figures stand for (they show rounded): saved untouched, they stay exact
  exact: savedMarkupExact(s, basis),
});

export default function MarkupsSheet({ flow }) {
  const s = flow.settings;
  const [d, update, draft] = useSheetDraft("markups", () => fromSaved(s || {}, flow.view?.saved_markups || null), !!s);
  // blank tax = no tax, in the example and when saved
  const patchOf = (values, basis, exact) => ({ ...markupPatch(values, basis, exact), ...(values[TAX] === "" || values[TAX] == null ? { [TAX]: 0 } : {}) });
  const [busy, setBusy] = useState(false);
  const [example, setExample] = useState(null);
  const [found, setFound] = useState(null);
  const [reading, setReading] = useState(false);
  const [wasteOffer, setWasteOffer] = useState(null);   // { from, to, count }: the saved conditions still at the old default waste
  async function answerWaste(apply) {
    const o = wasteOffer; setWasteOffer(null);
    if (apply) {
      try {
        const r = await api.libraryWasteDefaultApply(o.from, o.to);
        toast(tx("{{to}}% waste applied to {{countN}} condition{{v1}}.", { to: o.to, countN: r.count, v1: r.count === 1 ? "" : "s" }), { tone: "positive", key: "waste-default",
          action: { label: tx("Undo"), onClick: () => api.libraryWasteDefaultUndo(r.ids, o.from, o.to).then(() => toast(tx("Waste put back."), { tone: "info" })).catch((e) => toast(e.message, { tone: "danger" })) } });
      } catch (e) { toast(e.message, { tone: "danger", key: "waste-default" }); }
    }
    await flow.done("markups");
  }
  const fileRef = useRef(null);
  const currency = s?.currency || "USD";
  const region = regionById(s?.company_region);
  const errs = d ? markupErrors(d.values, d.basis, d.min_margin_pct) : {};
  const installed = d?.pricing_method === "installed";

  // the live example, debounced: the engine on $6,000 material + $4,000 labor with what is typed now
  const sig = d ? JSON.stringify([d.values, d.basis, d.pricing_method, d.installed_margin_pct, d.installed_tax_pct, d.tax_basis, d.rounding_method]) : "";
  useEffect(() => {
    if (!d || Object.keys(errs).length) return undefined;
    const t = setTimeout(() => {
      api.markupExample({ ...patchOf(d.values, d.basis, d.exact), pricing_method: d.pricing_method, ...methodsOf(d),
        installed_margin_pct: Number(d.installed_margin_pct || 0), installed_tax_pct: Number(d.installed_tax_pct || 0) })
        .then(setExample).catch(() => {});
    }, 220);
    return () => clearTimeout(t);
  }, [sig]);   // eslint-disable-line react-hooks/exhaustive-deps

  function setBasis(b) {
    if (!d || b === d.basis) return;
    // the figures shown round to two places; the switch keeps the margin each stands for, so saving never moves the bid
    const { values, exact } = markupBasisSwitch(d.values, d.basis, b, d.exact);
    update({ basis: b, values, exact });
  }
  async function readOld(file) {
    if (!file) return;
    setReading(true);
    try {
      const r = await api.setupImport(file);
      setFound(r);
      const values = { ...d.values };
      for (const [k, v] of Object.entries(r.markups || {})) values[k] = String(d.basis === "markup" && STACK.find((x) => x.key === k)?.margin ? marginToMarkup(v.value) : v.value);
      update({ values });
      const n = Object.keys(r.markups || {}).length;
      toast(n ? tx("Read {{n}} markup{{v1}} from {{file}}. Check them, then save.", { n, v1: n === 1 ? "" : "s", file: r.file }) : tx("{{file}} prints no labeled percentages. Type your own.", { file: r.file }), { tone: n ? "positive" : "info" });
    } catch (e) { toast(e.message, { tone: "danger" }); }
    setReading(false);
  }
  async function save() {
    if (Object.keys(errs).length) { document.querySelector(".setup-stack [aria-invalid='true']")?.focus(); return; }
    setBusy(true);
    try {
      await saveSettings({ ...patchOf(d.values, d.basis, d.exact), pricing_method: d.pricing_method, ...methodsOf(d),
        ...(d.min_margin_pct !== "" ? { min_margin_pct: Number(d.min_margin_pct) } : {}),
        ...(installed ? { installed_margin_pct: Number(d.installed_margin_pct || 0), installed_tax_pct: Number(d.installed_tax_pct || 0) } : {}) });
      draft.saved(d);   // settle only what this save sent: text typed while it ran stays unsaved (parts.jsx, lib/sheetDraft.js)
      // the company waste moved: saved conditions still at the old default are offered the new one (stamped at mint, so they would not follow)
      const from = Number(s?.default_waste_pct || 0), to = Number(d.values.default_waste_pct || 0);
      if (from !== to) {
        const { count } = await api.libraryWasteDefaultCount(from).catch(() => ({ count: 0 }));
        if (count > 0) { setWasteOffer({ from, to, count }); setBusy(false); return; }
      }
      await flow.done("markups");
    } catch (e) { toast(e.message, { tone: "danger", key: "setup-save" }); }
    setBusy(false);
  }

  const steps = Object.fromEntries((example?.steps || []).map((x) => [x.id, x]));
  const below = example && Number(d?.min_margin_pct) > 0 && example.lm_margin_pct < Number(d.min_margin_pct);
  const preview = !example ? <SheetSkeleton rows={3} /> : (
    <div className="setup-preview-stack markup-example">
      <div className="setup-big">
        <span className="setup-big-label">{formatMoney(10000, currency)}{" "}{tx("of cost becomes")}</span>
        <span className="setup-big-value" data-testid="bid-example">{formatMoney(example.bid_total, currency)}</span>
        <span className="setup-big-sub">{formatMoney(example.material, currency)} {" "}<Tx k={"material + <0/> labor · margin on the work"} c={[formatMoney(example.labor, currency)]} />{" "} {example.lm_margin_pct} %</span>
      </div>
      <table className="set-table markup-example-table" data-density="compact">
        <thead><tr><th>{tx("After")}</th><th data-num="">{tx("Running total")}</th></tr></thead>
        <tbody>
          <tr><td>{tx("Your cost")}</td><td data-num="">{formatMoney(example.material + example.labor, currency)}</td></tr>
          {(example.steps || []).map((x) => <tr key={x.id}><td>{exampleStepLabel(x, d.basis)}</td>
            <td data-num="">{formatMoney(x.total, currency)}</td></tr>)}
          <tr className="markup-example-total"><td><b>{tx("Bid")}</b></td><td data-num=""><b>{formatMoney(example.bid_total, currency)}</b></td></tr>
        </tbody>
      </table>
      {below && <div className="setup-callout" data-tone="needs" role="status"><p><Tx k={"Below your minimum margin of <0/> %. Estimates under it are flagged before a bid is sent."} c={[d.min_margin_pct]} /></p></div>}
      <p className="setup-note">{tx("Worked by the same engine as your estimates. Waste is on quantities, so it is already inside the cost.")}</p>
    </div>
  );
  return (
    <SetupSheet flow={flow} id="markups" preview={preview} previewLabel={tx("Live example")}
      foot={<SheetFoot flow={flow} id="markups" onSave={save} busy={busy} canSkip={false} dirty={draft.dirty} onDiscard={draft.reset}
        hint={flow.mode === "setup" ? tx("Prefilled with what new estimates start with today; tax is yours to set.") : ""} />}>
      {!d ? <SheetSkeleton rows={6} /> : <>
        <Segmented label={tx("How you price a line")} value={d.pricing_method} onChange={(v) => update({ pricing_method: v })} options={[
          { value: "separate", label: tx("Material + labor, each marked up") }, { value: "installed", label: tx("Installed price per unit") }]} />
        {installed && <div className="setup-row-2">
          <Field id="g7-inst-margin" label={tx("Margin on installed prices")} help={tx("0 when your installed prices are already your sell price.")}>
            <UnitInput id="g7-inst-margin" value={d.installed_margin_pct} onChange={(v) => update({ installed_margin_pct: v })} unit="%" max={95} width={160} />
          </Field>
          <Field id="g7-inst-tax" label={tx("Tax on installed prices")} help={tx("0 when your installed prices include tax.")}>
            <UnitInput id="g7-inst-tax" value={d.installed_tax_pct} onChange={(v) => update({ installed_tax_pct: v })} unit="%" max={100} width={160} />
          </Field>
        </div>}
        <Segmented label={tx("Type labor and material as")} value={d.basis} onChange={setBasis} options={[
          { value: "margin", label: tx("Margin"), title: tx("Share of the selling price you keep") }, { value: "markup", label: tx("Markup"), title: tx("Added on top of cost") }]} />
        <p className="setup-help setup-help-tight">{d.basis === "margin"
          ? tx("Margin is the share of the selling price you keep: at 30 %, 100 of cost sells for 142.86.")
          : tx("Markup is added on top of cost: at 30 %, 100 of cost sells for 130. It is saved as the margin it equals.")}</p>
        <ol className="setup-stack" aria-label={tx("Markup stack, in the order it is applied")}>
          {STACK.map((row, i) => {
            const id = `g7-${row.id}`;
            const label = row.margin ? `${row.label} ${d.basis}` : row.id === "tax" && region ? region.tax : row.label;
            const hit = row.key && found?.markups?.[row.key];
            return <li key={row.id} className="setup-stack-row" data-off={row.where ? "" : undefined}>
              <span className="setup-stack-n" aria-hidden="true">{String(i + 1).padStart(2, "0")}</span>
              <span className="setup-stack-text">
                <label htmlFor={row.key ? id : undefined} className="setup-stack-label">{label}</label>
                <span className="setup-stack-note">{hit ? tx("From your file: \"{{evidence}}\"", { evidence: hit.evidence }) : row.margin ? (d.basis === "margin" ? tx("Share of the {{label2}} price you keep.", { label2: row.label.toLowerCase() }) : tx("Added on top of {{label2}} cost.", { label2: row.label.toLowerCase() })) : row.id === "tax" ? `${region ? region.taxNote : row.note} ${d.values[TAX] === "" ? "Blank: no tax until you type your rate." : ""}`.trim() : row.note}</span>
                {errs[row.key] && <span className="setup-error" id={`${id}-err`} role="alert">{errs[row.key]}</span>}
              </span>
              {row.where ? <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => flow.go(row.where)}>{tx("Set on Labor")}</button>
                : <span className="setup-stack-input">
                  <UnitInput id={id} value={d.values[row.key]} unit={row.unit === "money" ? currency : "%"} step={row.unit === "money" ? "1" : "0.5"}
                    placeholder={row.key === TAX ? tx("Not set") : undefined}
                    max={row.unit === "money" ? undefined : row.margin && d.basis === "markup" ? 1900 : 100}
                    onChange={(v) => update({ values: { ...d.values, [row.key]: v } })} error={errs[row.key]} width={140} />
                  <span className="setup-stack-amt" aria-label={steps[row.id] ? tx("Adds {{money}} on the example", { money: formatMoney(steps[row.id].amount, currency) }) : undefined}>{steps[row.id] ? `+ ${formatMoney(steps[row.id].amount, currency)}` : ""}</span>
                </span>}
            </li>;
          })}
        </ol>
        <Segmented label={tx("Sales tax on materials is figured")} value={d.tax_basis} onChange={(v) => update({ tax_basis: v })} options={TAX_BASIS} />
        <p className="setup-help setup-help-tight">{TAX_BASIS.find((o) => o.value === d.tax_basis)?.title}</p>
        {wasteOffer && <div role="alertdialog" aria-label={tx("Apply the new waste to saved conditions")} className="setup-help" data-testid="waste-offer"
          style={{ border: "1px solid var(--ink-faint)", padding: "10px 12px", display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
          <span><Tx k={"Apply <0/>% waste to the <1/> condition<2/> still at the old default (<3/>%)? Conditions you set by hand and counts are left alone."} c={[wasteOffer.to, wasteOffer.count, wasteOffer.count === 1 ? "" : "s", wasteOffer.from]} /></span>
          <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" onClick={() => answerWaste(true)}>{tx("Apply")}</button>
          <button type="button" className="ot-btn ot-btn-sm" onClick={() => answerWaste(false)}>{tx("Leave as is")}</button>
        </div>}
        <Segmented label={tx("Round money")} value={d.rounding_method} onChange={(v) => update({ rounding_method: v })} options={ROUNDING} />
        <p className="setup-help setup-help-tight">{ROUNDING.find((o) => o.value === d.rounding_method)?.title}{tx(". Totals can differ by a cent between the choices.")}</p>
        {companyDoes(s, "tile") && <>
        <Segmented label={tx("Tile with a figured layout orders")} value={d.tile_waste_rule} onChange={(v) => update({ tile_waste_rule: v })} options={TILE_WASTE} />
        <p className="setup-help setup-help-tight">{d.tile_waste_rule === "larger" ? tx("Your waste % is a floor: a layout that cuts less still orders net × (1 + waste).") : tx("The layout's whole tiles are the order; the waste % is not added.")}</p>
        </>}
        <Field id="g7-min" label={tx("Minimum margin")} optional error={errs.min_margin_pct}
          help={tx("Admins only. An estimate whose margin on the work falls below this is flagged before a bid goes out. Blank or 0 for none.")}>
          <UnitInput id="g7-min" value={d.min_margin_pct} onChange={(v) => update({ min_margin_pct: v })} unit="%" max={95} width={160} error={errs.min_margin_pct} />
        </Field>
        <div className="setup-inline-action">
          <span>{tx("Have an old proposal or estimate? We read the percentages it prints, with the line each came from. Nothing is saved until you save.")}</span>
          <button type="button" className="ot-btn ot-btn-sm" onClick={() => fileRef.current?.click()} disabled={reading}>{reading ? tx("Reading…") : tx("Read an old proposal")}</button>
          <input ref={fileRef} type="file" accept=".pdf,.docx,.xlsx" hidden onChange={(e) => { readOld(e.target.files?.[0]); e.target.value = ""; }} />
        </div>
      </>}
    </SetupSheet>
  );
}
