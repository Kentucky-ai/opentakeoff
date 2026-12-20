// Building an estimate in the grid (fix round F1, 2026-10-31 — the owner: "How can people even see an estimate or
// build one there?"). Three ways to add, all keyboard-first and all landing as lines in the grid at once:
//   • AddLineEditor — a row at the end of a trade's group (or from the toolbar's Add line): type a description or pick
//     a cost item from the company library (↑ ↓ Enter), the quantity — typed, or taken from a takeoff condition's
//     measure — the unit, the unit cost and what kind of cost it is. Enter adds it and leaves the row ready for the
//     next one; Esc closes it.
//   • LibraryDrawer — several cost items at once, picked from the library with a search.
//   • Lines the canvas measures still arrive on their own.
// A typed or picked line is an estimate add-on (model.addons): its own quantity and price, carried with the trade it
// was added under (work_package_id), priced and marked up like every other line. Nothing here writes the library.
import { useEffect, useMemo, useRef, useState } from "react";
import { formatMoney, formatUnitMoney } from "../lib/displayFormat.js";
import { confirmDialog } from "../lib/dialogs.js";
import { typedQtyRefusal, qtyRefusalText, quantityQuestion, shownQty, lineUnit, addLineQty, addLineTrade, isLumpSum, takeoffQuantities, itemPrice, libraryFields, libraryItems, libraryMatches, libraryItemTrade, packageTradeKey, ratePlaces, sectionOf, addLineAmount, takeoffQtyInUnit, unitsFor } from "../lib/estimateGrid.js";
export { itemPrice, libraryFields, libraryItems, libraryMatches, takeoffQuantities };
import { plural } from "../lib/vocabulary.js";
import { Inspector } from "./set/index.js";
import { parseAmountText } from "../lib/numericInput.js";
import { tx, appLocale } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

export const COST_KINDS = [["material", "Material"], ["labor", "Labor"], ["equipment", "Equipment"], ["subcontract", "Subcontract"], ["other", "Other"]];
const num = parseAmountText;   // a decimal comma is refused, never read as thousands (lib/numericInput.js)


const PARTS = [["both", "Material + labor"], ["material", "Material only"], ["labor", "Labor only"]];

/**
 * The add-line row. `onAdd(fields)` → Promise (fields: name, qty, unit, unit_cost, section, work_package_id).
 * `packages`: the project's trades ([{ id, label }]); `packageId`: the group it opened in ("" = choose).
 */
export function AddLineEditor({ book, scopeItems = [], conditionKinds = null, packages = [], packageId = "", projectPackages = [], currency = "USD", onAdd, onCancel, autoFocusTakeoff = false }) {
  const [f, setF] = useState({ name: "", qty: "", unit: "ea", unit_cost: "", section: "material", pkg: packageId, from: "" });
  const [open, setOpen] = useState(false), [hi, setHi] = useState(0), [busy, setBusy] = useState(false), [why, setWhy] = useState(""), [up, setUp] = useState(false);
  // the library item picked (one item: its material and its labor), and which of its parts to add
  const [picked, setPicked] = useState(null), [parts, setParts] = useState("both");
  const nameRef = useRef(null), takeoffRef = useRef(null);
  const items = useMemo(() => libraryItems(book?.items || []), [book]);
  // the row's trade's items first, and another trade's only when nothing else matches (lib/estimateGrid.js libraryMatches)
  const lineTrade = packageTradeKey(f.pkg, projectPackages);
  const matches = useMemo(() => (picked && f.name === picked.name ? [] : libraryMatches(items, f.name, 8,
    { trade: lineTrade, tradeOf: (g) => libraryItemTrade(g, book?.item_trades) })), [items, f.name, picked, lineTrade, book]);
  // each condition's measure kind (the canvas's), by its tag
  const quantities = useMemo(() => takeoffQuantities(scopeItems, (si) => conditionKinds?.get?.(String(si.finish_tag || "").trim().toLowerCase()) || ""), [scopeItems, conditionKinds]);
  useEffect(() => { (autoFocusTakeoff && quantities.length ? takeoffRef : nameRef).current?.focus(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const set = (patch) => { setF((x) => ({ ...x, ...patch })); setWhy(""); };
  // the trade follows the tab the row belongs to (a tab changed while it is open), and a quantity taken from a condition
  // files the line under that condition's trade (lib/estimateGrid.js addLineTrade)
  const scopeOf = (from) => (from ? (scopeItems || []).find((si) => si.id === String(from).slice(0, String(from).lastIndexOf(":"))) || null : null);
  useEffect(() => { setF((x) => ({ ...x, pkg: addLineTrade({ packages, tabPackageId: packageId, scopeItem: scopeOf(x.from) }) || packageId })); }, [packageId]); // eslint-disable-line react-hooks/exhaustive-deps
  const both = !!(picked && (picked.material || picked.other) && picked.labor);
  const partCost = (g, p) => { const row = p === "labor" || !(g.material || g.other) ? g.labor : g.material || g.other; return row?.unit_cost == null ? "" : String(row.unit_cost); };
  const choose = (p) => { setParts(p); if (picked) set({ unit_cost: partCost(picked, p), section: p === "labor" || !(picked.material || picked.other) ? "labor" : sectionOf(picked.material || picked.other) }); };
  const pick = (g) => {
    const p = (g.material || g.other) && g.labor ? "both" : (g.material || g.other) ? "material" : "labor";
    setPicked(g); setParts(p);
    set({ name: g.name, unit: g.unit || f.unit, unit_cost: partCost(g, p), section: p === "labor" ? "labor" : sectionOf(g.material || g.other) });
    setOpen(false);
  };
  // what the picked item brings, in words, under the row
  const pickedNote = picked && [picked.code, parts !== "labor" && picked.waste ? `${Math.round(picked.waste * 1000) / 10}% waste on the material` : "",
    parts === "both" && picked.labor ? `labor ${picked.labor.unit_cost == null ? "needs a price" : `${formatUnitMoney(picked.labor.unit_cost, currency, ratePlaces(picked.labor.unit_cost))} / ${picked.unit}`}${picked.hours != null ? ` · ${picked.hours} h / ${picked.unit}` : ""} as its labor line` : "",
    parts === "labor" && picked.hours != null ? `${picked.hours} h / ${picked.unit}` : ""].filter(Boolean).join(" · ");
  async function add() {
    const qty = num(f.qty), cost = num(f.unit_cost);
    if (!f.name.trim()) { setWhy(tx("Name the line, or pick it from your library.")); nameRef.current?.focus(); return; }
    // the rule and the questions of a line's quantity cell (lib/estimateGrid.js; tester W4: the add row took a 0 or
    // a huge figure the cell asks about)
    const refused = typedQtyRefusal(qty);
    if (refused) { setWhy(qtyRefusalText(refused)); return; }
    if (f.unit_cost !== "" && !(Number.isFinite(cost) && cost >= 0)) { setWhy(tx("The unit cost is a number.")); return; }
    const fromQ = f.from && quantities.find((x) => x.key === f.from);
    if (fromQ && takeoffQtyInUnit(fromQ.qty, fromQ.unit, f.unit) == null) {
      // a takeoff quantity is never carried into a unit it does not convert to (owner decision 2026-11-21)
      setWhy(tx("{{unit2}} from the takeoff does not convert to \"{{v1}}\": pick {{unitsFor}}.", { unit2: fromQ.unit.toUpperCase(), v1: f.unit.trim() || "?", unitsFor: unitsFor(fromQ.unit) }));
      return;
    }
    const unit = f.unit.trim() || "ea";
    const question = quantityQuestion({ value: addLineQty(f.qty, num), unit, price: cost, takeoff: false,
      qty: (v) => shownQty(v).toLocaleString(appLocale(), { maximumFractionDigits: 2 }), money: (v) => formatMoney(v, currency),
      perUnit: (p, u) => `${formatMoney(p, currency)}/${lineUnit(u)}` });
    if (question && !(await confirmDialog(question))) return;
    setBusy(true);
    try {
      // a quantity picked "from the takeoff" stays linked to it (qty_from), so the line follows the takeoff; typed, it stays typed
      // a blank quantity stays blank: the line needs a quantity and prices nothing until it has one (R10; a lump sum is one)
      const own = { qty: addLineQty(f.qty, num), unit: f.unit.trim() || "ea", unit_cost: cost, ...(f.pkg ? { work_package_id: f.pkg } : {}), ...(f.from ? { qty_from: f.from } : {}) };
      await onAdd(picked ? { ...libraryFields(picked, parts), ...own } : { name: f.name.trim(), section: f.section, ...own });
      // the next line starts from the tab's trade again, not the one the last line's condition brought
      setF((x) => ({ ...x, name: "", qty: "", unit_cost: "", from: "", pkg: addLineTrade({ packages, tabPackageId: packageId }) || packageId }));
      setPicked(null);
      nameRef.current?.focus();
    } catch (e) { setWhy(e.message || tx("Not added. Try again.")); }
    finally { setBusy(false); }
  }
  const onKey = (e) => {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); if (open) setOpen(false); else onCancel(); return; }
    if (open && matches.length && e.target === nameRef.current) {
      if (e.key === "ArrowDown") { e.preventDefault(); setHi((h) => (h + 1) % matches.length); return; }
      if (e.key === "ArrowUp") { e.preventDefault(); setHi((h) => (h - 1 + matches.length) % matches.length); return; }
      if (e.key === "Enter") { e.preventDefault(); pick(matches[hi]); return; }
    }
    if (e.key === "Enter" && e.target.tagName !== "SELECT") { e.preventDefault(); add(); }
  };
  // the row's amount as it will price: the material bought with its waste, plus the item's labor on the net quantity —
  // each line to the cent as the grid prints it (lib/estimateGrid.js shownLine), then added, so the preview is the sum of
  // the two lines it adds (e2e round 3: "= $6,285.02" for two lines of $6,285.01)
  const q1 = addLineQty(f.qty, num) ?? (isLumpSum(f.unit) ? 1 : null);
  const waste = picked && parts !== "labor" && (picked.material || picked.other) ? picked.waste : 0;
  const laborCost = picked && parts === "both" ? Number(picked.labor?.unit_cost) || 0 : 0;
  const amount = addLineAmount({ qty: q1, waste, unitCost: num(f.unit_cost) ?? 0, laborCost });
  // the library list opens upward when the row sits low in the grid (it scrolls inside itself, above the sticky totals),
  // so the matches are never cut off under the totals bar
  const showList = open && matches.length > 0;
  useEffect(() => {
    if (!showList) return;
    const el = nameRef.current, box = el?.closest(".eg-wrap");
    if (!el || !box) { setUp(false); return; }
    const r = el.getBoundingClientRect(), b = box.getBoundingClientRect();
    const below = Math.min(b.bottom, window.innerHeight) - r.bottom, above = r.top - Math.max(b.top, 0);
    setUp(below < 240 && above > below);
  }, [showList, matches.length]);
  return (
    <div className="eg-add-form" role="group" aria-label={tx("Add a line")} onKeyDown={onKey}>
      <div className="eg-add-name">
        <label className="ot-sr" htmlFor="eg-add-name">{tx("Description")}</label>
        <input id="eg-add-name" ref={nameRef} className="ot-input ot-input-sm" placeholder={tx("Type a description, or search your library…")} autoComplete="off"
          role="combobox" aria-expanded={open && matches.length > 0} aria-controls="eg-add-matches" aria-autocomplete="list"
          aria-activedescendant={open && matches.length ? `eg-add-m-${hi}` : undefined}
          value={f.name} onChange={(e) => { set({ name: e.target.value }); if (picked && e.target.value !== picked.name) setPicked(null); setOpen(true); setHi(0); }}
          onBlur={() => setTimeout(() => setOpen(false), 150)} data-picked={picked ? "" : undefined} />
        {picked?.code && <span className="eg-add-code" aria-label={tx("Library item {{code}}", { code: picked.code })}>{picked.code}</span>}
        {open && matches.length > 0 && <ul id="eg-add-matches" className="eg-add-matches" data-up={up ? "" : undefined} role="listbox" aria-label={tx("From your cost library")}>
          {matches.map((g, i) => <li key={g.key} id={`eg-add-m-${i}`} role="option" aria-selected={i === hi}
            onMouseDown={(e) => { e.preventDefault(); pick(g); }}>
            <span className="eg-add-mname">{g.code && <b>{g.code}</b>}{g.name}</span>
            <small>{itemPrice(g, currency)}{g.vendor ? ` · ${g.vendor}` : ""}</small></li>)}
        </ul>}
      </div>
      <label className="eg-add-f eg-add-qty"><span>{tx("Qty")}</span><input className="ot-input ot-input-sm" inputMode="decimal" value={f.qty} placeholder="1" onChange={(e) => set({ qty: e.target.value, from: "" })} /></label>
      {quantities.length > 0 && <label className="eg-add-f eg-add-from"><span>{tx("or from the takeoff")}</span>
        <select ref={takeoffRef} className="ot-input ot-input-sm" value={f.from} onChange={(e) => { const q = quantities.find((x) => x.key === e.target.value); set(q ? { from: q.key, qty: String(q.qty), unit: q.unit, pkg: addLineTrade({ packages, tabPackageId: packageId, scopeItem: scopeOf(q.key) }) || f.pkg } : { from: "" }); }}>
          <option value="">{tx("Pick a condition…")}</option>{quantities.map((q) => <option key={q.key} value={q.key}>{q.label}</option>)}</select></label>}
      <label className="eg-add-f eg-add-unit"><span>{tx("Unit")}</span><input className="ot-input ot-input-sm" value={f.unit} onChange={(e) => {
        const unit = e.target.value, q = f.from && quantities.find((x) => x.key === f.from);
        if (!q) { set({ unit }); return; }
        const conv = takeoffQtyInUnit(q.qty, q.unit, unit);
        set(conv != null ? { unit, qty: String(conv) } : { unit });   // typing "s" on the way to "sq" is allowed; add() refuses it
      }} /></label>
      <label className="eg-add-f eg-add-cost"><span>{picked && parts !== "labor" && picked.labor && parts === "both" ? tx("Material cost") : tx("Unit cost")}</span>
        <input className="ot-input ot-input-sm" inputMode="decimal" value={f.unit_cost} placeholder="0.00" onChange={(e) => set({ unit_cost: e.target.value })} /></label>
      {both
        ? <label className="eg-add-f"><span>{tx("Adds")}</span><select className="ot-input ot-input-sm" value={parts} onChange={(e) => choose(e.target.value)}>
            {PARTS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
        : <label className="eg-add-f"><span>{tx("Kind")}</span><select className="ot-input ot-input-sm" value={f.section} disabled={!!picked} onChange={(e) => set({ section: e.target.value })}>
            {COST_KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>}
      {packages.length > 1 && (!packageId || f.pkg !== packageId) && <label className="eg-add-f"><span>{tx("Trade")}</span><select className="ot-input ot-input-sm" value={f.pkg} onChange={(e) => set({ pkg: e.target.value })}>
        <option value="">{tx("Project costs")}</option>{packages.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}</select></label>}
      <div className="eg-add-go">
        <span className="eg-add-amt" aria-live="polite">{num(f.unit_cost) != null && q1 != null ? `= ${formatUnitMoney(Math.round(amount * 100) / 100, currency, 2)}` : ""}</span>
        <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" disabled={busy} onClick={add}>{busy ? tx("Adding…") : tx("Add line")}</button>
        <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={onCancel}>{tx("Done")}</button>
      </div>
      <p className="eg-add-hint">{why ? <span className="eg-add-why" role="alert">{why}</span>
        : pickedNote ? <><Tx k={"<0>From your library: <1/></0> · Enter adds it"} c={[<span className="eg-add-brings" />, pickedNote]} /></>
        : tx("Enter adds the line and keeps this row open for the next · Esc closes it")}</p>
    </div>
  );
}

/** Several cost items from the library at once, each as its own line (quantity 1 to start, edited in the grid). */
export function LibraryDrawer({ open, onClose, book, packages = [], packageId = "", currency = "USD", onAdd }) {
  const [q, setQ] = useState(""), [picked, setPicked] = useState(() => new Set()), [pkg, setPkg] = useState(packageId), [busy, setBusy] = useState(false);
  useEffect(() => { if (open) { setPicked(new Set()); setPkg(packageId); } }, [open, packageId]);
  const items = useMemo(() => libraryItems(book?.items || []), [book]);
  const shown = useMemo(() => (q.trim() ? libraryMatches(items, q, 200) : items.slice(0, 200)), [items, q]);
  const toggle = (key) => setPicked((s) => { const n = new Set(s); if (n.has(key)) n.delete(key); else n.add(key); return n; });
  const keyOf = (g) => g.key;
  async function addAll() {
    setBusy(true);
    try {
      for (const g of items.filter((x) => picked.has(keyOf(x)))) await onAdd({ ...libraryFields(g, "both"), qty: 1, ...(pkg ? { work_package_id: pkg } : {}) });
      onClose();
    } finally { setBusy(false); }
  }
  return (
    <Inspector open={open} onClose={onClose} placement="fixed" eyebrow={tx("Estimate")} title={tx("Add from your library")} className="es-drawer"
      subtitle={tx("Each item becomes a line with its code, waste and labor at library prices, quantity 1 — set the quantity in the grid.")}
      footer={<>
        {packages.length > 1 && <select className="ot-input ot-input-sm" aria-label={tx("Trade")} value={pkg} onChange={(e) => setPkg(e.target.value)}>
          <option value="">{tx("Project costs")}</option>{packages.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}</select>}
        <span className="pw-spacer" />
        <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" disabled={!picked.size || busy} onClick={addAll}>{busy ? tx("Adding…") : picked.size ? tx("Add {{plural}}", { plural: plural(picked.size, "line") }) : tx("Pick items to add")}</button>
      </>}>
      <label className="es-lib-find"><span className="ot-sr">{tx("Search the library")}</span>
        <input className="ot-input ot-input-sm" type="search" placeholder={tx("Search items, vendors, codes")} value={q} onChange={(e) => setQ(e.target.value)} autoFocus /></label>
      {!items.length ? <p className="pw-note">{tx("Your cost library has no items yet. Add them in Library › Cost items, or type a line in the grid.")}</p>
        : <ul className="es-lib-list">{shown.map((g) => <li key={keyOf(g)}>
          <label><input type="checkbox" checked={picked.has(keyOf(g))} onChange={() => toggle(keyOf(g))} />
            <span className="es-lib-name"><span>{g.code && <b className="es-lib-code">{g.code}</b>}{g.name}</span>
              <small>{[itemPrice(g, currency), g.waste ? `${Math.round(g.waste * 1000) / 10}% waste` : "", g.vendor].filter(Boolean).join(" · ")}</small></span></label></li>)}</ul>}
      {q && !shown.length && <p className="pw-note">{tx("Nothing in the library matches “")}{q}”.</p>}
    </Inspector>
  );
}
