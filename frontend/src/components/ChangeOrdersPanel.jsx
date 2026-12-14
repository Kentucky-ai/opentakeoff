import { formatMoney } from "../lib/displayFormat.js";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { isBidLocked } from "../lib/bidLock.js";
import { Icon } from "../brand/icons.jsx";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";
import { promptDialog } from "../lib/dialogs.js";
import { parseAward } from "../lib/bidResult.js";
import { formatQty } from "../lib/addendumMoney.js";

const REFUSED_UNWRITTEN = new Set(["nothing_changed", "bid_includes_change", "empty_baseline"]);
const cats = ["labor", "material", "equipment", "subcontract", "other", "travel"];
const money = (n, currency = "USD") => formatMoney(n || 0, currency);
// a stored quantity as people write it ("96.0" → "96", "100.80000000000001" → "100.8"; B24)
// a unit cost with at least its cents ("6.1" → "6.10", "0.125" kept)
const unitInput = (u) => (u == null || u === "" ? "" : Number(u).toFixed(Math.min(4, Math.max(2, (String(Number(u)).split(".")[1] || "").length))));
const qtyInput = (q) => (q == null || q === "" ? "" : String(Math.round(Number(q) * 10000) / 10000));

/** The G701-style figures for one order, as the backend computes them for its document (change_orders.g701). */
export function g701Figures(data, co) {
  const g = co?.g701 || (data?.orders || []).find((o) => o.id === co?.id)?.g701 || {};
  const num = (v) => (v == null || v === "" ? null : Number(v));
  return { original: num(g.original), prior: num(g.prior_approved) ?? 0, priorCount: g.prior_count ?? 0, sumPrior: num(g.sum_prior),
    change: num(g.this_change) ?? Number(co?.totals?.total || 0), newSum: num(g.new_sum), days: co?.time_days ?? null };
}

export default function ChangeOrdersPanel({ id, project }) {
  const [data, setData] = useState(null);
  const [selected, setSelected] = useState(null);
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState(false);
  const [editorVersion, setEditorVersion] = useState(0);
  const [err, setErr] = useState("");
  const [loadErr, setLoadErr] = useState("");
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState(null);
  const [creditRule, setCreditRule] = useState("");
  const current = useRef(null);
  const writing = useRef(false);
  const acting = useRef(false);
  const failedSave = useRef(null);
  const request = useRef(0);
  const locked = isBidLocked(project);
  const adopt = (value) => {
    current.current = value; setSelected(value);
    // Keep an acknowledged mutation available even when refreshing the list fails.
    if (value) setData((previous) => previous ? { ...previous, orders: previous.orders.some((co) => co.id === value.id)
      ? previous.orders.map((co) => co.id === value.id ? value : co) : [...previous.orders, value] } : previous);
  };
  const refresh = useCallback(async () => {
    const token = ++request.current; setLoading(true); setLoadErr("");
    try {
      const next = await api.changeOrders(id);
      if (token === request.current) setData(next);
      return token === request.current ? next : null;
    } catch (e) { if (token === request.current) setLoadErr(e.message); throw e; }
    finally { if (token === request.current) setLoading(false); }
  }, [id]);
  useEffect(() => {
    if (!locked) return;
    refresh().catch(() => {});
    return () => { request.current++; };
  }, [id, locked, project?.award?.total, refresh]);
  useEffect(() => { if (locked) api.getSettings().then((st) => setCreditRule(st?.co_markup_on_credits || "net_increase")).catch(() => {}); }, [locked]);
  if (!locked) return null;
  async function enterAward() {
    const value = await promptDialog({ title: tx("Award amount"), label: tx("The contract sum from the award letter or contract"), inputMode: "decimal",
      defaultValue: contract?.award_total ?? "", confirmLabel: tx("Save award"), validate: (v) => (String(v).trim() === "" ? "" : parseAward(v).error) });
    if (value === null) return;
    await run(() => api.setAwardTotal(id, String(value).trim() === "" ? null : parseAward(value).value), false);
  }
  async function saveCreditRule(rule) {
    setCreditRule(rule);
    try { await api.saveSettings({ co_markup_on_credits: rule }); } catch (e) { setErr(e.message); }
  }
  async function run(fn, mutates = true) {
    if (acting.current || writing.current || failedSave.current || !data || loading || loadErr) return;
    acting.current = true; request.current++; setBusy(true); setErr("");
    try {
      const value = await fn(); if (value?.id) adopt(value);
      await refresh().catch(() => {});
    }
    catch (e) {
      setErr(e.message);
      // a refusal that wrote nothing ("Nothing changed since bid #1.", "Bid #1 already includes …") needs no refresh
      if (mutates && !REFUSED_UNWRITTEN.has(e.detail?.code)) setLoadErr(tx("Refresh saved change orders before trying again."));
    }
    finally { acting.current = false; setBusy(false); }
  }
  async function persist(change) {
    if (writing.current || acting.current) return;
    writing.current = true; request.current++; setPending(true); setErr("");
    try {
      const next = await api.editChangeOrder(id, change.id, change.body);
      adopt(next); failedSave.current = null; setFailed(null); setEditorVersion((n) => n + 1);
      await refresh().catch(() => {});
    } catch (e) { failedSave.current = change; setFailed(change); setErr(e.message); }
    finally { writing.current = false; setPending(false); }
  }
  function save(fields) {
    if (writing.current || acting.current || failedSave.current || loading || loadErr) return;
    const value = current.current;
    const patch = typeof fields === "function" ? fields(value) : fields;
    persist({ id: value.id, body: { revision: value.revision, ...patch } });
  }
  async function discard() {
    if (writing.current || acting.current) return;
    acting.current = true; setBusy(true);
    try {
      const next = await refresh();
      if (!next) return;
      adopt(next.orders.find((co) => co.id === current.current?.id) || null);
      failedSave.current = null; setFailed(null); setErr(""); setEditorVersion((n) => n + 1);
    } catch { /* Keep the unsaved input and its retry until the saved order can be read. */ }
    finally { acting.current = false; setBusy(false); }
  }
  async function reload() {
    try {
      const next = await refresh();
      if (next && !failedSave.current) {
        if (current.current) adopt(next.orders.find((co) => co.id === current.current.id) || null);
        setErr(""); setEditorVersion((n) => n + 1);
      }
    } catch { /* refresh exposes the load error and leaves the editor intact. */ }
  }
  function lineEdit(lid, field, value) {
    save((co) => ({ lines: co.lines.map((line) => line.id === lid ? { ...line, [field]: value } : line) }));
  }
  const draft = selected?.status === "draft";
  const blocked = busy || pending || loading || !!failed || !!loadErr;
  const rounding = selected ? Number((Number(selected.totals.total) - Number(selected.totals.direct_cost) - selected.totals.steps.reduce((sum, step) => sum + Number(step.amount), 0)).toFixed(2)) : 0;
  const STATUS_WORD = { draft: "Draft", submitted: "Submitted", approved: "Approved", rejected: "Rejected", void: "Void" };
  const contract = data?.contract;
  // One layer (fix round H1, 2026-10-31): no card head or sentence — one bar (the contract value as figures, the picker
  // and the two ways to start one), then the open change order in the project's ruled form.
  return <section className="pu" aria-label={tx("Change orders")}>
    <div className="pu-bar">
      {contract?.contract_total != null
        ? <dl className="pu-figs" title={tx("Contract value = award + approved change orders")}>
          <div><dt>{tx("Contract")}</dt><dd>{money(contract.contract_total, data.currency)}</dd></div>
          <div><dt>{tx("Award")}</dt><dd>{money(contract.award_total, data.currency)}{project?.award?.total_source === "bid" ? <small className="pu-muted">{" "}{tx("(the bid)")}</small> : null}
            {data?.awarded && <button type="button" className="ot-link" style={{ marginLeft: 6 }} disabled={blocked} onClick={enterAward}>{tx("Edit")}</button>}</dd></div>
          <div><dt>{tx("Approved changes")}</dt><dd>{money(contract.approved_change_orders, data.currency)}</dd></div>
        </dl>
        : <span className="pu-count">{data ? <>{tx("No award total recorded")}{data.awarded && <>{" · "}<button type="button" className="ot-link" disabled={blocked} onClick={enterAward}>{tx("Enter the award amount")}</button></>}</> : tx("Loading change orders…")}</span>}
      <span className="pu-push" />
      <select className="ot-input ot-input-sm pu-pick" aria-label={tx("Change order")} disabled={blocked || !data} value={selected?.id || ""} onChange={(e) => adopt(data.orders.find((co) => co.id === e.target.value) || null)}>
        <option value="">{(data?.orders || []).length ? tx("Open a change order · {{length}}", { length: (data?.orders || []).length }) : tx("No change orders yet")}</option>{(data?.orders || []).map((co) => <option key={co.id} value={co.id}>{co.id} · {co.title} · {STATUS_WORD[co.status] || co.status} · {money(co.totals.total, co.currency)}</option>)}
      </select>
      <button type="button" className="ot-btn ot-btn-sm" disabled={blocked || !data} onClick={() => run(() => api.createChangeOrder(id))}>{tx("New change order")}</button>
      <button type="button" className="ot-btn ot-btn-sm" disabled={blocked || !data} title={tx("Price what changed in the takeoff since the awarded bid")} onClick={() => run(() => api.createChangeOrder(id, { from_takeoff: true }))}>{tx("Create from takeoff change")}</button>
    </div>
    {contract?.superseded_orders?.length > 0 && <p className="pu-note" role="status"><Tx k={"Not added to bid #<0/>: <1/> — the repriced bid already carries their takeoff."} c={[contract.bid_number, contract.superseded_orders.map((co) => co.id + " " + tx("(bid #") + co.bid_number + ")").join(", ")]} /></p>}
    {err && <p className="pu-err" role="alert">{err}</p>}
    {loadErr && <div className="pu-actions"><p className="pu-err" role="alert">{loadErr}</p>
      <button type="button" className="ot-btn ot-btn-sm" disabled={busy || pending || loading} onClick={reload}>{tx("Retry change orders")}</button></div>}
    {failed && <div className="pu-actions">
      <button type="button" className="ot-btn ot-btn-sm" disabled={busy || pending || loading || !!loadErr} onClick={() => persist(failedSave.current)}>{tx("Retry change save")}</button>
      <button type="button" className="ot-btn ot-btn-sm" disabled={busy || pending || loading} onClick={discard}>{tx("Discard unsaved change")}</button>
    </div>}
    {pending && <p className="pu-note" role="status">{tx("Saving change…")}</p>}
    {selected && <fieldset key={selected.id + "-" + editorVersion} disabled={blocked} className="pu-edit">
      <div className="pu-edit-head">
        <h3 className="pu-edit-h"><span className="pu-no">{selected.id}</span> · {selected.title || tx("Change order")}</h3>
        <span className="pu-status" data-status={selected.status}>{STATUS_WORD[selected.status] || selected.status}</span>
        <span className="pu-muted">{tx("from bid #")}{selected.bid_number}</span>
        <span className="pu-push pu-total">{money(selected.totals.total, selected.currency)}</span>
        <button type="button" className="ot-btn ot-btn-sm" disabled={busy} onClick={() => run(() => api.exportChangeOrder(id, selected.id), false)}>{tx("Change order PDF")}</button>
      </div>
      {selected.request && <p className="pu-muted">{tx("From the GC's")}{" "}{selected.request.kind === "request" ? tx("change order request") : selected.request.kind.toUpperCase()}{selected.request.number ? ` ${selected.request.number}` : ""}{selected.request.requested_by ? ` · ${selected.request.requested_by}` : ""}{selected.request.respond_by ? " " + tx("· price by {{respond_by}}", { respond_by: selected.request.respond_by }) : ""}{selected.request.stated_amount ? " " + tx("· they stated {{stated_amount}}", { stated_amount: selected.request.stated_amount }) : ""}{(selected.request.documents || []).length ? ` · ${selected.request.documents.join(", ")}` : ""}</p>}
      {selected.submission && <p className="pu-muted" title={selected.submission.seal}>{tx("Submitted seal")}{" "}<span className="pu-no">{selected.submission.seal.slice(0, 12)}</span> · {selected.verified ? "verified" : tx("does not match — restore before approval")}</p>}
      <div className="pu-fields">
        <label className="pu-field is-wide">{tx("Change order title")}<input className="ot-input ot-input-sm" aria-label={tx("Change order title")} defaultValue={selected.title} readOnly={!draft} onBlur={(e) => { if (draft && e.target.value !== current.current.title) save({ title: e.target.value }); }} /></label>
        <label className="pu-field is-wide">{tx("Description")}<textarea className="ot-input" aria-label={tx("Change order description")} defaultValue={selected.description} readOnly={!draft} rows={2} onBlur={(e) => { if (draft && e.target.value !== current.current.description) save({ description: e.target.value }); }} /></label>
      </div>
      {selected.source_diff && <p className="pu-muted">{tx("Changed quantities use the saved bid's unit prices and markups, less approved quantity changes. Enter a unit cost for new items.")}</p>}
      {selected.document && <p className="pu-muted" data-co-document>{tx("From {{label}}", { label: selected.document.label })}{selected.document.date ? ` · ${selected.document.date}` : ""}{(selected.document.sheets || []).length ? ` · ${selected.document.sheets.map((sh) => sh.label).join(", ")}` : ""}</p>}
      {(() => { const g = g701Figures(data, selected); const cur = selected.currency; return <dl className="pu-figs pu-g701" data-g701 aria-label={tx("Contract sum")}>
        <div><dt>{tx("Original contract sum")}</dt><dd>{g.original == null ? "—" : money(g.original, cur)}</dd></div>
        <div><dt>{tx("Prior approved changes")}</dt><dd>{money(g.prior, cur)}</dd></div>
        <div><dt>{tx("This change")}</dt><dd>{money(g.change, cur)}</dd></div>
        <div><dt>{tx("New contract sum")}</dt><dd>{g.newSum == null ? "—" : money(g.newSum, cur)}</dd></div>
        <div><dt>{tx("Contract time")}</dt><dd>{draft
          ? <input className="ot-input ot-input-sm pu-num" aria-label={tx("Contract time change in days")} type="number" step="1" defaultValue={selected.time_days ?? ""} placeholder={tx("days")}
              onBlur={(e) => { if (e.target.value !== String(selected.time_days ?? "")) save({ time_days: e.target.value === "" ? null : e.target.value }); }} />
          : g.days == null ? tx("not stated") : tx("{{n}} days", { n: g.days })}</dd></div>
      </dl>; })()}
      <div className="set-table-wrap" style={{ "--set-table-min": "900px" }}><table className="set-table pu-lines" aria-label={`${selected.id} lines`}><thead><tr>
        {[tx("Work"), tx("Category"), tx("Cost code"), tx("Qty"), tx("Unit"), tx("Unit cost"), tx("Cost"), ""].map((name, i) => <th key={i} data-num={[3, 5, 6].includes(i) ? "" : undefined}>{name || <span className="set-sr">{tx("Remove")}</span>}</th>)}
      </tr></thead><tbody>{selected.lines.map((line, i) => <tr key={line.id}>
        <td><input className="ot-input ot-input-sm pu-wide" aria-label={tx("Change work") + " " + (i + 1)} defaultValue={line.description} readOnly={!draft} onBlur={(e) => { if (draft && e.target.value !== line.description) lineEdit(line.id, "description", e.target.value); }} />
          {(line.origin?.sheets || []).length > 0 && <small className="pu-muted" data-line-sheets style={{ display: "block" }}>{line.origin.sheets.map((sh) => sh.label + ((sh.rev || 1) > 1 ? ` (${tx("rev")} ${sh.rev})` : "")).join(", ")}</small>}</td>
        <td><select className="ot-input ot-input-sm" aria-label={tx("Change category") + " " + (i + 1)} value={line.category} disabled={!draft} onChange={(e) => lineEdit(line.id, "category", e.target.value)}>{cats.map((cat) => <option key={cat}>{cat}</option>)}</select></td>
        <td><input className="ot-input ot-input-sm pu-code" aria-label={tx("Change cost code") + " " + (i + 1)} defaultValue={line.cost_code} readOnly={!draft} onBlur={(e) => { if (draft && e.target.value !== line.cost_code) lineEdit(line.id, "cost_code", e.target.value); }} /></td>
        <td data-num=""><input className="ot-input ot-input-sm pu-num" aria-label={tx("Change quantity") + " " + (i + 1)} type="number" step="any" defaultValue={qtyInput(line.qty)} readOnly={!draft} onBlur={(e) => { if (draft && e.target.value !== qtyInput(line.qty)) lineEdit(line.id, "qty", e.target.value); }} />
          {!draft && line.qty != null && <span className="set-sr">{formatQty(line.qty)}</span>}</td>
        <td><input className="ot-input ot-input-sm pu-unit" aria-label={tx("Change unit") + " " + (i + 1)} defaultValue={line.unit} readOnly={!draft} onBlur={(e) => { if (draft && e.target.value !== line.unit) lineEdit(line.id, "unit", e.target.value); }} /></td>
        <td data-num=""><span className="pu-cost">
          <input className="ot-input ot-input-sm pu-num" aria-label={tx("Change unit cost") + " " + (i + 1)} type="number" step="any" min={line.origin?.frozen_unit_cost != null ? undefined : "0"} defaultValue={unitInput(line.unit_cost)} readOnly={!draft || line.origin?.frozen_unit_cost != null} onBlur={(e) => { if (draft && line.origin?.frozen_unit_cost == null && (line.unit_cost == null || e.target.value === "" ? e.target.value !== unitInput(line.unit_cost) : Number(e.target.value) !== Number(unitInput(line.unit_cost)))) lineEdit(line.id, "unit_cost", e.target.value); }} />
          {line.origin?.frozen_unit_cost != null && <span className="pu-muted">{tx("Frozen rate")}</span>}
          <label className="pu-check"><input type="checkbox" checked={line.taxable} disabled={!draft} onChange={(e) => lineEdit(line.id, "taxable", e.target.checked)} />{" "}{tx("Taxable")}</label>
        </span></td>
        {line.extended == null ? <td className="pu-words-cell" data-muted="">{tx("Enter cost / qty")}</td> : <td data-num="">{money(line.extended, selected.currency)}</td>}
        <td className="pu-open">{draft && <button type="button" className="ot-icon-btn pu-remove" aria-label={tx("Remove change line") + " " + (i + 1)} title={tx("Remove this line")} onClick={() => save((co) => ({ lines: co.lines.filter((l) => l.id !== line.id) }))}><Icon name="trash" size={15} /></button>}</td>
      </tr>)}</tbody></table></div>
      <details className="pu-calc"><summary>{tx("Saved markups and calculation")}</summary><dl className="pu-calc-list">
        <div><dt>{tx("Direct cost")}</dt><dd>{money(selected.totals.direct_cost, selected.currency)}</dd></div>
        {selected.totals.steps.map((step) => <div key={step.id}><dt>{step.name} · {step.kind === "round" ? "to " + step.round_to : step.rate_pct + "%"}</dt><dd>{money(step.amount, selected.currency)}</dd></div>)}
        {rounding !== 0 && <div><dt>{tx("Rounding to cents")}</dt><dd>{money(rounding, selected.currency)}</dd></div>}
        <div><dt>{tx("Labor · material · equipment · subcontract")}</dt><dd>{["labor", "material", "equipment", "subcontract"].map((c) => money(selected.totals.by_category?.[c] || 0, selected.currency)).join(" · ")}</dd></div>
        {selected.credit_markup === "net_increase" && Number(selected.totals.direct_cost) < 0 && <div><dt>{tx("Credit")}</dt><dd>{tx("at net cost: no overhead or profit on a net decrease (A201 §7.3.8)")}</dd></div>}
      </dl>
      <label className="pu-muted" style={{ display: "inline-flex", gap: 6, alignItems: "center", marginTop: 8 }}>{tx("Overhead and profit on credits (new change orders)")}
        <select className="ot-input ot-input-sm" value={creditRule || "net_increase"} onChange={(e) => saveCreditRule(e.target.value)}>
          <option value="net_increase">{tx("Net increase only (A201 §7.3.8)")}</option>
          <option value="full">{tx("Credits carry the markups")}</option>
        </select></label></details>
      <div className="pu-actions">
        {draft && <><button type="button" className="ot-btn ot-btn-sm" onClick={() => save((co) => ({ lines: [...co.lines, { description: tx("New work"), qty: 1, unit: "ea", category: "material", taxable: true, unit_cost: null }] }))}>{tx("Add change line")}</button>
          <button type="button" className="ot-btn ot-btn-sm" disabled={busy || !selected.lines.length || selected.totals.unpriced > 0 || selected.totals.needs_qty > 0} onClick={() => run(() => api.changeOrderStatus(id, current.current.id, { revision: current.current.revision, status: "submitted" }))}>{tx("Submit change order")}</button></>}
        {selected.status === "submitted" && <><button type="button" className="ot-btn ot-btn-sm" disabled={busy || !data?.awarded || !selected.verified} onClick={() => run(() => api.changeOrderStatus(id, current.current.id, { revision: current.current.revision, status: "approved" }))}>{tx("Approve change order")}</button>
          <button type="button" className="ot-btn ot-btn-sm" disabled={busy || !selected.verified} onClick={() => run(() => api.changeOrderStatus(id, current.current.id, { revision: current.current.revision, status: "rejected" }))}>{tx("Reject change order")}</button></>}
        {["draft", "submitted"].includes(selected.status) && <button type="button" className="ot-btn ot-btn-sm pu-void" disabled={busy} onClick={() => run(() => api.changeOrderStatus(id, current.current.id, { revision: current.current.revision, status: "void" }))}>{tx("Void change order")}</button>}
      </div>
    </fieldset>}
  </section>;
}


export function PurchaseOrdersExports({ id, bare = false }) {
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  async function download(format) {
    setBusy(format); setErr("");
    try { await api.exportPO(id, format); }
    catch (e) { setErr(e.message); }
    finally { setBusy(""); }
  }
  // bare: the two export buttons only, for a stage toolbar (Purchasing, 2026-10-31)
  if (bare) return <>{["xlsx", "csv"].map((format) => <button type="button" className="ot-btn ot-btn-sm" key={format} disabled={!!busy} onClick={() => download(format)}
    title={tx("Buy quantities and costs, grouped by vendor")}>{busy === format ? tx("Building…") : "PO " + format.toUpperCase()}</button>)}
    {err && <span role="alert" className="pw-err">{err}</span>}</>;
  return <section className="ot-card" aria-label={tx("Purchase order exports")}>
    <div className="ot-card-head"><div><h2>{tx("Purchase orders")}</h2><p>{tx("Export buy quantities and costs, grouped by vendor. Available as XLSX and CSV.")}</p></div>
      <div style={{ display: "flex", gap: 8 }}>
        {["xlsx", "csv"].map((format) => <button className="ot-btn ot-btn-sm" key={format} disabled={!!busy} onClick={() => download(format)}>{busy === format ? tx("Building…") : "PO " + format.toUpperCase()}</button>)}
      </div></div>{err && <div className="ot-card-body"><p role="alert" style={{ color: "var(--c-danger)" }}>{err}</p></div>}
  </section>;
}
