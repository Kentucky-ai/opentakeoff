// "Make conditions from these items" — after a price-list import (or from Library → Conditions for the whole list):
// one takeoff condition per material item (and per labor item no material carries), measured by the item's unit,
// priced from that item and its labor twin. They land in your conditions (backend/condition_library.py), not in a
// project. Rows are grouped by code prefix (RF-…, EL-…) so a mixed list takes one trade per group; the trade is
// asked once when the list names none.
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api.js";
import { MEASURES, measureUnit } from "../lib/conditionDefaults.js";
import { groupSuggestions, importPicks } from "../lib/conditionLibrary.js";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const KINDS = ["area", "linear", "count", "volume"];

export function madeMessage(r) {
  if (!r) return "";
  const parts = [r.created && `${r.created} new`, r.updated && `${r.updated} updated`, r.unchanged && `${r.unchanged} already saved`].filter(Boolean);
  return tx("Your conditions: {{v1}}. Add condition on any project lists them under your trade.{{v2}}", { v1: parts.join(", ") || tx("nothing changed"), v2: r.errors?.length ? " " + tx("{{length}} skipped: {{message}}", { length: r.errors.length, message: r.errors[0].message }) : "" });
}

export default function MakeConditionsDialog({ previewId = null, itemIds = null, onClose, onDone }) {
  const [rows, setRows] = useState(null), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const [checked, setChecked] = useState(new Set());
  const [trade, setTrade] = useState(""), [groupTrade, setGroupTrade] = useState({}), [rowMeasure, setRowMeasure] = useState({});
  const [rowLabor, setRowLabor] = useState({});   // the labor picked where several could go with an item
  const [trades, setTrades] = useState([]);
  const dialogRef = useRef(null);
  useEffect(() => {
    api.libraryConditionsFromItemsPreview(previewId ? { preview_id: previewId } : { item_ids: itemIds })
      .then((v) => { setRows(v.suggestions || []); setChecked(new Set((v.suggestions || []).filter((s) => !s.needs_measure).map((s) => s.item_id))); })
      .catch((e) => { setRows([]); setErr(e.message); });
    // the trades offered are the company's own and the ones a project can add (GET /company/trade-packages)
    api.tradePackages().then((v) => setTrades([...new Set([...(v.company_packages || []), ...(v.choices || [])].map((p) => p.trade).filter(Boolean))]))
      .catch(() => {});
    api.libraryConditions().then((v) => setTrades((t) => [...new Set([...t, ...(v.trades || [])])])).catch(() => {});
  }, [previewId, itemIds]);
  useEffect(() => { dialogRef.current?.querySelector("input,button")?.focus(); }, [rows === null]);   // eslint-disable-line react-hooks/exhaustive-deps
  const groups = useMemo(() => groupSuggestions(rows || []), [rows]);
  const needsTrade = (rows || []).some((s) => s.needs_trade);
  const picks = importPicks(rows || [], { checked, groupTrade, rowMeasure, rowLabor, trade });
  const missing = picks.filter((p) => !p.trade).length;
  const toggle = (ids, on) => setChecked((prev) => { const next = new Set(prev); for (const id of ids) on ? next.add(id) : next.delete(id); return next; });
  async function make() {
    setBusy(true); setErr("");
    try { onDone(await api.libraryConditionsFromItems({ items: picks, trade, preview_id: previewId || "" })); }
    catch (e) { setErr(e.message); setBusy(false); }
  }
  return <div className="ot-overlay" style={{ zIndex: 1000 }} onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) onClose(); }}>
    <div ref={dialogRef} role="dialog" aria-modal="true" aria-labelledby="make-cond-title" className="ot-dialog make-cond"
      onKeyDown={(e) => { if (e.key === "Escape" && !busy) { e.stopPropagation(); onClose(); } }}>
      <div className="make-cond-head">
        <div><h2 id="make-cond-title">{tx("Make conditions from these items")}</h2>
          <p className="ot-help"><Tx k={"One condition per item: measured by its unit, priced from the item and its labor, with its waste. They go into <0>your conditions</0> — every project's Add condition offers them under their trade. Nothing is added to a project."} c={[<b />]} /></p></div>
        <button type="button" className="ot-icon-btn" aria-label={tx("Close")} onClick={onClose} disabled={busy}>×</button>
      </div>
      {rows === null ? <p role="status" className="ot-help" style={{ padding: "var(--sp-3) var(--sp-4)" }}>{tx("Reading the items…")}</p> : <>
        <div className="make-cond-trade">
          <label className="ot-label">{needsTrade ? tx("Which trade are these items for?") : tx("Trade for items without one")}
            <input className="ot-input" list="make-cond-trades" value={trade} onChange={(e) => setTrade(e.target.value)} placeholder={tx("e.g. roofing")} maxLength={80} aria-label={tx("Trade for these items")} />
          </label>
          <datalist id="make-cond-trades">{trades.map((t) => <option key={t} value={t} />)}</datalist>
          {groups.length > 1 && <span className="ot-help">{tx("A list with more than one trade: set it per group below.")}</span>}
        </div>
        <div className="make-cond-table">
          {groups.map((g) => {
            const ids = g.rows.map((r) => r.item_id), all = ids.every((id) => checked.has(id));
            return <section key={g.key} className="make-cond-group" aria-label={`${g.label} items`}>
              <div className="make-cond-group-head">
                <label><input type="checkbox" checked={all} onChange={(e) => toggle(ids, e.target.checked)} aria-label={tx("All {{label}} items", { label: g.label })} /> <b>{g.label}</b> · {g.rows.length}{" "}{tx("item")}{g.rows.length === 1 ? "" : "s"}</label>
                {groups.length > 1 && <input className="ot-input" list="make-cond-trades" value={groupTrade[g.key] || ""} placeholder={trade || g.rows[0].trade || "trade"}
                  onChange={(e) => setGroupTrade((t) => ({ ...t, [g.key]: e.target.value }))} aria-label={tx("Trade for {{label}} items", { label: g.label })} maxLength={80} />}
              </div>
              <table><tbody>{g.rows.map((s) => <tr key={s.item_id} className={checked.has(s.item_id) ? "" : "is-off"}>
                <td><input type="checkbox" checked={checked.has(s.item_id)} onChange={(e) => toggle([s.item_id], e.target.checked)} aria-label={tx("Make a condition from {{name}}", { name: s.name })} /></td>
                <td><b>{s.tag}</b> <span className="ot-help">{s.name.replace(s.tag, "").trim()}</span>{s.existing_id && <span className="make-cond-note">{" "}{tx("· already saved — updates it")}</span>}</td>
                <td><select className="ot-input" value={rowMeasure[s.item_id] || s.measure_kind} aria-label={tx("What {{tag}} measures", { tag: s.tag })}
                  onChange={(e) => { setRowMeasure((m) => ({ ...m, [s.item_id]: e.target.value })); toggle([s.item_id], true); }}>
                  {KINDS.map((k) => <option key={k} value={k}>{MEASURES[k].label} ({measureUnit(k)})</option>)}</select>
                  {s.needs_measure && !rowMeasure[s.item_id] && <span className="make-cond-note"><Tx k={"priced per <0/> — choose what you measure"} c={[s.unit]} /></span>}</td>
                <td className="ot-help">{s.category === "labor" ? tx("labor only") : tx("{{v1}}% waste{{v2}}", { v1: +(s.waste_pct * 100).toFixed(2), v2: s.labor_name ? ` + ${s.labor_name}` : s.labor_choices?.length ? "" : " " + tx("· no labor item") })}
                  {/* several labor items in its unit: one click picks the one that goes with it (trade check 2026-11-21) */}
                  {!s.labor_name && s.category !== "labor" && s.labor_choices?.length > 0 && <span role="group" aria-label={tx("Labor for {{tag}}", { tag: s.tag })} className="make-cond-labor" style={{ display: "flex", flexWrap: "wrap", gap: 4, marginTop: 4 }}>
                    {s.labor_choices.map((x) => <button key={x.id} type="button" className="ot-btn ot-btn-sm" aria-pressed={rowLabor[s.item_id] === x.id}
                      onClick={() => setRowLabor((m) => ({ ...m, [s.item_id]: m[s.item_id] === x.id ? "" : x.id }))}>+ {x.name}{x.unit_cost != null ? ` $${x.unit_cost}` : ""}</button>)}
                  </span>}</td>
              </tr>)}</tbody></table>
            </section>;
          })}
          {!rows.length && !err && <p className="ot-help">{tx("No items to make conditions from.")}</p>}
        </div>
      </>}
      {err && <p role="alert" style={{ color: "var(--c-danger)", padding: "0 var(--sp-4)" }}>{err}</p>}
      <div className="make-cond-foot">
        {missing > 0 && <span className="ot-help" style={{ color: "var(--c-warning)" }}>{missing} {" "}<Tx k={"checked item<0/> a trade."} c={[missing === 1 ? " needs" : "s need"]} /></span>}
        <span style={{ flex: 1 }} />
        <button type="button" className="ot-btn" onClick={onClose} disabled={busy}>{tx("Cancel")}</button>
        <button type="button" className="ot-btn ot-btn-primary" disabled={busy || !picks.length || missing > 0} onClick={make}>
          {busy ? tx("Saving…") : tx("Make {{length}} condition{{v1}}", { length: picks.length, v1: picks.length === 1 ? "" : "s" })}</button>
      </div>
    </div>
  </div>;
}
