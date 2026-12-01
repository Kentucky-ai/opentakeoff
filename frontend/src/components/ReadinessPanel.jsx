// The in-app readiness panel (UI rewrite 2026-10-30, audit #38, #6, #75; fix round F1 2026-10-31). Every client-facing
// output — proposal, bid sheet, estimate spreadsheet, bid summary, accounting files — and the Send step answer to ONE
// readiness model: the workspace's checklist (lib/projectWorkspace.js readinessChecks, built over the server's gate,
// backend/bid_gate.py). The title block's count, the drawer, Overview, the Estimate's "Before you bid" block,
// Proposal › Send and this pre-download dialog all list the same open items (scripts/test_readiness_agreement.mjs).
// Before F1 the dialog read the server gate on its own and said "1 thing" while the drawer said 2, and a client copy
// downloaded with warnings nobody had acknowledged. Now a download is the watermarked Internal draft until nothing
// blocks AND every warning is acknowledged — the acknowledgements are the same ones the Send step records.
//
//   <ReadinessDialog request={{ document: "proposal", run: async ({ internal, open }) => … }} checks={…} acked={…} … />
//   <ReadinessChecks checks={…} acked={…} onAck={…} onCheck={…} />          (Send, the Estimate's block)
//   const { gate, loading, error, refresh } = useClientReadiness(projectId)
import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { toast } from "../lib/toast.js";
import {
  CLIENT_DOCUMENTS, canFillFromPlans, decide, downloadedMessage, fixHref, fixStaysOnPage, headerGapRows,
} from "../lib/clientReadiness.js";
import { ackKey, checksDoneText, openForDraft, readinessSummary, readinessVerdict } from "../lib/projectWorkspace.js";
import { plural } from "../lib/vocabulary.js";
import { StatusMark } from "./set/index.js";
import Notice from "./Notice.jsx";
import "../styles/outputs.css";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

/** The gate for one project, fetched on mount and on refresh(); a stale answer is never shown over a newer one. */
export function useClientReadiness(projectId, { enabled = true } = {}) {
  const [gate, setGate] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const seq = useRef(0);
  const refresh = useCallback(async () => {
    if (!projectId) return null;
    const mine = ++seq.current;
    setLoading(true); setError("");
    try {
      const g = await api.clientReadiness(projectId);
      if (mine === seq.current) setGate(g);
      return g;
    } catch (e) {
      if (mine === seq.current) setError(e.message || tx("The readiness check did not load."));
      return null;
    } finally {
      if (mine === seq.current) setLoading(false);
    }
  }, [projectId]);
  useEffect(() => { if (enabled) refresh(); }, [enabled, refresh]);
  return { gate, loading, error, refresh };
}

/**
 * The open checks of the one readiness list: what blocks a client copy (each with the action that fixes it), then what
 * to check and acknowledge (a tick per item — never one click for all). `ack` false lists the warnings without ticks
 * (the Estimate's block: acknowledging happens where the bid goes out).
 */
export function ReadinessChecks({ checks = [], acked = new Set(), onAck, onCheck, ack = true, label = "proposal", projectId = "" }) {
  const v = readinessVerdict(checks, { acked, label });
  if (!v.blocking.length && !v.warnings.length) return <p className="rc-ready"><StatusMark status="done" decorative />{tx("Every check passes.")}</p>;
  const row = (c, blocking) => (
    <li key={c.id} className="rc-item" data-blocking={blocking ? "" : undefined}>
      {blocking || !ack || !onAck
        ? <span className="rc-text"><b>{c.label}{c.count && !c.detail ? <span className="rc-n">{c.count}</span> : null}</b>{c.detail && <small>{c.detail}</small>}</span>
        : <label className="rc-text rc-ack"><input type="checkbox" checked={acked.has(ackKey(c))} onChange={(e) => onAck(c, e.target.checked)} />
          <span><b>{c.label}{c.count && !c.detail ? <span className="rc-n">{c.count}</span> : null}</b>{c.detail && <small>{c.detail}</small>}</span></label>}
      {projectId && c.quick?.kind === "use_setup_labor_rate" && <SetupLaborRateButton projectId={projectId} offer={c.quick} />}
      {onCheck && <button type="button" className="ot-btn ot-btn-sm" onClick={() => onCheck(c)}>{c.action}</button>}
    </li>
  );
  return (
    <div className="rc">
      {v.blocking.length > 0 && <div className="rc-group">
        <p className="rc-h"><StatusMark status="needs" count={v.blocking.length} label={tx("Blocking")} />{tx("Fix before a client copy")}</p>
        <ul className="rc-list">{v.blocking.map((c) => row(c, true))}</ul>
      </div>}
      {v.warnings.length > 0 && <div className="rc-group">
        <p className="rc-h">{ack && onAck ? <><Tx k={"Check, then acknowledge <0><1/> · <2/> of <3/> open ticked</0>"} c={[<span className="rc-count" />, checksDoneText(readinessSummary(checks)), v.warnings.length - v.unacked.length, v.warnings.length]} /></> : tx("Check before it goes out")}</p>
        <ul className="rc-list">{v.warnings.map((c) => row(c, false))}</ul>
      </div>}
    </div>
  );
}

/** "Use your setup labor rate ($58.50/hr)": the one click readiness offers for labor lines with no cost (founder
 *  2026-11-30: offered, never applied by itself). Each offered line gets this project's labor rate, hours per unit x the
 *  setup rate, through the ordinary labor-rate edit; Undo clears exactly those rates again. */
export function SetupLaborRateButton({ projectId, offer }) {
  const [busy, setBusy] = useState(false);
  const edits = Array.isArray(offer?.edits) ? offer.edits : [];
  if (!edits.length) return null;
  const rateText = `$${Number(offer.rate).toFixed(2)}`;
  const changed = () => window.dispatchEvent(new CustomEvent("otp:assistant-wrote", { detail: { projectId, source: "readiness" } }));
  const write = async (rateOf) => {
    for (const e of edits) {
      await api.edit(projectId, "labor_override", { fields: { label: e.label, finish_tags: e.finish_tags || [], unit: e.unit || "", rate: rateOf(e) } });
    }
    changed();
  };
  const undo = () => write(() => "").catch((err) => toast.error(err.message));
  const apply = async () => {
    setBusy(true);
    try {
      await write((e) => e.rate);
      toast(tx("Labor priced on {{pl}} at your setup rate of {{rate}}/hr.", { pl: plural(edits.length, "line"), rate: rateText }),
        { tone: "success", key: "setup-labor-rate", action: { label: tx("Undo"), onClick: undo } });
    } catch (err) { toast.error(err.message); }
    setBusy(false);
  };
  return <button type="button" className="ot-btn ot-btn-sm ot-btn-primary" data-testid="use-setup-labor-rate" onClick={apply} disabled={busy}>
    {busy ? tx("Pricing…") : tx("Use your setup labor rate ({{rate}}/hr)", { rate: rateText })}</button>;
}

function FixLink({ item, projectId, onNavigate }) {
  const href = fixHref(item, projectId);
  const label = item.fix?.label || tx("Fix");
  const go = () => onNavigate?.(item);
  if (fixStaysOnPage(item)) return <Link className="ot-btn ot-btn-sm rd-fix" to={{ hash: href }} onClick={go}>{label}</Link>;
  return <Link className="ot-btn ot-btn-sm rd-fix" to={href} onClick={go}>{label}</Link>;
}

/** The server gate's items as-is (kept for pages outside the project workspace; the workspace uses ReadinessChecks). */
export function ReadinessList({ gate, projectId, onNavigate, compact = false }) {
  const blockers = gate?.blockers || [], warnings = gate?.warnings || [];
  const row = (item) => (
    <li key={item.key} className={`rd-item is-${item.severity}`}>
      <div className="rd-item-body">
        <span className="rd-tag">{item.severity === "block" ? tx("Blocks") : tx("Check")}</span>
        <b>{item.label}.</b> {item.detail}
      </div>
      <FixLink item={item} projectId={projectId} onNavigate={onNavigate} />
    </li>
  );
  return <>
    {blockers.length > 0 && <div className="rd-group">
      <h3 className="rd-group-title">{tx("Must be fixed before a client document")}</h3>
      <ul className="rd-list">{blockers.map(row)}</ul>
    </div>}
    {warnings.length > 0 && !compact && <div className="rd-group">
      <h3 className="rd-group-title">{tx("Check before it goes out")}</h3>
      <ul className="rd-list">{warnings.map(row)}</ul>
    </div>}
  </>;
}

/** Empty proposal header fields and what the plans state for each; filling them is an explicit click. */
export function HeaderGaps({ gate, onFillFromPlans, busy }) {
  const rows = headerGapRows(gate);
  if (!rows.length) return null;
  return (
    <div className="rd-group">
      <p className="rc-h">{tx("The proposal header")}</p>
      <table className="rd-gaps">
        <thead><tr><th scope="col">{tx("Field")}</th><th scope="col">{tx("On the proposal")}</th></tr></thead>
        <tbody>{rows.map((r) => <tr key={r.field}>
          <td>{r.label}</td>
          <td>{r.preview && r.printsFromPlans ? <>{r.preview.shown}<span className="rd-faint">{" "}{tx("· from the plans")}{r.preview.sheet ? `, ${r.preview.sheet.replace(/^.*#/, "p.")}` : ""}</span></>
            : r.preview ? <><Tx k={"Prints blank. The plans state <0/><1> · unlabeled read, type it to use it</1>"} c={[r.preview.shown, <span className="rd-faint" />]} /></>
            : <span className="rd-faint">{tx("Prints blank: not found on the plans. Type it in Proposal › Compose.")}</span>}</td>
        </tr>)}</tbody>
      </table>
      {onFillFromPlans && canFillFromPlans(gate) && <div className="rd-fill">
        <button type="button" className="ot-btn ot-btn-sm" disabled={busy} onClick={onFillFromPlans}>{busy ? tx("Filling…") : tx("Fill from plans")}</button>
        <span className="rd-note">{tx("Only empty fields; what you typed always wins.")}</span>
      </div>}
    </div>
  );
}

function StateLine({ verdict }) {
  const tone = verdict.state === "block" || verdict.state === "error" ? "block" : verdict.state === "warn" ? "warn" : verdict.state === "ready" ? "ready" : "";
  return <span className={`rd-state${tone ? ` is-${tone}` : ""}`} role="status">{verdict.headline}</span>;
}

/** Inline readiness from the server gate alone (a page outside the workspace). */
export function ReadinessSummary({ projectId, gate, loading, error, onRefresh, onFillFromPlans, fillBusy }) {
  const verdict = decide(gate, { document: "proposal", loading, error });
  return (
    <section className="ot-card" aria-labelledby="rd-summary-title">
      <div className="ot-card-head" style={{ alignItems: "center" }}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <h2 id="rd-summary-title">{tx("Before it goes to the GC")}</h2>
          <p>{tx("The same check runs on every client document and on Send.")}</p>
        </div>
        <button type="button" className="ot-btn ot-btn-sm" onClick={onRefresh} disabled={loading}>{loading ? tx("Checking…") : tx("Check again")}</button>
      </div>
      <div className="ot-card-body rd-summary">
        {loading && !gate ? <div className="rd-loading"><span className="rd-spinner" aria-hidden="true" />{tx("Checking the bid…")}</div>
          : <StateLine verdict={verdict} />}
        {error && <Notice tone="warn"><Tx k={"The readiness check did not load (<0/>). Downloads stay Internal drafts until it does."} c={[error]} /></Notice>}
        {gate && <ReadinessList gate={gate} projectId={projectId} />}
        {gate && <HeaderGaps gate={gate} onFillFromPlans={onFillFromPlans} busy={fillBusy} />}
      </div>
    </section>
  );
}

/**
 * The export gate, over the workspace's one checklist. `request`: { document, run({ internal, open }) → Promise<{ name,
 * document }>, htmlFallback?({ internal, open }) }. `checks` / `acked` / `onAck` are the workspace's (the same ticks as
 * Proposal › Send); `gate` / `loading` / `error` / `onRefresh` its server gate (re-checked when the dialog opens).
 * The Internal draft is the default until nothing blocks and every warning is acknowledged.
 */
export function ReadinessDialog({ request, checks = [], acked = new Set(), onAck, onCheck, gate, loading, error, onRefresh, onClose, onFillFromPlans, sent = false }) {
  const [busy, setBusy] = useState(false);
  const [fail, setFail] = useState(null);
  const [fillBusy, setFillBusy] = useState(false);
  const box = useRef(null), back = useRef(null);
  const [refreshed, setRefreshed] = useState(null);
  const autoStarted = useRef(false);
  const document_ = request?.document || "proposal";
  const label = CLIENT_DOCUMENTS[document_] || tx("Document");
  const verdict = readinessVerdict(checks, { acked, document: document_, label: label.toLowerCase() });
  const checking = !!loading || !refreshed || refreshed.request !== request;
  const clientAllowed = verdict.clientAllowed && !error && !checking && refreshed?.gate === gate && !!gate;
  useEffect(() => {
    if (!request) return undefined;
    back.current = window.document.activeElement;
    let live = true;
    setRefreshed(null); autoStarted.current = false;
    Promise.resolve(onRefresh?.()).then((value) => { if (live) setRefreshed({ request, gate: value }); }).catch(() => {});
    requestAnimationFrame(() => box.current?.querySelector("button.ot-btn-primary, button")?.focus());
    return () => { live = false; back.current?.focus?.(); };
  }, [request]); // eslint-disable-line react-hooks/exhaustive-deps
  // Wait for the fresh gate AND the render using it. Changed warnings have new ack keys,
  // so they return to the checklist; server export authorization remains the final guard.
  useEffect(() => {
    if (!request?.directWhenReady || !refreshed || refreshed.request !== request || refreshed.gate !== gate || loading || !clientAllowed || autoStarted.current) return;
    autoStarted.current = true;
    go(false);
  }, [request, refreshed, gate, loading, clientAllowed]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!request) return null;
  const open = openForDraft([...verdict.blocking, ...verdict.unacked]);
  const cancel = () => { if (!busy) { toast.info(tx("{{label}} not downloaded.", { label }), { key: "readiness" }); onClose(); } };
  async function go(internal) {
    autoStarted.current = true;
    setBusy(true); setFail(null);
    try {
      const out = await request.run({ internal, open: internal ? open : [] });
      const asInternal = internal || out?.document === "internal-draft";
      toast(downloadedMessage(document_, { internal: asInternal, name: out?.name }), { tone: asInternal ? "warn" : "positive", key: "readiness" });
      onClose();
    } catch (e) {
      // A 503 (no PDF renderer on this host) is an in-app message with a way forward, never a raw error page.
      setFail({ message: e.message || tx("The download failed."), renderer: e.status === 503, internal });
    } finally { setBusy(false); }
  }
  async function fallback() {
    setBusy(true);
    const internal = fail?.internal ?? !clientAllowed;
    try { const out = await request.htmlFallback({ internal, open: internal ? open : [] }); toast(downloadedMessage(document_, { internal: out?.document === "internal-draft", name: out?.name }), { tone: "info", key: "readiness" }); onClose(); }
    catch (e) { setFail({ message: e.message || tx("The download failed.") }); }
    finally { setBusy(false); }
  }
  async function fill() {
    setFillBusy(true);
    try { await onFillFromPlans?.(); await onRefresh?.(); } finally { setFillBusy(false); }
  }
  const onKey = (e) => {
    if (e.key === "Escape") { e.preventDefault(); cancel(); return; }
    if (e.key === "Tab") {
      const f = [...box.current.querySelectorAll("button, a[href], input, select, textarea")].filter((n) => !n.disabled);
      if (!f.length) return;
      const i = f.indexOf(window.document.activeElement);
      if (e.shiftKey && i <= 0) { e.preventDefault(); f[f.length - 1].focus(); }
      else if (!e.shiftKey && i === f.length - 1) { e.preventDefault(); f[0].focus(); }
    }
  };
  const tone = checking ? "" : verdict.state;
  // a sent bid: the copy is the bid as it went out (its estimate is locked as sent) — not "before it goes out" (e2e4 P1-2)
  const asSent = !!sent && clientAllowed;
  const headline = checking ? tx("Checking the bid…") : error ? tx("The readiness check did not load: you can download an Internal draft.")
    : asSent ? tx("The estimate is locked as sent: this copy carries the numbers that went out.") : verdict.headline;
  const anyOpen = verdict.blocking.length > 0 || verdict.warnings.length > 0;
  return (
    <div className="ot-dialog-scrim" onMouseDown={(e) => { if (e.target === e.currentTarget) cancel(); }}>
      <div ref={box} className="ot-dialog rd-dialog" role="dialog" aria-modal="true" aria-labelledby="rd-title" aria-busy={checking || busy} onKeyDown={onKey}>
        <div className="rd-head"><div className="rd-head-text">
          <h2 id="rd-title" className="ot-dialog-title">{sent ? tx("{{label}}: the bid as sent", { label }) : tx("{{label}}: before it goes out", { label })}</h2>
          <p className={`rd-state${tone ? ` is-${tone === "block" ? "block" : tone === "warn" ? "warn" : "ready"}` : ""}`} role="status">
            {checking && <span className="rd-spinner" aria-hidden="true" />}{headline}</p>
        </div></div>
        {error && <Notice tone="warn"><Tx k={"The server check did not load (<0/>). Client copies stay Internal drafts until it does."} c={[error]} /></Notice>}
        {/* the headline already says "Every check passes." when nothing is open: the list is not repeated under it */}
        {anyOpen && !asSent && <ReadinessChecks checks={checks} acked={acked} onAck={onAck} label={label.toLowerCase()}
          onCheck={onCheck ? (c) => { onClose(); onCheck(c); } : undefined} />}
        {gate && document_ === "proposal" && !sent && <HeaderGaps gate={gate} onFillFromPlans={onFillFromPlans ? fill : null} busy={fillBusy} />}
        {!clientAllowed && !checking && <p className="rd-note">
          {verdict.blocking.length ? tx("{{plural}} must be fixed first.", { plural: plural(verdict.blocking.length, "item") }) + " " : verdict.unacked.length ? tx("Acknowledge {{v1}} above to download the client copy.", { v1: verdict.unacked.length === 1 ? tx("the item") : tx("all {{length}} items", { length: verdict.unacked.length }) }) + " " : ""}
          {tx("An Internal draft carries a watermark, says INTERNAL DRAFT in its name and lists the open items. It is for your team, not the client.")}</p>}
        {fail && <Notice tone="danger">{fail.message}{fail.renderer && request.htmlFallback && <> <button type="button" className="ot-btn ot-btn-sm" onClick={fallback} disabled={busy}>{tx("Download printable HTML instead")}</button></>}</Notice>}
        <div className="rd-actions">
          <button type="button" className="ot-btn" onClick={cancel} disabled={busy}>{tx("Cancel")}</button>
          {clientAllowed
            ? <>
              <button type="button" className="ot-btn" disabled={busy} onClick={() => go(true)} title={tx("A watermarked copy for your team")}>{tx("Internal draft")}</button>
              <button type="button" className="ot-btn ot-btn-primary" disabled={busy} onClick={() => go(false)}>{busy ? tx("Building…") : verdict.primaryLabel}</button>
            </>
            : <button type="button" className="ot-btn ot-btn-primary" disabled={checking || busy} onClick={() => go(true)}>{busy ? tx("Building…") : tx("Download internal draft")}</button>}
        </div>
      </div>
    </div>
  );
}
