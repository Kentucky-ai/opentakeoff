import { useEffect, useState } from "react";
import { api } from "../api.js";
import { formatDay, formatMoney } from "../lib/displayFormat.js";
import ListMore from "./ListMore.jsx";

// a version's name may carry the day it was banked as an ISO date ("… — 2026-10-30"): said as a day, like the rest
const label = (s) => bankedName(String(s || "")).replace(/\b(\d{4}-\d{2}-\d{2})(T[\d:.]+(Z|[+-]\d{2}:?\d{2})?)?\b/g, (m, d) => formatDay(d) || m);
import { plural } from "../lib/vocabulary.js";
import { bankedName } from "../lib/builtinNames.js";
import { lineDetails } from "../lib/catchup.js";
import { Icon } from "../brand/icons.jsx";
import { confirmDialog, promptDialog } from "../lib/dialogs.js";
import { toast } from "../lib/toast.js";
import "../styles/estimateGrid.css";
import { tx, appLocale } from "../i18n/index.js";

// i18n: translate values
const KIND = { bid: "Submitted bid", saved: "Saved version", snapshot: "Snapshot", named: "Named snapshot" };
const kindLabel = (v) => (v.kind === "named" && v.auto === "as_submitted" ? tx("Submitted bid") : KIND[v.kind] ? tx(KIND[v.kind]) : v.kind);
const when = (s) => (s ? new Date(s).toLocaleString(appLocale(), { month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit" }) : "");

// The estimate's history in one list (audit #70): submitted bids, saved versions and the snapshots banked before a
// risky change, each with when, who and its bid total, and a line-by-line dollar diff against the estimate as it
// stands (backend /estimate-diff). Replaces four unconnected version lists; the canvas's quantity revisions and the
// frozen bid's reprice stay where they work, and their estimates show up here.
export default function EstimateVersions({ projectId, currency = "USD", revision, onSaveVersion, saving, bare = false }) {
  const [data, setData] = useState(null), [err, setErr] = useState(""), [reload, setReload] = useState(0);
  const [open, setOpen] = useState(null), [diff, setDiff] = useState(null), [diffErr, setDiffErr] = useState(""), [busy, setBusy] = useState(false);
  const [limit, setLimit] = useState(5);   // the newest versions; the rest on request (owner: pages must not grow without end)
  useEffect(() => {
    let live = true; setErr("");
    api.estimateVersions(projectId).then((v) => { if (live) setData(v); }).catch((e) => { if (live) setErr(e.message); });
    return () => { live = false; };
  }, [projectId, revision, reload]);
  const money = (n, c = currency) => (n == null ? "—" : formatMoney(n, c));
  const [snapping, setSnapping] = useState(false);
  // a named bid snapshot ("Bid v1 as sent to Turner"): the totals, every line and the takeoff reference, frozen
  async function snapshot() {
    const name = await promptDialog({ title: tx("Save a snapshot"), label: tx("Name"), placeholder: tx("Bid v1 as submitted"), confirmLabel: tx("Save snapshot"),
      body: tx("Freezes the estimate as it stands — its total, every line and the takeoff it came from — to compare later changes against.") });
    if (name == null || !String(name).trim()) return;
    setSnapping(true);
    try {
      const saved = await api.saveBidSnapshot(projectId, String(name).trim());
      toast(tx("Saved “{{name}}” at {{money}}.", { name: saved.name, money: money(saved.bid_total, saved.currency) }), { key: "snapshot" });
      setReload((n) => n + 1);
    } catch (e) { toast(e.message || tx("The snapshot was not saved."), { tone: "error", key: "snapshot" }); }
    finally { setSnapping(false); }
  }
  async function removeSnapshot(v) {
    if (!(await confirmDialog({ title: tx("Delete “{{label}}”?", { label: v.label }), body: tx("The snapshot is removed for everyone on the project. The estimate itself does not change."), confirmLabel: tx("Delete snapshot"), tone: "danger" }))) return;
    try { await api.deleteBidSnapshot(projectId, v.ref); setReload((n) => n + 1); }
    catch (e) { toast(e.message || tx("The snapshot was not deleted."), { tone: "error", key: "snapshot" }); }
  }
  async function compare(ref) {
    if (open === ref) { setOpen(null); return; }
    setOpen(ref); setDiff(null); setDiffErr(""); setBusy(true);
    try { setDiff(await api.estimateDiff(projectId, ref, "live")); } catch (e) { setDiffErr(e.message); } finally { setBusy(false); }
  }
  const rows = data?.versions || [];
  // bare (Proposal › Track): a titled block with no card and no explanatory paragraph
  return <section className={bare ? "ev-bare" : "ot-card"} aria-labelledby="ev-title" data-estimate-section="versions">
    {bare ? <div className="pp-block-head"><h3 id="ev-title" className="pp-block-h">{tx("Versions")}</h3><span className="pp-count">{rows.length}</span>
        <div className="pp-block-act"><button type="button" className="ot-btn ot-btn-sm" onClick={snapshot} disabled={snapping} title={tx("Name and freeze the estimate as it stands, to compare later changes against")}>{snapping ? tx("Saving…") : tx("Save snapshot")}</button>
        {onSaveVersion && <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" onClick={onSaveVersion} disabled={saving} title={tx("Export the estimate guide (HTML and PDF) as a numbered version")}>{saving ? tx("Saving…") : tx("Save version")}</button>}</div></div>
      : <div className="ot-card-head"><div style={{ flex: 1, minWidth: 0 }}><h2 id="ev-title">{tx("Versions")}{" "}<span className="ewg-muted">· {rows.length}</span></h2>
      <p>{tx("Every earlier state of this estimate. Compare any of them with the estimate now, line by line, in dollars.")}</p></div>
      <button type="button" className="ot-btn" onClick={snapshot} disabled={snapping}>{snapping ? tx("Saving…") : tx("Save snapshot")}</button>
      {onSaveVersion && <button type="button" className="ot-btn ot-btn-ghost" onClick={onSaveVersion} disabled={saving}>{saving ? tx("Saving…") : tx("Save version")}</button>}</div>}
    <div className={bare ? undefined : "ot-card-body"}>
      {err && <p role="alert" className="ewg-warn">{err} <button type="button" className="ot-btn ot-btn-sm" onClick={() => setReload((n) => n + 1)}>{tx("Retry")}</button></p>}
      {!data && !err && <p role="status" className="ewg-muted">{tx("Loading versions…")}</p>}
      {data && !bare && <p className="ot-help">{tx("Now:")}{" "}<strong>{money(data.current_total)}</strong></p>}
      {data && !rows.length && <p className="ewg-muted">{bare ? tx("None yet: sending the bid or Save version keeps one.") : tx("No earlier versions yet. Submitting the bid, saving a version or a risky change (rounding, rules) keeps one here.")}</p>}
      <ul className="ev-list">{rows.slice(0, limit).map((v) => {
        const delta = data.current_total != null && v.bid_total != null ? data.current_total - v.bid_total : null;
        return <li key={v.ref}>
          <span><strong>{label(v.label)}</strong>{v.note ? ` — ${label(v.note)}` : ""}<small>{kindLabel(v)} · {when(v.created_at)}{v.author && !/^(server|system|auto)$/i.test(v.author) ? ` · ${v.author}` : ""}</small></span>
          <span className="num">{money(v.bid_total, v.currency)}<small>{delta == null ? "" : Math.abs(delta) < 0.005 ? tx("same as now") : tx("{{v1}}{{money}} to now", { v1: delta > 0 ? "+" : "−", money: money(Math.abs(delta)) })}</small></span>
          <span>{v.kind === "named" && !v.auto && <button type="button" className="ot-btn ot-btn-sm ot-btn-ghost" aria-label={tx("Delete {{label}}", { label: v.label })} title={tx("Delete this snapshot")} onClick={() => removeSnapshot(v)}><Icon name="trash" size={13} /></button>}
            {v.kind === "saved" && <><a className="ot-btn ot-btn-sm ot-btn-ghost" href={`/api/projects/${projectId}/versions/${v.ref}/guide`} target="_blank" rel="noreferrer">{tx("Open")}<Icon name="external" size={13} /></a>
            {v.has_pdf && <a className="ot-btn ot-btn-sm ot-btn-ghost" href={`/api/projects/${projectId}/versions/${v.ref}/pdf`} target="_blank" rel="noreferrer">PDF</a>}</>}</span>
          <button type="button" className="ot-btn ot-btn-sm" aria-expanded={open === v.ref} onClick={() => compare(v.ref)}>{open === v.ref ? tx("Hide") : tx("Compare with now")}</button>
          {open === v.ref && <div style={{ gridColumn: "1 / -1" }}>
            {busy && <p role="status" className="ewg-muted">{tx("Comparing…")}</p>}
            {diffErr && <p role="alert" className="ewg-warn">{diffErr}</p>}
            {diff && <DiffTable diff={diff} money={money} />}
          </div>}
        </li>;
      })}</ul>
      <ListMore shown={Math.min(limit, rows.length)} total={rows.length} page={10} onLimit={setLimit} noun="versions" />
    </div>
  </section>;
}

function DiffTable({ diff, money }) {
  const lines = [...(diff.lines || [])].sort((a, b) => Math.abs(b.cost_delta || 0) - Math.abs(a.cost_delta || 0));
  const details = lineDetails(lines);   // namesakes (a material and a labor line) say which is which
  const sign = (n) => (n == null ? "—" : `${n > 0 ? "+" : n < 0 ? "−" : ""}${money(Math.abs(n))}`);
  return <>
    <p>{tx("Bid total")}{" "}{money(diff.bid_total_before)} → {money(diff.bid_total_after)} (<strong className={diff.bid_total_delta > 0 ? "ev-up" : diff.bid_total_delta < 0 ? "ev-down" : ""}>{sign(diff.bid_total_delta)}</strong>)
      {diff.measures?.length ? " " + tx("· {{plural}} changed", { plural: plural(diff.measures.length, "measured quantity", "measured quantities") }) : ""}</p>
    {!lines.length ? <p className="ewg-muted">{tx("No line changed; the difference is in markups, tax or rounding.")}</p> :
      <table className="ev-diff"><thead><tr><th>{tx("Line")}</th><th className="num">{tx("Quantity")}</th><th className="num">{tx("Unit cost")}</th><th className="num">{tx("Cost")}</th><th className="num">{tx("Change")}</th></tr></thead>
        <tbody>{lines.map((l, i) => <tr key={i}>
          <td>{l.item}{details[i] ? <small className="ewg-muted"> · {details[i]}</small> : null}{l.finish_tag ? <small className="ewg-muted"> · {l.finish_tag}</small> : null}{l.new_item ? <small className="ewg-warn">{" "}{tx("· new")}</small> : l.after_qty == null && l.before_qty != null ? <small className="ewg-warn">{" "}{tx("· removed")}</small> : null}</td>
          <td className="num">{l.before_qty ?? "—"} → {l.after_qty ?? "—"} {l.unit}</td>
          <td className="num">{l.frozen_unit_price == null ? "—" : money(l.frozen_unit_price)} → {l.after_unit_price == null ? "—" : money(l.after_unit_price)}</td>
          <td className="num">{money(l.before_cost)} → {money(l.after_cost)}</td>
          <td className={`num ${l.cost_delta > 0 ? "ev-up" : l.cost_delta < 0 ? "ev-down" : ""}`}>{sign(l.cost_delta)}</td>
        </tr>)}</tbody></table>}
  </>;
}
