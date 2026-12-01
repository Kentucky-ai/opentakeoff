// AddendaPanel — revisions P0: addenda as records, page-level sheet lineage.
//
// Record an uploaded addendum / ASI / bulletin (number, dates, description, the files it delivered) — free: no
// account, no Plan Indexer. The estimator pairs each page with the earlier sheet it replaces (SheetLinkPicker, two
// columns with page thumbnails) or marks it a new sheet; a sheet no page replaces is unchanged. With the Plan Indexer,
// Auto-match sheets reads every page's sheet number and pre-fills the links (renamed files included): auto-links need
// corroboration and arrive UNCONFIRMED for the person to review. Without it that one button shows the locked card and
// nothing else changes. Recording banks a "Before <addendum>" snapshot in Revisions first.
//
// Shapes stay on their original page and keep counting until manually re-traced.
// Each record banks an estimate baseline for the priced delta and CO/reprice actions.
import React, { useEffect, useMemo, useState } from "react";
import { Icon } from "../brand/icons.jsx";
import { api } from "../api.js";
import { formatDay, formatMoney } from "../lib/displayFormat.js";
import ListMore from "./ListMore.jsx";
import { parseSheetKey } from "../lib/sheets.js";
import { DropZone } from "../pages/project/shared.jsx";
import SlipSheetDialog from "./SlipSheetDialog.jsx";
import SheetLinkPicker from "./SheetLinkPicker.jsx";
import PaidFeatureLocked, { paidFeatureOf } from "./PaidFeatureLocked.jsx";
import { AUTO_MATCH_NOTE } from "../lib/sheetLinkPicker.js";
import "../styles/project.css";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const KINDS = [["addendum", "Addendum"], ["asi", "ASI"], ["bulletin", "Bulletin"], ["sketch", "Sketch"], ["revision", "Revision"], ["other", "Other"]];
const KIND_LABEL = Object.fromEntries(KINDS);
// Bounded (owner, 2026-10-31: pages must not grow without end): the newest records first, five at a time; each record
// lists its first pages, the rest on request; the files to pick for a new record, ten at a time.
const RECORDS_PAGE = 5, PAGES_PAGE = 12, FILES_PAGE = 10;
const STATUS = {
  linked: { label: "linked", color: "var(--cobalt)" },
  suggested: { label: "suggested", color: "var(--c-warning)" },
  ambiguous: { label: "ambiguous", color: "var(--c-warning)" },
  new: { label: tx("new sheet"), color: "var(--c-positive)" },
  unread: { label: tx("not paired yet"), color: "var(--c-warning)" },
  unlinked: { label: tx("supersedes nothing"), color: "var(--ink-muted)" },
  document: { label: "document", color: "var(--ink-muted)" },
};

// "Regal-Providence-14-Div9-DIET.pdf#12" → "Regal-Provid…14-Div9-DIET p.12"
// (the full key rides the title attribute wherever this is shown)
export function pageLabel(sheetId) {
  const { file, page } = parseSheetKey(sheetId || "");
  let stem = file.replace(/\.pdf$/i, "");
  if (stem.length > 46) stem = `${stem.slice(0, 16)}…${stem.slice(-28)}`;
  return `${stem} p.${page || 1}`;
}

const cmpNo = (a, b) => String(a || "~").localeCompare(String(b || "~"), undefined, { numeric: true });

function AddendumChanges({ projectId, record }) {
  const [diff, setDiff] = useState(null);
  const [ledger, setLedger] = useState(null);
  const [frozen, setFrozen] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [receipt, setReceipt] = useState("");
  const [repricing, setRepricing] = useState(false);
  const [reason, setReason] = useState("");
  const money = (n) => formatMoney(n || 0, ledger?.currency || "USD");   // "−$41.50" for a credit, like everywhere
  if (!record.estimate_baseline?.id) return null;
  async function load() {
    setBusy(true); setErr("");
    try {
      const [change, orders, priced] = await Promise.all([api.estimateDiff(projectId, record.estimate_baseline.id), api.changeOrders(projectId), api.pricedEstimate(projectId)]);
      setDiff(change); setLedger(orders); setFrozen(priced.freeze);
    } catch (e) { setErr(e.message); }
    finally { setBusy(false); }
  }
  async function create() {
    setBusy(true); setErr("");
    try {
      const co = await api.createChangeOrder(projectId, { from_takeoff: true, from: record.estimate_baseline.id, title: tx("Change since") + " " + record.label });
      setReceipt(co.id + " created. Review quantities and enter new-item costs on the project Estimate tab.");
    } catch (e) { setErr(e.message); }
    finally { setBusy(false); }
  }
  async function reprice(e) {
    e.preventDefault(); setBusy(true); setErr("");
    try { const next = await api.repriceBid(projectId, reason); setReceipt("Bid #" + next.freeze.number + " saved · difference " + money(next.delta)); setRepricing(false); }
    catch (error) { setErr(error.message); }
    finally { setBusy(false); }
  }
  return <details style={{ margin: "12px 14px" }} onToggle={(e) => { if (e.currentTarget.open && !diff && !busy) load(); }}>
    <summary>{tx("Change since")}{" "}{record.label}</summary>
    {busy && <p className="ot-help">{tx("Calculating…")}</p>}
    {err && <p role="alert" style={{ color: "var(--c-danger)" }}>{err}</p>}
    {receipt && <p role="status">{receipt} <a href={"/projects/" + projectId}>{tx("Open project")}</a></p>}
    {diff && <>
      <p><Tx k={"Bid <0/> → <1/> · difference <2/> · <3/> measure changes"} c={[money(diff.bid_total_before), money(diff.bid_total_after), money(diff.bid_total_delta), diff.measures.length]} /></p>
      <div style={{ overflowX: "auto" }}><table style={{ width: "100%" }}><thead><tr>{["Item", "Qty before", "Qty now", "Qty change", "Cost change"].map((label) => <th key={label} style={{ textAlign: "left", padding: 6 }}>{label}</th>)}</tr></thead>
        <tbody>{diff.lines.slice(0, 50).map((line, i) => <tr key={i}>{[line.item, line.before_qty ?? "—", line.after_qty ?? "—", line.qty_delta ?? "Needs quantity", line.cost_delta == null ? "Unpriced" : money(line.cost_delta)].map((value, n) => <td key={n} style={{ padding: 6 }}>{value}</td>)}</tr>)}</tbody></table></div>
      <div style={{ display: "flex", gap: 8, marginTop: 12, flexWrap: "wrap" }}>
        <button className="ot-btn ot-btn-sm" disabled={busy} onClick={load}>{tx("Refresh changes")}</button>
        {ledger?.awarded ? <button className="ot-btn ot-btn-sm" disabled={busy || !diff.lines.length} onClick={create}>{tx("Create change order")}</button> : frozen && <button className="ot-btn ot-btn-sm" disabled={busy} onClick={() => setRepricing(!repricing)}>{tx("Reprice bid")}</button>}
      </div>
      {repricing && <form onSubmit={reprice} style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "end", marginTop: 12 }}>
        <label className="ot-label" style={{ flex: 1 }}>{tx("Reason for repricing")}<input className="ot-input" required maxLength={2000} value={reason} onChange={(e) => setReason(e.target.value)} /></label>
        <button className="ot-btn ot-btn-primary" disabled={busy || !reason.trim()}>{tx("Save repriced bid")}</button>
      </form>}
    </>}
  </details>;
}

export default function AddendaPanel({ projectId, onClose, onOpenSheets, onLineage, onUploaded, embedded = false, readOnly = false, filesVersion = "" }) {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState("");
  const [form, setForm] = useState({ kind: "addendum", number: "", label: "", date: "", received: "", description: "", files: [] });
  const [picks, setPicks] = useState({});           // sheet_id -> chosen link target
  const [hideDocs, setHideDocs] = useState(true);
  const [slip, setSlip] = useState(null);             // files of the record being slip-sheeted (revisions P1)
  const [confirmDel, setConfirmDel] = useState("");
  const [upMsg, setUpMsg] = useState("");
  const [recLimit, setRecLimit] = useState(RECORDS_PAGE);
  const [openRecs, setOpenRecs] = useState(() => new Set());
  const [fileLimit, setFileLimit] = useState(FILES_PAGE);
  const [autoLocked, setAutoLocked] = useState(null);   // {id, detail}: Auto-match sheets answered 402 (no Plan Indexer)
  const [undoMsg, setUndoMsg] = useState("");

  const adopt = (r) => { setData(r); onLineage?.(r.lineage || {}); };
  const refresh = () => api.listAddenda(projectId).then(adopt).catch((e) => setErr(String(e.message || e)));
  // again when the project's files change: a sheet uploaded from Documents (outside this panel) was missing from
  // "Files this addendum delivered" until a reload (doors trade check 2026-11-21); the form being filled is kept
  useEffect(() => { refresh(); }, [filesVersion]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (!confirmDel) return; const t = setTimeout(() => setConfirmDel(""), 4000); return () => clearTimeout(t); }, [confirmDel]);

  const run = async (what, fn) => {
    setBusy(what); setErr("");
    try { const r = await fn(); if (r) adopt(r); return r; }
    catch (e) { if (what.startsWith("rematch:") && paidFeatureOf(e)) setAutoLocked({ id: what.slice(8), detail: paidFeatureOf(e) }); else setErr(String(e.message || e)); }
    finally { setBusy(""); }
    return null;
  };

  const unclaimed = useMemo(() => (data?.files || []).filter((f) => !f.addendum_id), [data]);
  const record = async () => {
    const r = await run("record", () => api.recordAddendum(projectId, form));
    if (r) setForm({ kind: "addendum", number: "", label: "", date: "", received: "", description: "", files: [] });
  };
  // the addendum's files straight from here: upload, then tick the new ones for this record
  const upload = async (picked) => {
    const before = new Set((data?.files || []).map((f) => f.name));
    setBusy("upload"); setErr(""); setUpMsg("");
    try {
      const r = await api.uploadDocuments(projectId, picked, (p) => setUpMsg(
        tx("Uploading {{file}}{{v1}}{{v2}}", { file: p.file, v1: p.fileCount > 1 ? ` (${p.fileIndex + 1}/${p.fileCount})` : "", v2: p.pct >= 100 ? " " + tx("— sent, storing the sheets…") : ` — ${p.pct}%` })), "unknown");
      const next = await api.listAddenda(projectId);
      adopt(next);
      const fresh = (next.files || []).filter((f) => !f.addendum_id && !before.has(f.name)).map((f) => f.name);
      setForm((f) => ({ ...f, files: [...new Set([...f.files, ...fresh])] }));
      setUpMsg([fresh.length ? `Added ${fresh.join(", ")}.` : "Uploaded — no new plan PDF to record.",
        ...(r?.skipped || []).map((k) => tx("Not stored: {{name}} — {{reason}}.", { name: k.name, reason: k.reason }))].join(" "));
      onUploaded?.();
    } catch (e) { setErr(String(e.message || e)); setUpMsg(""); }
    finally { setBusy(""); }
  };
  const link = (body) => run(`link:${body.sheet_id}`, () => api.linkSheetRevision(projectId, body));
  const confirmAll = async (rec) => {
    const todo = (rec.pages || []).filter((p) => p.status === "linked" && !p.match?.confirmed);
    for (const p of todo) {
      const r = await run(`confirm-all:${rec.id}`, () => api.linkSheetRevision(projectId, { sheet_id: p.sheet_id, confirm: true }));
      if (!r) break;
    }
  };

  const th = { textAlign: "left", padding: "7px 8px", fontFamily: "var(--f-body)", fontSize: 12, fontWeight: 600, letterSpacing: ".04em", textTransform: "uppercase", color: "var(--ink-muted)", borderBottom: "1px solid var(--ink-faint)", whiteSpace: "nowrap" };
  const td = { textAlign: "left", padding: "7px 8px", borderBottom: "1px solid var(--ink-faint)", verticalAlign: "top", fontSize: 14 };
  const mono = { fontFamily: "var(--f-mono)" };
  const small = { fontSize: 13, color: "var(--ink-muted)" };
  const btn = {};
  const sel = { padding: "4px 6px", fontSize: 14, border: "1px solid var(--ink-faint)", background: "var(--paper-bright)", color: "var(--ink)", maxWidth: 260 };
  const inp = { padding: "5px 8px", fontSize: 14, border: "1px solid var(--ink-faint)", background: "var(--paper-bright)", color: "var(--ink)" };
  const chip = (st, extra = "") => (
    <span style={{ fontSize: 13, fontWeight: 600, color: STATUS[st]?.color || "var(--ink)" }}>
      {STATUS[st]?.label || st}{extra}
    </span>
  );
  const targetLabel = (t) => `${t.sheet_no || "—"} · ${pageLabel(t.sheet_id)}${t.title ? ` · ${t.title}` : ""}`;

  const recCard = (rec) => {
    const s = rec.summary || {};
    const targets = [...(rec.link_targets || [])].sort((a, b) => cmpNo(a.sheet_no, b.sheet_no) || a.sheet_id.localeCompare(b.sheet_id));
    const allRows = (rec.pages || []).filter((p) => !(hideDocs && p.status === "document"));
    const rows = openRecs.has(rec.id) ? allRows : allRows.slice(0, PAGES_PAGE);
    const unconfirmed = (rec.pages || []).filter((p) => p.status === "linked" && !p.match?.confirmed).length;
    return (
      <div key={rec.id} data-addendum={rec.id} style={{ maxWidth: 1400, margin: "0 auto 22px", background: "var(--paper-bright)", border: "1px solid var(--ink-faint)" }}>
        <div style={{ display: "flex", alignItems: "baseline", gap: 12, flexWrap: "wrap", padding: "12px 14px", borderBottom: "1px solid var(--ink-faint)" }}>
          <strong style={{ fontFamily: "var(--f-display)", fontSize: 15, color: "var(--ink)" }}>{rec.label}</strong>
          <span style={{ ...small }}>{KIND_LABEL[rec.kind] || rec.kind}{rec.date ? " " + tx("· issued {{v1}}", { v1: formatDay(rec.date) || rec.date }) : ""}{rec.received ? " " + tx("· received {{v1}}", { v1: formatDay(rec.received) || rec.received }) : ""}</span>
          <span style={small}>{(rec.files || []).join(" · ")}</span>
          <div style={{ flex: 1 }} />
          {unconfirmed > 0 && (
            <button className="ot-btn ot-btn-sm" style={btn} disabled={!!busy} onClick={() => confirmAll(rec)}
              title={tx("Confirm every auto-link in this record (each was matched by title-block sheet number with a same-size, same-title page)")}>
              <Tx k={"Confirm <0/> auto-link"} c={[unconfirmed]} />{unconfirmed === 1 ? "" : "s"}
            </button>
          )}
          {!readOnly && (rec.files || []).length > 0 && <button className="ot-btn ot-btn-sm" style={btn} disabled={!!busy} onClick={() => setSlip(rec.files)}
            title={tx("Carry the takeoffs from the sheets this addendum replaces onto its pages — shapes crossing changed linework wait for your review")}>{tx("Carry takeoffs forward")}</button>}
          <button className="ot-btn ot-btn-sm" style={btn} disabled={!!busy} onClick={() => { setAutoLocked(null); run(`rematch:${rec.id}`, () => api.rematchAddendum(projectId, rec.id)); }}
            title={tx("The Plan Indexer reads each page's sheet number and pre-fills the links you have not decided (your links, unlinks and confirmations are kept)")}>{tx("Auto-match sheets")}</button>
          <button className="ot-btn ot-btn-sm" style={{ ...btn, color: confirmDel === rec.id ? "var(--c-danger)" : undefined }} disabled={!!busy}
            onClick={() => (confirmDel === rec.id ? run(`del:${rec.id}`, () => api.deleteAddendum(projectId, rec.id)).then((r) => { setConfirmDel(""); const u = r?.undone; setUndoMsg(u ? tx("Removed {{label}}. Back where they were: {{moved_back}} {{v1}}, {{markups_moved_back}} {{v2}}; {{suggestions_removed}} review {{v3}} cleared{{v4}}.", { label: rec.label, moved_back: u.moved_back, v1: u.moved_back === 1 ? tx("takeoff") : tx("takeoffs"), markups_moved_back: u.markups_moved_back, v2: u.markups_moved_back === 1 ? tx("markup") : tx("markups"), suggestions_removed: u.suggestions_removed, v3: u.suggestions_removed === 1 ? tx("flag") : tx("flags"), v4: u.kept_suggestions_left ? tx("; {{kept_suggestions_left}} you kept stay on the new sheet", { kept_suggestions_left: u.kept_suggestions_left }) : "" }) : r ? tx("Removed {{label}}.", { label: rec.label }) : ""); }) : setConfirmDel(rec.id))}
            title={tx("Remove this record: the sheets stop being superseded and any takeoff it carried goes back where it was. The files stay uploaded and the baseline stays in Revisions")}>
            {confirmDel === rec.id ? tx("Really delete the record?") : tx("Delete record")}</button>
        </div>
        <div style={{ padding: "8px 14px", display: "flex", gap: 16, flexWrap: "wrap", alignItems: "baseline", borderBottom: "1px solid var(--ink-faint)" }}>
          <span data-summary style={{ fontSize: 14, color: "var(--ink)" }}>
            <strong>{s.pages}</strong> {" "}<Tx k={"pages · <0/> linked (<1/> confirmed)"} c={[<strong style={{ color: "var(--cobalt)" }}>{s.linked}</strong>, s.confirmed]} />
            {s.suggested ? <> · <strong style={{ color: "var(--c-warning)" }}>{s.suggested}</strong>{" "}{tx("suggested")}</> : null}
            {s.ambiguous ? <> · <strong style={{ color: "var(--c-warning)" }}>{s.ambiguous}</strong>{" "}{tx("ambiguous")}</> : null}
            {" "}· <strong style={{ color: "var(--c-positive)" }}>{s.new}</strong>{" "}{tx("new")}
            {s.unread ? <> · <strong style={{ color: "var(--c-warning)" }}>{s.unread}</strong>{" "}{tx("not paired yet")}</> : null}
            {s.unlinked ? <> · {s.unlinked}{" "}{tx("supersede nothing")}</> : null}
            {s.document ? <> · {s.document}{" "}{tx("document pages")}</> : null}
          </span>
          <span style={small}>
            {rec.baseline ? <><Tx k={"Canvas baseline: <0/> (Revisions)"} c={[<strong>{rec.baseline.name}</strong>]} /></> : tx("No canvas takeoff when recorded")}
            {rec.estimate_baseline && <>{" "}{tx("· Estimate baseline:")}{" "}<strong>{rec.estimate_baseline.name}</strong></>}
          </span>
          {rec.description && <span style={small}>{rec.description}</span>}
        </div>
        {autoLocked?.id === rec.id && <div style={{ padding: "8px 14px", borderBottom: "1px solid var(--ink-faint)" }} data-auto-match-locked>
          <p className="ot-help" style={{ margin: "0 0 6px" }}>{AUTO_MATCH_NOTE}</p>
          <PaidFeatureLocked feature="plan_indexer" detail={autoLocked.detail} compact onClose={() => setAutoLocked(null)} /></div>}
        <SheetLinkPicker projectId={projectId} rec={rec} labelOf={pageLabel} busy={busy} onLink={link} onOpenSheets={onOpenSheets} readOnly={readOnly} />
        <AddendumChanges projectId={projectId} record={rec} />
        <details data-addendum-details style={{ borderTop: "1px solid var(--ink-faint)" }}>
          <summary style={{ padding: "8px 14px", cursor: "pointer", fontSize: 13, color: "var(--ink-muted)" }}>{tx("Details — sheet numbers, titles, side by side, unlink")}</summary>
        <table style={{ width: "100%", borderCollapse: "collapse" }}>
          <thead><tr>
            <th style={th}>{tx("Addendum page")}</th><th style={th}>{tx("Sheet no.")}</th><th style={th}>{tx("Title")}</th><th style={th}>{tx("Match")}</th>
            <th style={th}>{tx("Supersedes")}</th><th style={th}>{tx("Decide")}</th>
          </tr></thead>
          <tbody>
            {rows.map((p) => {
              const cand = (p.candidates || []).find((c) => c.sheet_id === p.revises) || (p.revises ? targets.find((t) => t.sheet_id === p.revises) : null);
              const opts = p.candidates?.length ? [...p.candidates, ...targets.filter((t) => !p.candidates.some((c) => c.sheet_id === t.sheet_id))] : targets;
              const pick = picks[p.sheet_id] ?? (p.status === "linked" ? "" : (p.candidates?.[0]?.sheet_id || ""));
              const m = p.match || {};
              const rowBusy = busy === `link:${p.sheet_id}`;
              return (
                <tr key={p.sheet_id} data-page={p.sheet_id} data-status={p.status}>
                  <td style={{ ...td, ...mono, fontSize: 13, whiteSpace: "nowrap" }} title={p.sheet_id}>
                    <button className="ot-btn ot-btn-sm" style={{ ...btn, marginRight: 6 }} onClick={() => onOpenSheets?.([p.sheet_id], false)} title={tx("Open this addendum page")}>{tx("View")}</button>
                    {pageLabel(p.sheet_id)}
                  </td>
                  <td style={{ ...td, ...mono, fontWeight: 700 }}>{p.sheet_no || "—"}{p.read_by === "filename" && <span style={small}>{" "}{tx("(file name)")}</span>}</td>
                  <td style={{ ...td, maxWidth: 260 }}>{p.status === "document" ? <span style={small}>—</span> : (p.title || <span style={small}>—</span>)}
                    {p.rev_notes?.length > 0 && <div style={small} title={tx("Revision-table rows in the title block")}>{p.rev_notes.join(" · ")}</div>}</td>
                  <td style={{ ...td, whiteSpace: "nowrap" }}>
                    {chip(p.status, p.status === "linked" ? (m.confirmed ? " ✓" : " · unconfirmed") : "")}
                    <div style={small}>{p.status === "linked" ? (m.by === "sheet_no" ? tx("sheet number · {{v12}}%", { v12: Math.round((m.confidence || p.confidence || 0) * 100) }) : `${m.by} · ${m.actor || ""}`) : ""}</div>
                    {p.reason && p.status !== "linked" && <div style={{ ...small, whiteSpace: "normal", maxWidth: 220 }}>{p.reason}</div>}
                  </td>
                  <td style={{ ...td, minWidth: 230 }} title={p.revises || ""}>
                    {p.status === "linked" && cand ? (
                      <>
                        <div style={{ whiteSpace: "nowrap" }}><strong style={mono}>{cand.sheet_no || "—"}</strong> <span style={{ ...mono, fontSize: 13 }}>{pageLabel(p.revises)}</span></div>
                        {cand.title && <div style={small}>{cand.title}</div>}
                      </>
                    ) : <span style={small}>—</span>}
                  </td>
                  <td style={{ ...td, whiteSpace: "nowrap" }}>
                    {p.status === "linked" ? (
                      <>
                        {!m.confirmed && <button className="ot-btn ot-btn-sm" style={btn} disabled={!!busy} onClick={() => link({ sheet_id: p.sheet_id, confirm: true })}>{tx("Confirm")}</button>}{" "}
                        <button className="ot-btn ot-btn-sm" style={btn} disabled={!!busy} onClick={() => onOpenSheets?.([p.revises, p.sheet_id], true)}
                          title={tx("Open the superseded page and this addendum page side by side")}>{tx("Side by side")}</button>{" "}
                        <button className="ot-btn ot-btn-sm" style={btn} disabled={!!busy} onClick={() => link({ sheet_id: p.sheet_id, unlink: true })}
                          title={tx("This page supersedes nothing (kept on rematch)")}>{tx("Unlink")}</button>
                      </>
                    ) : p.status === "document" ? <span style={small}>{tx("nothing to supersede")}</span> : (
                      <>
                        <select value={pick} onChange={(e) => setPicks((m2) => ({ ...m2, [p.sheet_id]: e.target.value }))} style={sel} name={`link-${p.sheet_id}`} aria-label={tx("Supersedes for {{pageLabel}}", { pageLabel: pageLabel(p.sheet_id) })}>
                          <option value="">{tx("supersedes…")}</option>
                          {opts.map((t) => <option key={t.sheet_id} value={t.sheet_id}>{targetLabel(t)}</option>)}
                        </select>{" "}
                        <button className="ot-btn ot-btn-sm" style={btn} disabled={!pick || !!busy} onClick={() => link({ sheet_id: p.sheet_id, revises: pick })}>{rowBusy ? "…" : tx("Link")}</button>
                        {p.status !== "unlinked" && p.status !== "new" && <>{" "}<button className="ot-btn ot-btn-sm" style={btn} disabled={!!busy} onClick={() => link({ sheet_id: p.sheet_id, unlink: true })} title={tx("Mark that this page supersedes nothing")}>{tx("New sheet")}</button></>}
                      </>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {allRows.length > PAGES_PAGE && <div style={{ padding: "8px 14px" }}><button type="button" className="ot-btn ot-btn-sm" aria-expanded={openRecs.has(rec.id)}
          onClick={() => setOpenRecs((s0) => { const s1 = new Set(s0); if (s1.has(rec.id)) s1.delete(rec.id); else s1.add(rec.id); return s1; })}>
          {openRecs.has(rec.id) ? tx("Show the first {{PAGES_PAGE}} pages", { PAGES_PAGE }) : tx("Show all {{length}} pages", { length: allRows.length })}</button></div>}
        </details>
      </div>
    );
  };
  const records = [...(data?.addenda || [])].sort((a, b) => String(b.created_at || "").localeCompare(String(a.created_at || "")));

  return (
    // embedded: in the project's Documents stage, a block in the page (no overlay, no Close); on the canvas, the overlay
    <div className={embedded ? "addenda-embedded" : undefined} style={embedded ? { display: "flex", flexDirection: "column" } : { position: "absolute", inset: 0, zIndex: 55, display: "flex", flexDirection: "column", background: "var(--paper-cream)" }}>
      <div style={embedded ? { display: "flex", alignItems: "center", gap: 12, padding: "0 0 10px" } : { display: "flex", alignItems: "center", gap: 12, padding: "12px 18px", borderBottom: "1px solid var(--ink)", background: "var(--paper-bright)" }}>
        {!embedded && <><Icon name="revisions" size={18} />
        <strong style={{ fontFamily: "var(--f-display)", fontSize: 16, color: "var(--ink)" }}>{tx("Addenda")}</strong>
        <span style={{ fontSize: 13, color: "var(--ink-muted)" }}>{tx("pair each addendum page with the sheet it replaces — nothing moves quantities until you carry the takeoff")}</span></>}
        <div style={{ flex: 1 }} />
        <label style={{ fontSize: 13, color: "var(--ink-soft)", display: "inline-flex", gap: 6, alignItems: "center", cursor: "pointer" }}>
          <input type="checkbox" checked={hideDocs} onChange={(e) => setHideDocs(e.target.checked)} name="hide-docs" />{tx("hide document pages")}
        </label>
        {!embedded && <button onClick={onClose} title={tx("Back")}
          style={{ display: "inline-flex", alignItems: "center", gap: 6, padding: "6px 10px", border: "1px solid var(--ink-faint)", background: "transparent", color: "var(--ink)", cursor: "pointer", fontSize: 12.5 }}>
          {tx("✕ Close")}
        </button>}
      </div>
      <div style={{ flex: 1, overflow: "auto", padding: embedded ? 0 : "20px 24px" }}>
        {err && <p style={{ maxWidth: 1400, margin: "0 auto 12px", color: "var(--c-danger)", fontSize: 12.5 }}>{err}</p>}
        {undoMsg && <p role="status" data-undo-msg style={{ maxWidth: 1400, margin: "0 auto 12px", fontSize: 13, color: "var(--ink)" }}>{undoMsg}</p>}
        {data === null ? <div style={{ padding: 24, textAlign: "center", color: "var(--ink-muted)" }}>{tx("Loading addenda…")}</div> : (
          <>
            {records.slice(0, recLimit).map(recCard)}
            <div style={{ maxWidth: 1400, margin: "-10px auto 12px" }}><ListMore shown={Math.min(recLimit, records.length)} total={records.length} page={RECORDS_PAGE} onLimit={setRecLimit} noun={tx("records, newest first")} /></div>
            <div style={{ maxWidth: 1400, margin: "0 auto", padding: "14px", background: "var(--paper-bright)", border: "1px dashed var(--ink-faint)" }}>
              <h3 style={{ fontFamily: "var(--f-body)", fontSize: 15, fontWeight: 600, color: "var(--ink)", margin: "0 0 10px" }}>{tx("Record an addendum")}</h3>
              <div style={{ marginBottom: 10 }}>
                <DropZone onFiles={upload} accept="application/pdf,.pdf" disabled={!!busy} busy={busy === "upload"}
                  title={tx("Drop the addendum's files here, or click to choose")} hint={tx("PDFs — each one is added below, ticked for this addendum")} />
                {upMsg && <p role="status" style={{ ...small, margin: "6px 0 0" }}>{upMsg}</p>}
              </div>
              {unclaimed.length === 0 ? (
                <p style={{ ...small, margin: 0 }}>{tx("Every plan file is already part of a record. Add the addendum's files above, then record it here.")}</p>
              ) : (
                <>
                  <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center", marginBottom: 10 }}>
                    <select value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })} style={sel} name="addendum-kind">
                      {KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
                    </select>
                    <input value={form.number} onChange={(e) => setForm({ ...form, number: e.target.value })} placeholder={tx("No. (auto)")} style={{ ...inp, width: 80 }} name="addendum-number" />
                    <input value={form.label} onChange={(e) => setForm({ ...form, label: e.target.value })} placeholder={tx("Label (auto: Addendum N)")} style={{ ...inp, width: 220 }} name="addendum-label" />
                    <label style={small}>{tx("issued")}{" "}<input type="date" value={form.date} onChange={(e) => setForm({ ...form, date: e.target.value })} style={inp} name="addendum-date" /></label>
                    <label style={small}>{tx("received")}{" "}<input type="date" value={form.received} onChange={(e) => setForm({ ...form, received: e.target.value })} style={inp} name="addendum-received" /></label>
                  </div>
                  <textarea value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} placeholder={tx("What the addendum says it changes (optional)")}
                    rows={2} style={{ ...inp, width: "100%", boxSizing: "border-box", marginBottom: 10 }} name="addendum-description" />
                  <div style={{ ...small, marginBottom: 6 }}>{tx("Files this addendum delivered:")}</div>
                  <div style={{ display: "flex", flexDirection: "column", gap: 4, marginBottom: 12 }}>
                    {unclaimed.slice(0, fileLimit).map((f) => (
                      <label key={f.name} style={{ fontSize: 14, display: "inline-flex", gap: 8, alignItems: "center", cursor: "pointer" }}>
                        <input type="checkbox" checked={form.files.includes(f.name)} name={`file-${f.name}`}
                          onChange={(e) => setForm({ ...form, files: e.target.checked ? [...form.files, f.name] : form.files.filter((x) => x !== f.name) })} />
                        <span>{f.name}</span>{f.pages ? <span style={small}>{f.pages}{" "}{tx("p.")}</span> : null}
                      </label>
                    ))}
                    <ListMore shown={Math.min(fileLimit, unclaimed.length)} total={unclaimed.length} page={FILES_PAGE} onLimit={setFileLimit} noun="files" />
                  </div>
                  <button className="ot-btn ot-btn-sm" disabled={!form.files.length || !!busy} onClick={record}
                    title={tx("Bank a “Before …” snapshot of the takeoff, then pair the pages with the sheets they replace")}>
                    {busy === "record" ? tx("Recording…") : tx("Record addendum")}</button>
                  <span style={{ ...small, marginLeft: 10 }}><Tx k={"A “Before <0/>” snapshot of the takeoff is saved to Revisions first."} c={[form.label || tx("Addendum")]} /></span>
                </>
              )}
            </div>
          </>
        )}
      </div>
      {slip && <SlipSheetDialog projectId={projectId} files={slip} labelOf={pageLabel} onClose={() => setSlip(null)} onApplied={() => setSlip(null)} />}
    </div>
  );
}
