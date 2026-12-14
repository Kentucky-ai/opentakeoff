// AddendumMoney — the money and the acknowledgement of one addendum (research plan 0.2, 0.6, 3.1-3.5; B01, B07,
// B21-B24). Mounted per record by AddendaPanel; AddendaMoneySummary is the project roll-up there, and
// AddendaDashboardRows the Overview's "What changed" rows.
//
//   * Acknowledgement is the estimator's own act: recording files the addendum and its acknowledgement is PENDING until
//     someone acknowledges it here or on the proposal. The line printed is "Addendum No. 1 dated <date>".
//   * "Change since <label>": the addendum's window on the estimate (backend/addenda_money.py) — quantities rounded with
//     their units, the rows that changed on the sheets it delivered first, the other changes since it was recorded
//     apart, money split sell / direct / markup with rows that add up, every row reachable ("Show all N").
//   * Bid week: Mark priced (closes the window: "After Addendum N"), Reprice bid from this addendum (the new freeze is
//     tagged with it). After award: Create change order from the window — not offered when the frozen bid already
//     includes the addendum (B01); Purchasing's "Create from takeoff change" is the way for changes since the bid.
import React, { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { formatDay, formatMoney, formatUnitMoney } from "../lib/displayFormat.js";
import { blockingWarnings, buckets, categoryLabel, headlineParts, qtyText, reconciliationParts, sheetsText, signedMoney,
  signedQty, warningText, ROW_LIMIT } from "../lib/addendumMoney.js";
import { addendaLag, recordedAddendumNumbers } from "../lib/addendaIncluded.js";
import { tx } from "../i18n/index.js";
import { labelText, recordLabel } from "../lib/revisionText.js";
import { Tx } from "../i18n/Tx.jsx";

const small = { fontSize: 12.5, color: "var(--ink-muted)" };
const cell = { padding: "6px 8px", textAlign: "left", verticalAlign: "top", borderBottom: "1px solid var(--ink-faint)" };
const num = { ...cell, textAlign: "right", whiteSpace: "nowrap", fontVariantNumeric: "tabular-nums" };
const MONEY_STATES = ["", "no_cost_impact", "pricing_requested", "directed_unpriced", "agreed"];
const moneyStateLabel = (s) => ({ "": tx("Not set"), no_cost_impact: tx("No cost impact"), pricing_requested: tx("Pricing requested"),
  directed_unpriced: tx("Directed, not priced yet"), agreed: tx("Price agreed") })[s] || s;
const errText = (e) => (e?.detail && typeof e.detail === "object" ? e.detail.message : null) || e?.message || String(e);

/** The acknowledgement bar: pending / acknowledged (with the line the proposal prints) / not needed after award. */
export function AddendumAck({ projectId, record, readOnly = false, onChanged }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [state, setState] = useState(null);   // the server's answer after a click, until the record reloads
  useEffect(() => { setState(null); }, [record.ack, record.ack_line]);
  const ack = state?.ack || record.ack || "pending";
  const line = state ? state.ack_line : record.ack_line;
  if (ack === "not_required") return null;
  async function set(on) {
    setBusy(true); setErr("");
    try { const r = await api.acknowledgeAddendum(projectId, record.id, on); setState(r); onChanged?.(); }
    catch (e) { setErr(errText(e)); }
    finally { setBusy(false); }
  }
  const pending = ack === "pending";
  return <div data-addendum-ack={ack} role="group" aria-label={tx("Acknowledgement")}
    style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap", padding: "8px 14px", borderBottom: "1px solid var(--ink-faint)",
      background: pending ? "color-mix(in srgb, var(--c-warning) 9%, var(--paper-bright))" : undefined }}>
    {pending
      ? <span style={{ fontSize: 13.5, color: "var(--ink)" }}><strong style={{ color: "var(--c-warning)" }}>{tx("Not acknowledged")}</strong>{" · "}
          {tx("{{label}} is recorded but not acknowledged on the proposal.", { label: recordLabel(record) })}</span>
      : <span style={{ fontSize: 13.5, color: "var(--ink)" }}><strong style={{ color: "var(--c-positive)" }}>{tx("Acknowledged")}</strong>{" · "}
          <Tx k={"The proposal lists <0/>."} c={[<q>{line || record.ack_suggested}</q>]} /></span>}
    <span style={{ flex: 1 }} />
    {!readOnly && (pending
      ? <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" disabled={busy} onClick={() => set(true)}
          title={tx("Adds “{{line}}” to the proposal's Addenda acknowledged", { line: record.ack_suggested || recordLabel(record) })}>{tx("Acknowledge on proposal")}</button>
      : <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" disabled={busy} onClick={() => set(false)}>{tx("Undo acknowledgement")}</button>)}
    {err && <span role="alert" style={{ color: "var(--c-danger)", fontSize: 12.5, width: "100%" }}>{err}</span>}
  </div>;
}

function Rows({ rows, currency, label }) {
  return <div style={{ overflowX: "auto" }}><table aria-label={label} style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
    <thead><tr>
      <th style={cell}>{tx("Item")}</th><th style={cell}>{tx("Role")}</th><th style={cell}>{tx("Sheets")}</th>
      <th style={num}>{tx("Before")}</th><th style={num}>{tx("After")}</th><th style={num}>{tx("Qty change")}</th>
      <th style={num}>{tx("Unit price (bid)")}</th><th style={num}>{tx("Direct cost change")}</th>
    </tr></thead>
    <tbody>{rows.map((r, i) => <tr key={i} data-row={r.attributed}>
      <td style={cell}>{r.item}{r.new_item ? <small style={{ ...small, marginLeft: 6 }}>{tx("new")}</small> : r.removed ? <small style={{ ...small, marginLeft: 6 }}>{tx("removed")}</small> : null}</td>
      <td style={cell}>{categoryLabel(r)}</td>
      <td style={cell}>{sheetsText(r) || "—"}</td>
      <td style={num}>{qtyText(r.before_qty, r.unit)}</td>
      <td style={num}>{qtyText(r.after_qty, r.unit)}</td>
      <td style={num}>{r.qty_delta == null ? tx("Needs quantity") : signedQty(r.qty_delta, r.unit)}</td>
      <td style={num}>{r.unit_price_frozen == null ? "—" : formatUnitMoney(r.unit_price_frozen, currency)}</td>
      <td style={num}>{r.delta_direct == null ? tx("Unpriced") : signedMoney(r.delta_direct, currency)}</td>
    </tr>)}</tbody>
  </table></div>;
}

/** "Change since <label>": the money view, its warnings and its actions. */
export function AddendumChange({ projectId, record, readOnly = false, onChanged }) {
  const [view, setView] = useState(null);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const [receipt, setReceipt] = useState(null);
  const [all, setAll] = useState(false);
  const [repricing, setRepricing] = useState(false);
  const [reason, setReason] = useState("");
  const [open, setOpen] = useState(false);
  async function load() {
    setBusy("load"); setErr("");
    loadedAt.current = Date.now();
    try { setView(await api.addendumMoney(projectId, record.id)); }
    catch (e) { setErr(errText(e)); }
    finally { setBusy(""); }
  }
  useEffect(() => { if (open) load(); }, [record.priced?.snapshot_id, record.ack]);   // eslint-disable-line react-hooks/exhaustive-deps
  // the bid may have been sent, awarded or repriced on another tab of the project meanwhile: an open view reads again
  // each time it comes back into sight (the Documents stage stays mounted while hidden)
  const ref = useRef(null);
  const loadedAt = useRef(0);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof IntersectionObserver === "undefined") return undefined;
    const io = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting) && el.open && Date.now() - loadedAt.current > 300) load();
    });
    io.observe(el);
    return () => io.disconnect();
  }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  const cur = view?.currency || "USD";
  const money = (n) => formatMoney(n, cur);
  async function act(what, fn, done) {
    setBusy(what); setErr(""); setReceipt(null);
    try { const out = await fn(); if (done) setReceipt(done(out)); await load(); onChanged?.(); }
    catch (e) { setErr(errText(e)); }
    finally { setBusy(""); }
  }
  const markPriced = () => act("priced", () => api.markAddendumPriced(projectId, record.id), () => ({ text: tx("Marked priced: “After {{label}}” is saved in the estimate's versions.", { label: recordLabel(record) }) }));
  const reopen = () => act("priced", () => api.markAddendumPriced(projectId, record.id, { reopen: true }));
  const createCo = () => act("co", () => api.createChangeOrder(projectId, { from_takeoff: true, addendum_id: record.id }),
    (co) => ({ text: tx("{{id}} created from {{label}}: {{total}} draft. Review it under Purchasing › Change orders.", { id: co.id, label: recordLabel(record), total: formatMoney(co.totals?.total, co.currency || cur) }), purchasing: true }));
  async function reprice(e) {
    e.preventDefault();
    await act("reprice", () => api.repriceFromAddendum(projectId, record.id, reason, view?.bid?.number),
      (r) => ({ text: tx("Bid #{{n}} saved from {{label}} · difference {{delta}}", { n: r.freeze.number, label: recordLabel(record), delta: signedMoney(r.delta, cur) }) }));
    setRepricing(false);
  }
  const t = view?.totals || {};
  const head = view && !view.empty ? headlineParts(view) : null;
  const b = view ? buckets(view, { all }) : null;
  const blocking = view ? blockingWarnings(view) : [];
  const priced = view?.addendum?.priced;
  const awarded = !!view?.awarded;
  const includes = !!view?.bid_includes_addendum;
  const canReprice = !!view?.bid && !awarded && !includes;
  return <details ref={ref} data-addendum-money style={{ borderTop: "1px solid var(--ink-faint)" }} onToggle={(e) => { const o = e.currentTarget.open; setOpen(o); if (o && !view && !busy) load(); }}>
    <summary style={{ padding: "8px 14px", cursor: "pointer", fontSize: 13.5, color: "var(--ink)" }}>{tx("Change since")}{" "}{recordLabel(record)}
      {record.priced ? <small style={{ ...small, marginLeft: 8 }}>{tx("priced")}</small> : null}</summary>
    <div style={{ padding: "4px 14px 14px" }}>
      {busy === "load" && !view && <p className="ot-help">{tx("Calculating…")}</p>}
      {err && <p role="alert" style={{ color: "var(--c-danger)", fontSize: 13 }}>{err}</p>}
      {view?.empty && <p data-empty-baseline style={{ fontSize: 13.5, color: "var(--ink)" }}>
        {view.reason === "no_estimate" ? tx("There is no estimate yet, so there is no change to show.")
          : tx("No priced estimate existed when {{label}} was recorded; showing totals, not changes.", { label: recordLabel(record) })}
        {t.after_sell != null && <> {" "}{tx("Estimate now")}{" "}<strong>{money(t.after_sell)}</strong>.</>}</p>}
      {head && <>
        <p data-money-headline style={{ fontSize: 14.5, color: "var(--ink)", margin: "6px 0" }}>
          <strong>{recordLabel(record)}</strong>{" · "}<strong>{head.sell}</strong>{" "}{tx("sell")}{" ("}{head.direct}{" "}{tx("direct")}{head.categories ? `: ${head.categories}` : ""}{")"}
          {" · "}{head.lines === 1 ? tx("1 line") : tx("{{n}} lines", { n: head.lines })}
          {" · "}{priced ? tx("priced {{date}} by {{who}}", { date: formatDay(priced.at), who: priced.by || "—" }) : <em>{tx("open: still changing")}</em>}
        </p>
        <p style={{ ...small, margin: "0 0 6px" }} data-money-totals>
          <Tx k={"Bid <0/> → <1/> · difference <2/> (direct <3/>, markups and tax <4/>)"} c={[money(t.before_sell), money(t.after_sell), signedMoney(t.delta_sell, cur), signedMoney(t.delta_direct, cur), signedMoney(t.delta_markup, cur)]} />
          {" · "}{head.measures === 1 ? tx("1 measure changed") : tx("{{n}} measures changed", { n: head.measures })}
          {view.window?.chained_from ? <>{" · "}{tx("from where {{label}} was priced", { label: labelText(view.window.chained_from.label) })}</> : null}
        </p>
      </>}
      {view && (view.warnings || []).length > 0 && <ul data-money-warnings style={{ margin: "6px 0", paddingLeft: 18, fontSize: 13, color: "var(--ink)" }}>
        {view.warnings.map((w, i) => { const s = warningText(w, view); return s ? <li key={i} data-warning={w.code}>{s}</li> : null; })}</ul>}
      {view && includes && <p data-bid-includes style={{ fontSize: 13, color: "var(--ink)" }}>
        {awarded ? tx("Bid #{{n}} was frozen after {{label}} was recorded, so it already includes this change. Changes since the bid: Purchasing › Change orders › Create from takeoff change.", { n: view.bid?.number, label: recordLabel(record) })
          : view.bid?.addendum_id === record.id ? tx("Bid #{{n}} was repriced from {{label}}: it includes this change.", { n: view.bid?.number, label: recordLabel(record) })
          : tx("Bid #{{n}} was frozen after {{label}} was recorded, so it already includes this change.", { n: view.bid?.number, label: recordLabel(record) })}</p>}
      {head && b && <>
        {b.mineTotal > 0 ? <Rows rows={b.mine} currency={cur} label={tx("From this addendum's sheets")} />
          : <p style={{ fontSize: 13, color: "var(--ink)" }}>{tx("Nothing priced changed on this addendum's sheets.")}</p>}
        {b.otherTotal > 0 && <details data-other-changes style={{ marginTop: 8 }}>
          <summary style={{ cursor: "pointer", fontSize: 13 }}>{tx("Other changes since recording")}{" · "}{b.otherTotal}{" · "}{signedMoney(view.unattributed?.delta_sell, cur)}</summary>
          <Rows rows={b.other} currency={cur} label={tx("Other changes since recording")} /></details>}
        {b.hidden > 0 && <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => setAll(true)} style={{ marginTop: 6 }}>
          {tx("Show all {{n}}", { n: head.allLines })}</button>}
        {all && head.allLines > ROW_LIMIT && <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={() => setAll(false)} style={{ marginTop: 6 }}>
          {tx("Show the first {{n}}", { n: ROW_LIMIT })}</button>}
        {(view.alternates || []).length > 0 && <p style={{ ...small, marginTop: 8 }} data-money-alternates>{tx("Alternates (not in the base totals):")}{" "}
          {view.alternates.map((a) => `${a.label}${a.item ? ` · ${a.item}` : ""} ${signedMoney(a.delta, cur)}`).join("; ")}</p>}
      </>}
      {receipt && <p role="status" style={{ fontSize: 13, color: "var(--ink)" }}>{receipt.text}</p>}
      {view && !readOnly && <div style={{ display: "flex", gap: 8, marginTop: 10, flexWrap: "wrap", alignItems: "center" }}>
        <button type="button" className="ot-btn ot-btn-sm" disabled={!!busy} onClick={load}>{tx("Refresh changes")}</button>
        {!view.empty && (priced
          ? <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" disabled={!!busy} onClick={reopen}>{tx("Reopen pricing")}</button>
          : <button type="button" className="ot-btn ot-btn-sm" disabled={!!busy || blocking.length > 0} onClick={markPriced}
              title={blocking.length ? warningText(blocking[0], view) : tx("Saves “After {{label}}” and closes this addendum's window: later changes land in the next one.", { label: recordLabel(record) })}>
              {tx("Mark {{label}} priced", { label: recordLabel(record) })}</button>)}
        {!view.empty && canReprice && <button type="button" className="ot-btn ot-btn-sm" disabled={!!busy || blocking.length > 0}
          title={blocking.length ? warningText(blocking[0], view) : ""}
          onClick={() => { setRepricing(!repricing); if (!reason) setReason(`${recordLabel(record)}: ${signedMoney(t.delta_sell, cur)}`); }}>{tx("Reprice bid from this addendum")}</button>}
        {!view.empty && awarded && !includes && !(view.change_orders || []).length && <button type="button" className="ot-btn ot-btn-sm" disabled={!!busy || !(view.counts?.this_addendum > 0) || blocking.length > 0}
          onClick={createCo}>{tx("Create change order")}</button>}
        {(view.change_orders || []).map((co) => <span key={co.id} style={small} data-addendum-co={co.id}>{tx("{{id}} · {{status}} · {{total}} (Purchasing › Change orders)", { id: co.id, status: ({ draft: tx("Draft"), submitted: tx("Submitted"), approved: tx("Approved"), rejected: tx("Rejected") })[co.status] || co.status, total: formatMoney(co.total, co.currency || cur) })}</span>)}
        {!view.empty && <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" disabled={!!busy} onClick={() => api.exportAddendumMoney(projectId, record.id, recordLabel(record)).catch((e) => setErr(errText(e)))}>{tx("Export price impact (CSV)")}</button>}
        <label style={{ ...small, display: "inline-flex", gap: 6, alignItems: "center", marginLeft: "auto" }}>{tx("Money")}
          <select className="ot-input ot-input-sm" value={view.addendum?.money_state || ""} disabled={!!busy}
            onChange={(e) => act("state", () => api.setAddendumMoneyState(projectId, record.id, { money_state: e.target.value }))}>
            {MONEY_STATES.map((s) => <option key={s} value={s}>{moneyStateLabel(s)}</option>)}</select></label>
      </div>}
      {repricing && <form onSubmit={reprice} style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "end", marginTop: 12 }}>
        <label className="ot-label" style={{ flex: 1 }}>{tx("Reason for repricing")}<input className="ot-input" required maxLength={2000} value={reason} onChange={(e) => setReason(e.target.value)} /></label>
        <button className="ot-btn ot-btn-primary" disabled={!!busy || !reason.trim()}>{tx("Save repriced bid")}</button>
      </form>}
    </div>
  </details>;
}

/** Everything AddendaPanel mounts under one record. */
export default function AddendumMoney({ projectId, record, readOnly = false, onChanged }) {
  return <div data-addendum-money-block>
    <AddendumAck projectId={projectId} record={record} readOnly={readOnly} onChanged={onChanged} />
    <AddendumChange projectId={projectId} record={record} readOnly={readOnly} onChanged={onChanged} />
  </div>;
}

/** The project roll-up: one row per addendum and the reconciliation line. */
export function AddendaMoneySummary({ projectId, version = "" }) {
  const [data, setData] = useState(null);
  useEffect(() => { let live = true; api.addendaMoney(projectId).then((d) => live && setData(d)).catch(() => live && setData(null)); return () => { live = false; }; }, [projectId, version]);
  const rows = data?.addenda || [];
  if (!rows.length) return null;
  const cur = data.currency || "USD";
  const r = reconciliationParts(data.reconciliation, cur);
  const ackWord = (a) => ({ acknowledged: tx("acknowledged"), pending: tx("not acknowledged"), not_required: tx("after award") })[a] || a;
  return <section data-addenda-money-summary aria-label={tx("Addenda money summary")} style={{ maxWidth: 1400, margin: "0 auto 18px", padding: "10px 14px", background: "var(--paper-bright)", border: "1px solid var(--ink-faint)" }}>
    <h3 style={{ fontFamily: "var(--f-body)", fontSize: 14, fontWeight: 600, margin: "0 0 6px", color: "var(--ink)" }}>{tx("Addenda money summary")}</h3>
    <div style={{ overflowX: "auto" }}><table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
      <thead><tr><th style={cell}>{tx("Addendum")}</th><th style={cell}>{tx("Pricing")}</th><th style={num}>{tx("Change (sell)")}</th><th style={num}>{tx("Other changes")}</th><th style={cell}>{tx("Proposal")}</th></tr></thead>
      <tbody>{rows.map((a) => <tr key={a.id}>
        <td style={cell}>{labelText(a.label)}{a.date ? <small style={{ ...small, marginLeft: 6 }}>{formatDay(a.date)}</small> : null}</td>
        <td style={cell}>{a.empty ? tx("no estimate when recorded") : a.priced ? tx("priced") : tx("open")}{a.money_state ? ` · ${moneyStateLabel(a.money_state)}` : ""}</td>
        <td style={num}>{a.empty || a.delta_sell == null ? "—" : signedMoney(a.delta_sell, cur)}</td>
        <td style={num}>{a.empty || !a.unattributed_sell ? "—" : signedMoney(a.unattributed_sell, cur)}</td>
        <td style={cell} data-ack={a.ack}>{ackWord(a.ack)}</td>
      </tr>)}</tbody></table></div>
    {r && <p data-reconciliation style={{ ...small, margin: "8px 0 0", color: "var(--ink)" }}>
      <Tx k={"Before the first addendum <0/> + addenda <1/> + other changes <2/> + since the last one priced <3/> = now <4/>"} c={[r.baseline, r.addenda, r.unattributed, r.since, <strong>{r.current}</strong>]} />
      {!r.chained && <>{" · "}{tx("an addendum before the last is not marked priced, so windows may overlap")}</>}</p>}
  </section>;
}

/** The Overview's "What changed" rows for addenda: the latest one, its pairing, its money and its acknowledgement. */
export function AddendaDashboardRows({ projectId, records = [], onOpen, version = "" }) {
  const [data, setData] = useState(null);
  useEffect(() => { let live = true; if (records.length) api.addendaMoney(projectId).then((d) => live && setData(d)).catch(() => {}); return () => { live = false; }; }, [projectId, records.length, version]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (!records.length) return null;
  const rows = data?.addenda || records.map((a) => ({ id: a.id, label: a.label, date: a.date, received: a.received || String(a.created_at || "").slice(0, 10),
    ack: a.ack, summary: a.summary, pages: (a.pages || []).length }));
  const latest = [...rows].sort((a, b) => String(b.date || b.received || "").localeCompare(String(a.date || a.received || ""))).slice(0, 2);
  const cur = data?.currency || "USD";
  return latest.map((a) => {
    const s = a.summary || {};
    const paired = (s.linked || 0) + (s.new || 0) + (s.unlinked || 0);
    const toReview = (s.unread || 0) + (s.suggested || 0) + (s.ambiguous || 0);
    const sheets = Math.max(0, (a.pages || 0) - (s.document || 0));   // the narrative's letter pages are not sheets
    const bits = [a.received ? tx("arrived {{date}}", { date: formatDay(a.received) }) : "",
      sheets === 1 ? tx("1 sheet") : tx("{{n}} sheets", { n: sheets }),
      toReview ? tx("{{paired}} paired, {{left}} to review", { paired, left: toReview }) : tx("all paired"),
      a.delta_sell != null && !a.empty ? signedMoney(a.delta_sell, cur) : "",
      a.ack === "pending" ? tx("not acknowledged") : a.ack === "acknowledged" ? tx("acknowledged") : ""].filter(Boolean);
    return <li key={a.id} className="pw-change" data-dashboard-addendum={a.id}>
      <div className="pw-change-text"><span>{labelText(a.label)}</span><small>{bits.join(" · ")}</small></div>
      <button type="button" className="ot-btn ot-btn-sm" onClick={onOpen}>{tx("Review")}</button>
    </li>;
  });
}

const recordedCache = new Map();
const recordedInflight = new Map();     // projectId → the one listAddenda read in flight (many quote rows share it)
/** Documents › Addenda says a record was added, removed or changed: the recorded numbers are read again. */
export const ADDENDA_CHANGED = "ot:addenda-changed";
function readRecorded(projectId) {
  if (!recordedInflight.has(projectId)) {
    const p = api.listAddenda(projectId).then((r) => {
      const n = recordedAddendumNumbers(r?.addenda || []);
      if (recordedInflight.get(projectId) === p) recordedCache.set(projectId, n);
      return n;
    }).finally(() => { if (recordedInflight.get(projectId) === p) recordedInflight.delete(projectId); });
    recordedInflight.set(projectId, p);
  }
  return recordedInflight.get(projectId);
}
/** The project's recorded addendum numbers (one read per project, again after an addendum is recorded or changed). */
function useRecordedAddenda(projectId) {
  const [nums, setNums] = useState(() => recordedCache.get(projectId) || null);
  useEffect(() => {
    if (!projectId) return undefined;
    let live = true;
    const load = () => readRecorded(projectId).then((n) => { if (live) setNums(n); }).catch(() => {});
    if (recordedCache.has(projectId)) setNums(recordedCache.get(projectId)); else load();
    const again = (e) => {
      const pid = e?.detail?.projectId;
      if (pid && pid !== projectId) return;
      recordedCache.delete(projectId);
      recordedInflight.delete(projectId);
      load();
    };
    window.addEventListener(ADDENDA_CHANGED, again);
    window.addEventListener("otp:assistant-wrote", again);
    return () => { live = false; window.removeEventListener(ADDENDA_CHANGED, again); window.removeEventListener("otp:assistant-wrote", again); };
  }, [projectId]);
  return nums || [];
}

/** A sub quote's "Addenda included", typed as the quote says it ("Addenda 1-2 included"), with a red flag when it lags
 *  the addenda recorded on the project (research plan 3.6; regex only, free). */
export function SubQuoteAddendaField({ projectId, quote, onSave }) {
  const recorded = useRecordedAddenda(projectId);
  const lag = addendaLag(quote.addenda || "", recorded);
  const flag = recorded.length > 0 && (!lag.stated || lag.missing.length > 0);
  return <span style={{ display: "inline-flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
    <input aria-label={tx("Addenda included")} className="ot-input" defaultValue={quote.addenda || ""} placeholder={tx("Addenda included, e.g. 1-3")} style={{ width: 170 }}
      onBlur={(e) => { if (e.target.value !== (quote.addenda || "")) onSave(e.target.value); }} />
    {flag && <span role="status" data-addenda-lag style={{ color: "var(--c-danger)", fontSize: 12.5, fontWeight: 600 }}>
      {!lag.stated ? tx("Addenda not stated") : lag.missing.length === 1 ? tx("Addendum {{n}} not confirmed", { n: lag.missing[0] })
        : tx("Addenda {{list}} not confirmed", { list: lag.missing.join(", ") })}</span>}
    {recorded.length > 0 && !flag && <span style={{ color: "var(--c-positive)", fontSize: 12.5 }}>{tx("All recorded addenda included")}</span>}
  </span>;
}
