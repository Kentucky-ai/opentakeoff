import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { formatDay, formatMoney } from "../lib/displayFormat.js";
import { plural } from "../lib/vocabulary.js";
import { Icon } from "../brand/icons.jsx";
import ListMore from "./ListMore.jsx";
import { tx } from "../i18n/index.js";

// Purchase orders to vendors (backend/purchase_orders.py), on a won project only: drafted from the awarded bid (one per
// vendor, the company's PO numbers), edited while a draft, sent by a person (a draft in their own mailbox by default),
// then moved along as the vendor confirms and the material arrives. A vendor's confirmation in the Inbox moves it too.
const label = (s) => String(s || "").replace(/_/g, " ");
const NEXT_LABEL = { sent: tx("Mark sent (emailed outside OpenTakeoff)"), acknowledged: tx("Vendor confirmed"), partially_received: tx("Partly received"),
  received: tx("Received"), cancelled: tx("Cancel PO") };

export default function PurchasingPanel({ id, project }) {
  const won = project?.status === "won" || !!project?.award;
  const [data, setData] = useState(null);
  const [selectedId, setSelectedId] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [note, setNote] = useState("");
  const refresh = useCallback(async () => {
    const next = await api.purchaseOrders(id);
    setData(next);
    return next;
  }, [id]);
  useEffect(() => { if (won) refresh().catch((e) => setErr(e.message)); }, [won, refresh]);
  // bounded (owner: pages must not grow without end): the first fifteen orders, the rest on request; the open PO always shows
  // (declared before the early return: a hook after it is React error #300)
  const [limit, setLimit] = useState(15);
  if (!won) return null;
  const orders = data?.orders || [];
  const po = orders.find((o) => o.id === selectedId) || null;
  const at = orders.findIndex((o) => o.id === selectedId);
  const reach = Math.max(limit, at + 1);
  const draft = po?.status === "draft";
  async function run(fn, after) {
    setBusy(true); setErr(""); setNote("");
    try { const out = await fn(); await refresh(); if (after) after(out); }
    catch (e) { setErr(e.detail?.message || e.message); }
    finally { setBusy(false); }
  }
  const save = (fields) => run(() => api.editPurchaseOrder(id, po.id, { revision: po.revision, ...fields }));
  const lineEdit = (lid, field, value) => save({ lines: po.lines.map((l) => (l.id === lid ? { ...l, [field]: value } : l)) });
  const STATUS_WORD = { draft: "Draft", sent: "Sent", acknowledged: "Confirmed", partially_received: "Partly received", received: "Received", cancelled: "Cancelled" };
  const statusText = (st) => STATUS_WORD[st] || label(st);
  // numbers in the table's mono, words in the body face (owner legibility rules)
  const total = (o) => (o.totals?.total != null ? formatMoney(o.totals.total, o.currency)
    : <>{formatMoney(o.totals?.known_cost || 0, o.currency)}<span className="pu-words"> + {o.totals?.unpriced}{" "}{tx("not priced")}</span></>);
  // One layer (fix round H1, 2026-10-31): no card head or sentence — a one-line bar (the count, then Draft POs), the
  // orders as a ruled table, and the open PO below it in the same rules as the project's other forms.
  return (
    <section className="pu" aria-label={tx("Purchasing")}>
      <div className="pu-bar">
        <span className="pu-count">{data ? (orders.length ? plural(orders.length, "purchase order") : tx("No purchase orders yet")) : tx("Loading purchase orders…")}</span>
        <button type="button" className="ot-btn ot-btn-sm" disabled={busy || !data} title={tx("One draft per vendor from the awarded bid; nothing is sent until you click Send")}
          onClick={() => run(() => api.createPurchaseOrders(id), (out) => {
            setNote(out.created.length ? tx("Drafted {{map2}}.", { map2: out.created.map((c) => c.number + " · " + c.vendor).join(", ") }) : tx("Every vendor on the bid already has an open PO."));
            if (out.created[0]) setSelectedId(out.created[0].id);
          })}>{tx("Draft POs from the awarded bid")}</button>
      </div>
      {err && <p className="pu-err" role="alert">{err}</p>}
      {note && <p className="pu-note" role="status">{note}</p>}
      {orders.length > 0 && <div className="set-table-wrap" style={{ "--set-table-min": "640px" }}><table className="set-table pu-table" aria-label={tx("Purchase orders")}>
        <thead><tr><th>PO</th><th>{tx("Vendor")}</th><th>{tx("Status")}</th><th data-num="">{tx("Total")}</th><th>{tx("Expected")}</th><th><span className="set-sr">{tx("Open")}</span></th></tr></thead>
        <tbody>{orders.slice(0, reach).map((o) => <tr key={o.id} aria-selected={o.id === selectedId}>
          <td data-code="">{o.number}</td><td>{o.vendor}</td>
          <td><span className="pu-status" data-status={o.status}>{statusText(o.status)}</span></td>
          <td data-num="">{total(o)}</td>
          <td data-muted={o.expected_date ? undefined : ""}>{o.expected_date ? formatDay(o.expected_date) : tx("Not set")}</td>
          <td className="pu-open"><button type="button" className="ot-btn ot-btn-sm" aria-expanded={o.id === selectedId} onClick={() => setSelectedId(o.id === selectedId ? "" : o.id)}>{o.id === selectedId ? tx("Close") : tx("Open")}</button></td>
        </tr>)}</tbody></table>
        <ListMore shown={Math.min(reach, orders.length)} total={orders.length} page={15} onLimit={setLimit} noun={tx("purchase orders")} /></div>}
      {po && <fieldset key={po.id + "-" + po.revision} disabled={busy} className="pu-edit">
        <div className="pu-edit-head">
          <h3 className="pu-edit-h"><span className="pu-no">{po.number}</span> · {po.vendor}</h3>
          <span className="pu-status" data-status={po.status}>{statusText(po.status)}</span>
          {po.bid_number ? <span className="pu-muted">{tx("from bid #")}{po.bid_number}</span> : null}
          <button type="button" className="ot-btn ot-btn-sm pu-push" onClick={() => run(() => api.purchaseOrderPdf(id, po.id, po.number))}>{tx("PO PDF")}</button>
        </div>
        <div className="pu-fields">
          <label className="pu-field">{tx("Vendor email")}<input className="ot-input ot-input-sm" aria-label={tx("Vendor email")} defaultValue={po.vendor_email} readOnly={!draft} placeholder="orders@vendor" onBlur={(e) => { if (draft && e.target.value !== po.vendor_email) save({ vendor_email: e.target.value }); }} /></label>
          <label className="pu-field">{tx("Required by")}<input className="ot-input ot-input-sm" type="date" aria-label={tx("Required by")} defaultValue={po.required_date} onBlur={(e) => { if (e.target.value !== po.required_date) save({ required_date: e.target.value }); }} /></label>
          <label className="pu-field">{tx("Ship to")}<input className="ot-input ot-input-sm" aria-label={tx("Ship to")} defaultValue={po.ship_to} readOnly={!draft} onBlur={(e) => { if (draft && e.target.value !== po.ship_to) save({ ship_to: e.target.value }); }} /></label>
        </div>
        <div className="set-table-wrap" style={{ "--set-table-min": "720px" }}><table className="set-table pu-lines" aria-label={`${po.number} lines`}><thead><tr>
          <th>{tx("Item")}</th><th>{tx("Tag")}</th><th data-num="">{tx("Qty")}</th><th>{tx("Unit")}</th><th data-num="">{tx("Unit cost")}</th><th data-num="">{tx("Extended")}</th><th><span className="set-sr">{tx("Remove")}</span></th>
        </tr></thead><tbody>{po.lines.map((l, i) => <tr key={l.id}>
          <td data-wrap="">{l.item}{l.warning ? <span className="pu-warn">{l.warning}</span> : null}</td><td data-code="">{l.finish_tag}</td>
          <td data-num=""><input className="ot-input ot-input-sm pu-num" aria-label={tx("PO quantity") + " " + (i + 1)} type="number" step="any" defaultValue={l.qty ?? ""} readOnly={!draft} onBlur={(e) => { if (draft && e.target.value !== String(l.qty ?? "")) lineEdit(l.id, "qty", e.target.value); }} /></td>
          <td>{l.unit}</td>
          <td data-num=""><input className="ot-input ot-input-sm pu-num" aria-label={tx("PO unit cost") + " " + (i + 1)} type="number" step="any" defaultValue={l.unit_cost ?? ""} readOnly={!draft} onBlur={(e) => { if (draft && e.target.value !== String(l.unit_cost ?? "")) lineEdit(l.id, "unit_cost", e.target.value); }} /></td>
          {l.extended == null ? <td className="pu-words-cell" data-muted="">{tx("Not priced")}</td> : <td data-num="">{formatMoney(l.extended, po.currency)}</td>}
          <td className="pu-open">{draft && <button type="button" className="ot-icon-btn pu-remove" aria-label={tx("Remove PO line") + " " + (i + 1)} title={tx("Remove this line")} onClick={() => save({ lines: po.lines.filter((x) => x.id !== l.id) })}><Icon name="trash" size={15} /></button>}</td>
        </tr>)}</tbody></table></div>
        <label className="pu-field">{tx("Notes to the vendor")}<textarea className="ot-input" aria-label={tx("PO notes")} rows={2} defaultValue={po.notes} onBlur={(e) => { if (e.target.value !== po.notes) save({ notes: e.target.value }); }} /></label>
        {(po.acknowledgements || []).length > 0 && <p className="pu-muted">{tx("Vendor confirmed")}{" "}{po.acknowledgements.map((a) => `${formatDay(a.at) || String(a.at).slice(0, 10)}${a.ship_date ? tx(", ships {{v1}}", { v1: formatDay(a.ship_date) || a.ship_date }) : ""}${(a.backorders || []).length ? tx("; backordered: {{backorders2}}", { backorders2: a.backorders.join("; ") }) : ""}`).join(" · ")}</p>}
        <div className="pu-actions">
          {["draft", "sent", "acknowledged", "partially_received"].includes(po.status) && <button type="button" className="ot-btn ot-btn-sm" disabled={busy || !po.vendor_email || !po.lines.length}
            title={po.vendor_email ? tx("A draft in your own mailbox by default") : tx("Add the vendor's email first")}
            onClick={() => run(() => api.sendPurchaseOrder(id, po.id, { confirm_resend: po.status !== "draft" }), (out) => setNote(out.drafted ? tx("{{number}} is drafted in {{v1}}: send it from there.", { number: po.number, v1: out.mailbox || tx("your mailbox") }) : tx("{{number}} sent to {{vendor_email}}.", { number: po.number, vendor_email: po.vendor_email })))}>
            {po.status === "draft" ? tx("Send to the vendor") : tx("Send again")}</button>}
          {(data?.transitions?.[po.status] || []).map((st) => <button type="button" key={st} className="ot-btn ot-btn-sm" disabled={busy} onClick={() => run(() => api.purchaseOrderStatus(id, po.id, { status: st, revision: po.revision }))}>{NEXT_LABEL[st] || label(st)}</button>)}
        </div>
      </fieldset>}
    </section>
  );
}
