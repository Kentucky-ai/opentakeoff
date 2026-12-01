// The item inspector (docs/ui-rewrite/redesign-v2.md §3.2): Details (incl. the purchase-unit conversion), Prices (dated
// history with its source), Used in (assemblies, conditions, open projects — each a link that lands in context) and
// Activity. One product row is a material item and its labor twin; both are edited here together.
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";
import { api } from "../../api.js";
import { confirmDialog } from "../../lib/dialogs.js";
import { toast } from "../../lib/toast.js";
import { cellProblem, impactOf, impactWords, productivityBoth, wasteHint } from "../../lib/libraryItems.js";
import CostCodeSelect from "../CostCodeSelect.jsx";
import { draftIds, newDraftIds } from "../../lib/draftIds.js";
import { parseAmountText } from "../../lib/numericInput.js";
import { tx, appLocale } from "../../i18n/index.js";

const TYPES = [["material", "Material"], ["labor", "Labor only"], ["subcontract", "Subcontract"], ["equipment", "Equipment"], ["other", "Other"]];
const UNITS = ["sf", "lf", "ea", "sy", "sq", "cy", "cf", "gal", "box", "roll", "bag", "sheet", "tube", "pail", "hr", "day", "ls"];
const newId = () => crypto.randomUUID().replaceAll("-", "").slice(0, 12);
const when = (s) => new Date(s).toLocaleDateString(appLocale(), { month: "short", day: "numeric", year: "numeric" });
const SOURCE = { edit: "Edited", import: "Import", grid: "Reviewed table edit", rollback: "Rolled back" };
const sourceWords = (h) => (h.source?.startsWith("bulk") ? tx("Bulk change {{slice}}", { slice: h.source.slice(5) }) : SOURCE[h.source] || h.source) + (h.batch_name ? ` · ${h.batch_name}` : "");

function draftOf(row) {
  const p = row?.primary || {}, l = row?.labor || (p.category === "labor" ? p : null);
  return {
    name: p.name || "", code: p.code || "", unit: p.unit || "", category: p.category || "material",
    material: p.category === "labor" ? "" : p.unit_cost ?? "", labor: l?.unit_cost ?? "", hours: l?.hours_per_unit ?? "",
    waste: p.category === "labor" ? "" : p.suggested_waste ?? "", vendor: p.vendor || "", cost_code: p.cost_code || "",
    coverage: p.coverage ?? "", aliases: (p.aliases || []).join(", "), taxable: p.taxable !== false,
  };
}
const num = (v) => (v === "" || v == null ? null : parseAmountText(v));

function Details({ row, book, usage, canEdit, money, onSaved, onDeleted }) {
  const [d, setD] = useState(() => draftOf(row));
  const [busy, setBusy] = useState(false), [err, setErr] = useState("");
  // one set of client ids per draft: a retry after a lost response saves the same rows again (upsert), never new ones
  const ids = useRef(newDraftIds());
  useEffect(() => { setD(draftOf(row)); setErr(""); ids.current = newDraftIds(); }, [row]);
  const base = useMemo(() => draftOf(row), [row]);
  const dirty = JSON.stringify(d) !== JSON.stringify(base);
  const set = (patch) => setD((v) => ({ ...v, ...patch }));
  const isLabor = d.category === "labor";
  const impact = impactOf(usage || {}, row?.ids || []);
  const problems = ["name", "material", "labor", "waste", "hours"].map((c) => cellProblem(c, d[c])).filter(Boolean);
  const unitWord = (d.unit || "unit").toUpperCase();
  const hint = wasteHint(d.waste);

  async function save() {
    if (problems.length) { setErr(problems[0]); return; }
    setBusy(true); setErr("");
    const shared = { name: d.name.trim(), code: d.code.trim(), unit: d.unit.trim().toLowerCase() || "ea", vendor: d.vendor.trim(), cost_code: d.cost_code,
      aliases: d.aliases.split(",").map((x) => x.trim()).filter(Boolean), taxable: d.taxable };
    try {
      const { primary: primaryId, labor: laborId } = draftIds(row, ids.current, newId);
      const primary = { ...(row?.primary || {}), ...shared, category: d.category,
        unit_cost: num(isLabor ? d.labor : d.material), suggested_waste: isLabor ? 0 : num(d.waste) ?? 0, coverage: num(d.coverage),
        hours_per_unit: isLabor ? num(d.hours) : null };
      await api.costbookPut("items", primaryId, primary);
      if (!isLabor) {
        const twin = row?.labor;
        if (twin || d.labor !== "" || d.hours !== "") {
          // the labor twin keeps its own supplier and tax flag: the installer (often a sub) is not the material's supplier,
          // and labor is not taxed with the material (test 2026-11-21 ISSUE-19: saving the carpet's supplier rewrote both)
          await api.costbookPut("items", laborId, { ...(twin || {}), ...shared, vendor: twin ? twin.vendor || "" : "",
            taxable: twin ? twin.taxable === true : false, category: "labor", suggested_waste: 0,
            unit_cost: num(d.labor), hours_per_unit: num(d.hours), coverage: twin?.coverage ?? null });
        }
      }
      toast.success(`${shared.name} saved`);
      await onSaved(primaryId);
    } catch (e) { setErr(e.message); }
    setBusy(false);
  }
  async function remove() {
    const words = impactWords(impact);
    if (!(await confirmDialog({ title: tx("Delete {{name}}?", { name: row.name }), tone: "danger", confirmLabel: tx("Delete"),
      body: words === tx("not used yet") ? tx("It is not used anywhere yet.") : tx("It is in use: {{words}}. Those links show “no cost linked” and open estimates price the line as needs price. A submitted bid keeps its own prices.", { words }) }))) return;
    setBusy(true);
    try { for (const id of row.ids) await api.costbookDelete("items", id); toast.success(`${row.name} deleted`); await onDeleted(); }
    catch (e) { setErr(e.message); setBusy(false); }
  }
  const ro = !canEdit;
  return (
    <form className="lib-insp-form" onSubmit={(e) => { e.preventDefault(); save(); }}>
      <fieldset disabled={busy || ro}>
        <label className="lib-f"><span>{tx("Name")}</span><input className="ot-input" value={d.name} onChange={(e) => set({ name: e.target.value })} maxLength={200} required /></label>
        <div className="lib-f-row">
          <label className="lib-f"><span>{tx("Code / SKU")}</span><input className="ot-input lib-mono" value={d.code} onChange={(e) => set({ code: e.target.value })} maxLength={200} /></label>
          <label className="lib-f"><span>{tx("Unit")}</span><input className="ot-input lib-mono" list="lib-units" value={d.unit} onChange={(e) => set({ unit: e.target.value })} maxLength={20} placeholder="sf" /></label>
        </div>
        <datalist id="lib-units">{UNITS.map((u) => <option key={u} value={u} />)}</datalist>
        <label className="lib-f"><span>{tx("Cost type")}</span>
          <select className="ot-input" value={d.category} onChange={(e) => set({ category: e.target.value })}>{TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
        <div className="lib-f-row">
          {!isLabor && <label className="lib-f"><span>{d.category === "material" ? tx("Material") : tx("Price")} / {unitWord}</span>
            <input className="ot-input lib-num" inputMode="decimal" value={d.material} placeholder={tx("needs price")} onChange={(e) => set({ material: e.target.value })} /></label>}
          <label className="lib-f"><span>{tx("Labor /")}{" "}{unitWord}</span>
            <input className="ot-input lib-num" inputMode="decimal" value={d.labor} placeholder={isLabor ? tx("needs price") : tx("no labor")} onChange={(e) => set({ labor: e.target.value })} /></label>
        </div>
        <div className="lib-f-row">
          <label className="lib-f"><span>{tx("Labor hours /")}{" "}{unitWord}</span>
            <input className="ot-input lib-num" inputMode="decimal" value={d.hours} placeholder={tx("not set")} onChange={(e) => set({ hours: e.target.value })} />
            {num(d.hours) > 0 && <small>{productivityBoth(1 / num(d.hours), d.unit || "unit").split(" = ").reverse().join(" = ")}</small>}</label>
          {!isLabor && <label className="lib-f"><span>{tx("Waste %")}</span>
            <input className="ot-input lib-num" inputMode="decimal" value={d.waste} onChange={(e) => set({ waste: e.target.value })} />
            {hint ? <button type="button" className="lib-hint-line" onClick={() => set({ waste: String(hint) })}>{tx("Did you mean")}{" "}{hint} %?</button>
              : num(d.waste) > 50 ? <small className="lib-warn">{tx("That is over half again the measured quantity.")}</small> : null}</label>}
        </div>
        {!isLabor && <div className="lib-f"><span>{tx("Purchase unit")}</span>
          <div className="lib-conv">1 {unitWord}{" "}{tx("covers")}{" "}<input className="ot-input lib-num lib-conv-n" inputMode="decimal" aria-label={tx("Coverage per purchase unit")} value={d.coverage}
            placeholder="—" onChange={(e) => set({ coverage: e.target.value })} />{" "}{tx("of the measured quantity")}</div>
          <small>{num(d.coverage) > 0 ? tx("{{num2}} SF (or LF) measured = 1 {{unitWord}} ordered, rounded up to whole {{unitWord2}}.", { num2: num(d.coverage).toLocaleString(appLocale()), unitWord, unitWord2: unitWord }) : tx("Leave blank when the item is bought in the unit it is measured in.", {  })}</small></div>}
        <label className="lib-f"><span>{tx("Supplier")}</span><input className="ot-input" value={d.vendor} onChange={(e) => set({ vendor: e.target.value })} maxLength={200} /></label>
        <label className="lib-f"><span>{tx("Cost code and trade")}</span>
          <CostCodeSelect book={book} value={d.cost_code} onChange={(v) => set({ cost_code: v })} canAdd={canEdit} /></label>
        <label className="lib-f"><span>{tx("Also known as")}</span><input className="ot-input" value={d.aliases} onChange={(e) => set({ aliases: e.target.value })} placeholder={tx("Other names a schedule or estimate uses, separated by commas")} /></label>
        <label className="lib-check"><input type="checkbox" checked={d.taxable} onChange={(e) => set({ taxable: e.target.checked })} />{" "}{tx("Sales tax applies")}</label>
        {row?.tags?.length > 0 && <div className="lib-f"><span>{tx("Tags")}</span><div className="lib-tags">{row.tags.map((t) => <span key={t} className={t === "sample" ? "lib-sample" : "lib-tag"}>{t}</span>)}</div></div>}
      </fieldset>
      {err && <p className="ciw-error" role="alert">{err}</p>}
      {canEdit && <div className="lib-insp-actions">
        {row && <span className="lib-insp-impact">{tx("Saving")}{" "}{impactWords(impact) === tx("not used yet") ? tx("changes nothing else yet") : impactWords(impact).replace("affects", "reaches")}.</span>}
        {row && <button type="button" className="ot-btn ot-btn-ghost ot-btn-danger" onClick={remove} disabled={busy}>{tx("Delete")}</button>}
        <button type="submit" className="ot-btn ot-btn-primary" disabled={busy || (row && !dirty) || !d.name.trim()}>{busy ? tx("Saving…") : row ? (dirty ? tx("Save") : tx("Saved")) : tx("Add item")}</button>
      </div>}
      {!canEdit && <p className="ciw-muted">{tx("View only — a company admin edits the price book.")}</p>}
    </form>
  );
}

function useHistory(row) {
  const [history, setHistory] = useState(null);
  useEffect(() => {
    if (!row) return undefined;
    let live = true;
    Promise.all(row.ids.map((id) => api.costbookHistory("items", id).then((r) => r.history.map((h) => ({ ...h, item: id })))))
      .then((lists) => { if (live) setHistory(lists.flat().sort((a, b) => b.at.localeCompare(a.at))); })
      .catch(() => { if (live) setHistory([]); });
    return () => { live = false; };
  }, [row]);
  return history;
}

function Prices({ row, money }) {
  const history = useHistory(row);
  const label = (id) => (row.labor?.id === id || row.primary.category === "labor" && row.primary.id === id ? "Labor" : "Material");
  const prices = (history || []).filter((h) => h.changes?.unit_cost);
  return (
    <div className="lib-insp-prices">
      <dl className="set-fields">
        {row.primary.category !== "labor" && <><dt>{tx("Material /")}{" "}{row.unit.toUpperCase() || "unit"}</dt><dd data-num="">{row.primary.unit_cost == null ? tx("Needs a price") : money(row.primary.unit_cost)}</dd></>}
        {(row.labor || row.primary.category === "labor") && <><dt>{tx("Labor /")}{" "}{row.unit.toUpperCase() || "unit"}</dt><dd data-num="">{(row.labor || row.primary).unit_cost == null ? tx("Needs a price") : money((row.labor || row.primary).unit_cost)}</dd></>}
        <dt>{tx("Price set")}</dt><dd>{row.updated ? when(row.updated) : tx("Before price dates were kept")}</dd>
      </dl>
      <h3 className="lib-insp-h">{tx("Price history")}</h3>
      {history === null ? <p className="ciw-muted">{tx("Loading the history…")}</p> : prices.length === 0
        ? <p className="ciw-muted">{tx("No price change recorded since history began. The current price was set")}{" "}{row.updated ? `on ${when(row.updated)}` : tx("before price dates were kept")}.</p>
        : <ol className="lib-history">{prices.map((h, i) => (
          <li key={i}><span className="lib-history-when">{when(h.at)}</span>
            <span><b>{label(h.item)}</b> {h.changes.unit_cost[0] == null ? tx("needs price") : money(h.changes.unit_cost[0])} → <b>{h.changes.unit_cost[1] == null ? tx("needs price") : money(h.changes.unit_cost[1])}</b></span>
            <span className="lib-history-src">{sourceWords(h)}{h.by ? ` · ${h.by}` : ""}</span></li>))}</ol>}
      <p className="ciw-muted">{tx("A new price takes effect when it is saved. Dated future prices are not stored yet, so schedule an increase by saving it on the day it starts.")}</p>
    </div>
  );
}

function UsedIn({ row, usage }) {
  const used = impactOf(usage || {}, row.ids);
  if (!usage) return <p className="ciw-muted">{tx("Finding where it is used…")}</p>;
  const none = !used.assemblies.length && !used.conditions.length && !used.projects.length;
  return (
    <div className="lib-insp-used">
      {none && <p className="ciw-muted">{tx("Not used yet. An assembly or condition that links it, or an open estimate line priced from it, shows here.")}</p>}
      {used.assemblies.length > 0 && <><h3 className="lib-insp-h">{tx("Assemblies ·")}{" "}{used.assemblies.length}</h3>
        <ul className="lib-links">{used.assemblies.map((a) => <li key={a.id}><Link to={`/library?tab=assembly&id=${encodeURIComponent(a.id)}`}>{a.name}</Link></li>)}</ul></>}
      {used.conditions.length > 0 && <><h3 className="lib-insp-h">{tx("Conditions ·")}{" "}{used.conditions.length}</h3>
        <ul className="lib-links">{used.conditions.map((c) => <li key={c.id}><Link to={`/library?tab=conditions&id=${encodeURIComponent(c.id)}`}>{c.tag}</Link><span>{c.trade}</span></li>)}</ul></>}
      {used.projects.length > 0 && <><h3 className="lib-insp-h">{tx("Open estimates ·")}{" "}{used.projects.length}</h3>
        <ul className="lib-links">{used.projects.map((p) => <li key={p.id}><Link to={`/projects/${encodeURIComponent(p.id)}#estimate`}>{p.name}</Link><span>{p.lines}{" "}{tx("line")}{p.lines === 1 ? "" : "s"}</span></li>)}</ul>
        <p className="ciw-muted">{tx("A price change shows in these estimates the next time they price. Submitted bids keep their own prices.")}</p></>}
    </div>
  );
}

const FIELD = { unit_cost: "price", name: "name", code: "code", unit: "unit", vendor: "supplier", suggested_waste: "waste %", hours_per_unit: "labor hours", cost_code: "cost code", category: "cost type", coverage: "coverage", taxable: "taxable" };
function Activity({ row }) {
  const history = useHistory(row);
  if (history === null) return <p className="ciw-muted">{tx("Loading the activity…")}</p>;
  if (!history.length) return <p className="ciw-muted">{tx("No activity recorded since history began.")}</p>;
  return (
    <ol className="lib-history">{history.map((h, i) => (
      <li key={i}><span className="lib-history-when">{when(h.at)}</span>
        <span>{h.action === "added" ? tx("Added") : h.action === "deleted" ? tx("Deleted") : tx("Changed {{map2}}", { map2: Object.keys(h.changes || {}).map((f) => FIELD[f] || f).join(", ") })}</span>
        <span className="lib-history-src">{sourceWords(h)}{h.by ? ` · ${h.by}` : ""}</span></li>))}</ol>
  );
}

const ItemInspector = {
  tabs({ row, book, usage, canEdit, money, onSaved, onDeleted }) {
    const details = { id: "details", label: tx("Details"), content: <Details key={row?.key || "new"} row={row} book={book} usage={usage} canEdit={canEdit} money={money} onSaved={onSaved} onDeleted={onDeleted} /> };
    if (!row) return [details];
    const used = impactOf(usage || {}, row.ids);
    return [details,
      { id: "prices", label: tx("Prices"), content: <Prices row={row} money={money} /> },
      { id: "used", label: tx("Used in"), count: used.assemblies.length + used.conditions.length + used.projects.length, content: <UsedIn row={row} usage={usage} /> },
      { id: "activity", label: tx("Activity"), content: <Activity row={row} /> }];
  },
};
export default ItemInspector;
