// The item inspector (docs/ui-rewrite/redesign-v2.md §3.2): Details (incl. the purchase-unit conversion), Prices (dated
// history with its source), Used in (assemblies, conditions, open projects — each a link that lands in context) and
// Activity. One product row is a material item and its labor twin; both are edited here together.
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";
import { api } from "../../api.js";
import { confirmDialog } from "../../lib/dialogs.js";
import { toast } from "../../lib/toast.js";
import { CONFIRMED_TAG, cellProblem, confirmPriceAsk, duplicateAsk, duplicatesOf, impactOf, impactWords, implausibleAsk, implausiblePrices, inspectorDraft, laborFromHours, plainLibraryError, pricesToConfirm, productRows, productivityBoth, unitWord as unitLabel, wasteHint } from "../../lib/libraryItems.js";
import CostCodeSelect from "../CostCodeSelect.jsx";
import LaborRateOffer from "../LaborRateOffer.jsx";
import { draftIds, newDraftIds } from "../../lib/draftIds.js";
import { parseAmountText } from "../../lib/numericInput.js";
import { batchNameText } from "../../lib/storedWords.js";
import { shortDay } from "../../lib/priceAge.js";
import { tx, appLocale } from "../../i18n/index.js";

const TYPES = [["material", tx("Material")], ["labor", tx("Labor only")], ["subcontract", tx("Subcontract")], ["equipment", tx("Equipment")], ["other", tx("Other")]];
const UNITS = ["sf", "lf", "ea", "sy", "sq", "cy", "cf", "gal", "box", "roll", "bag", "sheet", "tube", "pail", "hr", "day", "ls"];
const newId = () => crypto.randomUUID().replaceAll("-", "").slice(0, 12);
const when = (s) => new Date(s).toLocaleDateString(appLocale(), { month: "short", day: "numeric", year: "numeric" });
const SOURCE = { edit: tx("Edited"), import: tx("Import"), grid: tx("Reviewed table edit"), rollback: tx("Rolled back") };
const sourceWords = (h) => (h.source?.startsWith("bulk") ? tx("Bulk change {{slice}}", { slice: h.source.slice(5) }) : SOURCE[h.source] || h.source) + (h.batch_name ? ` · ${batchNameText(h.batch_name)}` : "");

const cents = (v) => Math.round(Number(v) * 100) / 100;   // a derived rate (hours × a loaded rate) shows to the cent
const num = (v) => (v === "" || v == null ? null : parseAmountText(v));

function Details({ row, book, usage, canEdit, money, onSaved, onDeleted }) {
  const draftOf = (r) => inspectorDraft(r, book?.cost_codes);
  const [d, setD] = useState(() => draftOf(row));
  const [busy, setBusy] = useState(false), [err, setErr] = useState("");
  // one set of client ids per draft: a retry after a lost response saves the same rows again (upsert), never new ones
  const ids = useRef(newDraftIds());
  const nameRef = useRef(null);
  const [justAdded, setJustAdded] = useState("");   // the item this new-item form just saved, said on the blank form
  useEffect(() => { setD(draftOf(row)); setErr(""); ids.current = newDraftIds(); }, [row]);   // eslint-disable-line react-hooks/exhaustive-deps
  const base = useMemo(() => draftOf(row), [row]);   // eslint-disable-line react-hooks/exhaustive-deps
  const dirty = JSON.stringify(d) !== JSON.stringify(base);
  const set = (patch) => setD((v) => ({ ...v, ...patch }));
  const isLabor = d.category === "labor";
  const impact = impactOf(usage || {}, row?.ids || []);
  const problems = ["name", "material", "labor", "waste", "hours"].map((c) => cellProblem(c, d[c])).filter(Boolean);
  const unitWord = unitLabel(d.unit);
  const hint = wasteHint(d.waste);
  // the stored labor item this row prices labor with: its labor twin, or the row itself when it is a labor item
  const laborItem = row ? row.labor || (row.primary?.category === "labor" ? row.primary : null) : null;
  // priced from hours × the class's loaded rate (a labor rate applied): said in the field, as the grid says it
  const fromHours = d.labor === "" && num(d.hours) === num(base.hours) ? laborFromHours(row) : null;

  async function save() {
    if (problems.length) { setErr(problems[0]); return; }
    // a code or name another item has (W9): asked, never saved without a word
    const renamed = !row || d.name.trim().toLowerCase() !== String(base.name).trim().toLowerCase() || d.code.trim().toLowerCase() !== String(base.code).trim().toLowerCase();
    const twins = renamed ? duplicatesOf({ name: d.name, code: d.code, category: d.category }, productRows(book?.items || [], { tags: book?.item_tags || {} }), row) : [];
    if (twins.length && !(await confirmDialog(duplicateAsk(twins)))) return;
    // a price under one cent counts only once someone says it is right ("It really is free", as the import asks)
    // asked when the price is typed, or when one already there was never confirmed (the row reads "Needs price")
    const held = new Set(row?.confirmed || []);
    const partId = (part) => (part === "material" || isLabor ? row?.primary?.id : row?.labor?.id);
    const typed = [...(isLabor ? [] : [{ part: "material", name: d.name, unit: d.unit, before: base.material, after: d.material }]),
      { part: "labor", name: d.name, unit: d.unit, before: base.labor, after: d.labor }].filter((e) => num(e.after) !== num(e.before) || !held.has(partId(e.part)));
    const cheap = pricesToConfirm(typed);
    if (cheap.length && !(await confirmDialog(confirmPriceAsk(cheap, money)))) return;
    // a price that looks like a slip (48.50 → 4,850) asks before it is saved, as the Estimate and the drop review do;
    // the person may save it as typed (retest 13)
    const off = implausiblePrices([...(isLabor ? [] : [{ name: d.name, unit: d.unit, before: base.material, after: d.material }]),
      { name: d.name, unit: d.unit, before: base.labor, after: d.labor }]);
    if (off.length && !(await confirmDialog(implausibleAsk(off, money)))) return;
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
          await api.costbookPut("items", laborId, { ...(twin || {}), ...(!twin && row?.primary?.trade ? { trade: row.primary.trade } : {}), ...shared, vendor: twin ? twin.vendor || "" : "",
            taxable: twin ? twin.taxable === true : false, category: "labor", suggested_waste: 0,
            unit_cost: num(d.labor), hours_per_unit: num(d.hours), coverage: twin?.coverage ?? null });
        }
      }
      // the price under a cent just confirmed: marked on the item it was typed on, after its save (a save clears the mark)
      const confirmedIds = cheap.map((e) => (e.part === "material" || isLabor ? primaryId : laborId));
      if (confirmedIds.length) await api.costbookTags({ ids: [...new Set(confirmedIds)], add: [CONFIRMED_TAG] });
      // Add item: the panel stays a NEW item form, blank, with fresh ids — it used to turn into the edit view of the item
      // just saved, so the next one typed overwrote it (live test 2026-12, #75)
      const added = !row;
      toast.success(tx("{{name}} saved", { name: shared.name }));
      await onSaved(primaryId, { added });
      if (added) { setD(draftOf(null)); ids.current = newDraftIds(); setJustAdded(shared.name); nameRef.current?.focus(); }
    } catch (e) { setErr(plainLibraryError(e.message)); }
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
      {!row && justAdded && <p className="ciw-muted" role="status" data-just-added="">{tx("{{name}} saved. Add the next item here.", { name: justAdded })}</p>}
      <fieldset disabled={busy || ro}>
        <label className="lib-f"><span>{tx("Name")}</span><input ref={nameRef} className="ot-input" value={d.name} onChange={(e) => set({ name: e.target.value })} maxLength={200} required /></label>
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
            <input className="ot-input lib-num" inputMode="decimal" value={d.labor} placeholder={fromHours != null ? tx("{{money}} from hours", { money: money(cents(fromHours)) }) : isLabor ? tx("needs price") : tx("no labor")}
              title={fromHours != null ? tx("Labor hours per unit × the labor class's loaded rate") : undefined} onChange={(e) => set({ labor: e.target.value })} /></label>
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
        {/* the labor twin waits for a rate (a price book's hours): the company's setup rate in one click, never by itself */}
        {canEdit && !dirty && laborItem && <div className="lib-f" data-labor-offer=""><LaborRateOffer item={laborItem} setup={book?.setup_labor_rate} choices={book?.labor_rate_choices} onDone={() => onSaved(row.primary.id)} /></div>}
        {!isLabor && <div className="lib-f"><span>{tx("Purchase unit")}</span>
          <div className="lib-conv">1 {unitWord}{" "}{tx("covers")}{" "}<input className="ot-input lib-num lib-conv-n" inputMode="decimal" aria-label={tx("Coverage per purchase unit")} value={d.coverage}
            placeholder="—" onChange={(e) => set({ coverage: e.target.value })} />{" "}{tx("of the measured quantity")}</div>
          <small>{num(d.coverage) > 0 ? tx("{{num2}} SF (or LF) measured = 1 {{unitWord}} ordered, rounded up to whole {{unitWord2}}.", { num2: num(d.coverage).toLocaleString(appLocale()), unitWord, unitWord2: unitWord }) : tx("Leave blank when the item is bought in the unit it is measured in.", {  })}</small></div>}
        <label className="lib-f"><span>{tx("Supplier")}</span><input className="ot-input" value={d.vendor} onChange={(e) => set({ vendor: e.target.value })} maxLength={200} /></label>
        <label className="lib-f"><span>{tx("Cost code and trade")}</span>
          <CostCodeSelect book={book} value={d.cost_code} onChange={(v) => set({ cost_code: v })} canAdd={canEdit} noneLabel={d.trade ? tx("No cost code") : tx("None")} />
          {d.trade && <small data-trade="">{tx("Trade: {{trade}}", { trade: d.trade })}</small>}</label>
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
  // money shows a unit price with the decimals it was saved with (ItemsSection: 12.345 stays $12.345; retest 12)
  const history = useHistory(row);
  const label = (id) => (row.labor?.id === id || row.primary.category === "labor" && row.primary.id === id ? "Labor" : "Material");
  const prices = (history || []).filter((h) => h.changes?.unit_cost);
  const validUntil = row.primary.source?.valid_until || row.labor?.source?.valid_until || "";
  return (
    <div className="lib-insp-prices">
      <dl className="set-fields">
        {row.primary.category !== "labor" && <><dt>{tx("Material /")}{" "}{unitLabel(row.unit)}</dt><dd data-num="">{row.primary.unit_cost == null ? tx("Needs a price") : money(row.primary.unit_cost)}</dd></>}
        {(row.labor || row.primary.category === "labor") && <><dt>{tx("Labor /")}{" "}{unitLabel(row.unit)}</dt><dd data-num="">{(row.labor || row.primary).unit_cost != null ? money((row.labor || row.primary).unit_cost)
          : laborFromHours(row) != null ? tx("{{money}} from hours", { money: money(cents(laborFromHours(row))) }) : tx("Needs a price")}</dd></>}
        <dt>{tx("Price set")}</dt><dd>{row.updated ? when(row.updated) : tx("Before price dates were kept")}</dd>
        {/* the price file's own words: the last day its price holds and the row's note (retest 7) */}
        {validUntil && <><dt>{tx("Valid through")}</dt><dd>{shortDay(validUntil)}</dd></>}
        {row.primary.notes && <><dt>{tx("Note")}</dt><dd data-wrap="">{row.primary.notes}</dd></>}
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
