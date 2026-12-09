// Beside the addendum records (revisions plan 1.6 / 3.5): the bid-day checklist the Proposal shows, and the GC's
// change-order requests from the Inbox (PCO, CCD) listed as post-award change documents with the records.
import React, { useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { formatMoney } from "../lib/displayFormat.js";
import { bidDayChecklist, moneyStateText } from "../lib/bidDayChecklist.js";
import { kindWord } from "../lib/revisionText.js";
import { tx } from "../i18n/index.js";

/** The GC's PCO / CCD requests as change documents (read from the change orders the Inbox made). */
export function ChangeRequestList({ projectId, requests = [] }) {
  if (!requests.length) return null;
  return (
    <section data-change-requests style={{ maxWidth: 1400, margin: "0 auto 22px", background: "var(--paper-bright)", border: "1px solid var(--ink-faint)" }}
      aria-label={tx("Change-order requests")}>
      <h3 style={{ margin: 0, padding: "10px 14px", fontFamily: "var(--f-body)", fontSize: 14, fontWeight: 600, borderBottom: "1px solid var(--ink-faint)" }}>
        {tx("Change-order requests")}<span style={{ fontWeight: 400, fontSize: 13, color: "var(--ink-muted)" }}>{" · "}{tx("after award, from the Inbox")}</span></h3>
      <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
        {requests.map((d) => (
          <li key={d.id} data-change-request={d.id} data-kind={d.kind} style={{ padding: "8px 14px", borderBottom: "1px solid var(--ink-faint)", display: "flex", gap: 12, flexWrap: "wrap", alignItems: "baseline", fontSize: 14 }}>
            <strong style={{ fontFamily: "var(--f-display)" }}>{kindWord(d.kind)}{d.number ? ` ${d.number}` : ""}</strong>
            <span>{d.title}</span>
            <span style={{ fontSize: 13, color: d.money_state === "agreed" ? "var(--c-positive)" : "var(--c-warning)" }}>{moneyStateText(d.money_state)}</span>
            {d.total != null && d.total !== "" && <span style={{ fontSize: 13, color: "var(--ink-muted)" }}>{formatMoney(Number(d.total), d.currency)}</span>}
            {d.respond_by && <span style={{ fontSize: 13, color: "var(--ink-muted)" }}>{tx("pricing due {{date}}", { date: d.respond_by })}</span>}
            <span style={{ flex: 1 }} />
            <Link className="ot-btn ot-btn-sm" to={`/projects/${encodeURIComponent(projectId)}#purchasing`}>{tx("Open {{id}} in Purchasing", { id: d.id })}</Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** The bid-day checklist for the Proposal: reads GET /addenda itself (records, numbering gaps). */
export function BidDayChecklist({ projectId, bidDue = "", version = "", onGo }) {
  const [payload, setPayload] = useState(null);
  useEffect(() => { let live = true; api.listAddenda(projectId).then((r) => { if (live) setPayload(r); }).catch(() => {}); return () => { live = false; }; }, [projectId, version]);
  const rows = bidDayChecklist(payload, { bidDue });
  if (!rows) return null;
  const open = rows.filter((r) => !r.ok).length;
  return (
    <div data-bid-day-checklist style={{ margin: "0 0 12px", padding: "8px 10px", border: "1px solid var(--ink-faint)", background: "var(--paper-bright)" }}>
      <div style={{ display: "flex", gap: 10, alignItems: "baseline", flexWrap: "wrap", marginBottom: 4 }}>
        <strong style={{ fontSize: 13.5 }}>{tx("Bid-day checklist")}</strong>
        <span style={{ fontSize: 13, color: open ? "var(--c-warning)" : "var(--c-positive)" }}>
          {open === 0 ? tx("ready") : open === 1 ? tx("1 thing left") : tx("{{n}} things left", { n: open })}</span>
        {onGo && <button type="button" className="ot-link" onClick={() => onGo("documents", "addenda")}>{tx("Open Documents › Addenda")}</button>}
      </div>
      <ul style={{ listStyle: "none", margin: 0, padding: 0, fontSize: 13 }}>
        {rows.map((r) => (
          <li key={r.key} data-check={r.key} data-ok={r.ok ? "1" : "0"} style={{ display: "grid", gridTemplateColumns: "14px minmax(100px, 170px) 1fr", gap: 8, alignItems: "baseline", padding: "2px 0" }}>
            <span aria-hidden="true" style={{ width: 14, color: r.ok ? "var(--c-positive)" : r.blocking ? "var(--c-danger)" : "var(--c-warning)", fontWeight: 700 }}>{r.ok ? "✓" : r.blocking ? "✕" : "•"}</span>
            <span style={{ color: "var(--ink)" }}>{r.label}{!r.ok && r.blocking ? <span className="set-sr">{" "}{tx("(blocks sending the bid)")}</span> : null}</span>
            <span style={{ color: "var(--ink-muted)" }}>{r.detail}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
