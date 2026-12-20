// The one plan-reading progress element (UX audit #47): plain stages, a stable overall bar, an ETA once the rate is
// known, a polite live region, and a toast + bell entry when the pass finishes (lib/planIndexNotify.js). The project
// page shows it at the top while the drawings are being read (or need attention); the canvas shows the compact line in
// its status bar.
import React, { useEffect, useState } from "react";
import { useParams } from "react-router";
import { api } from "../api.js";
import { elapsedText, etaText, progressWords, quietInBar } from "../lib/planIndexStatus.js";
import { usePlanIndexProgress } from "../lib/planIndexNotify.js";
import { useMarketplaceOpen } from "../lib/marketplace.js";
import { SAMPLE_PROJECT_ID } from "../lib/tourPref.js";
import PaidFeatureLocked, { AddFeatureAction } from "./PaidFeatureLocked.jsx";
import { AddCardButton } from "./AddCardCard.jsx";
import IndexCostOk from "./IndexCostOk.jsx";
import { openPriceDrop } from "../lib/priceDropOffer.js";
import "../styles/intake.css";
import { tx } from "../i18n/index.js";

// quietWhenReady: render nothing once the set is read and fine (the hook stays mounted, so the end is still announced).
// The sample project's one sample sheet is never announced: no toast, no bell entry (e2e round 2: opening the sample
// added a "drawings read · no schedules found" notification nobody asked for).
// hidden: render nothing but keep announcing (a page that shows its own progress, e.g. the Documents stage); quietToast:
// the end goes to the bell without a toast over what the person is already looking at.
// Stop indexing (the Plan Indexer is billed per page, so a wrong upload can be stopped) and Index again after a stop. The
// confirm is in the page, never a browser dialog. `onIndex` takes the summary the route answered, shown until the next poll.
export function IndexActions({ pid, status, onIndex, dark = false }) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  useEffect(() => { if (!status?.stoppable) setAsking(false); }, [status?.stoppable]);
  if (!pid || !status) return null;
  const btn = `ot-btn ot-btn-sm${dark ? " ot-btn-ghost" : ""}`;
  const run = async (call) => {
    setBusy(true); setMsg("");
    try { onIndex?.(await call()); setAsking(false); }
    catch (e) {
      if (e.status === 409) { setAsking(false); onIndex?.(null); }      // already finished: the result shows on the next poll
      else setMsg(e.detail?.message || e.message || tx("Could not stop indexing"));
    } finally { setBusy(false); }
  };
  if (status.stopped) return (
    <span className="ot-readprog-actions" data-index-action="again">
      <button type="button" className={btn} disabled={busy} onClick={() => run(() => api.planIndexRebuild(pid))}>{tx("Index again")}</button>
      {msg && <span role="alert" className="ot-help">{msg}</span>}
    </span>
  );
  if (!status.stoppable) return null;
  if (!asking) return (
    <span className="ot-readprog-actions" data-index-action="stop">
      <button type="button" className={btn} onClick={() => { setMsg(""); setAsking(true); }}>{tx("Stop indexing")}</button>
      {msg && <span role="alert" className="ot-help">{msg}</span>}
    </span>
  );
  return (
    <span className="ot-readprog-actions" role="group" aria-label={tx("Stop indexing?")} data-index-action="confirm">
      <span className="ot-help" style={{ margin: 0 }}>{tx("Stop reading this set? Pages not read yet are not charged.")}</span>
      <button type="button" className={`ot-btn ot-btn-sm ot-btn-danger`} disabled={busy} onClick={() => run(() => api.planIndexStop(pid))}>
        {busy ? tx("Stopping…") : tx("Stop indexing")}</button>
      <button type="button" className={btn} disabled={busy} onClick={() => setAsking(false)}>{tx("Keep reading")}</button>
      {msg && <span role="alert" className="ot-help">{msg}</span>}
    </span>
  );
}

// "Drop your price list while I read": the canvas passes `priceOffer` while the set is read (lib/priceDropOffer.js
// offersPriceDrop); it opens the Library's drop over the canvas (components/PriceDropDialog.jsx)
export function PriceDropOffer({ show, dark = false }) {
  if (!show) return null;
  return <button type="button" className={`ot-btn ot-btn-sm${dark ? " ot-btn-ghost" : ""}`} data-price-drop-offer="" onClick={openPriceDrop}
    title={tx("Bring your prices in while the plans are read. Nothing is saved until you accept.")}>{tx("Drop your price list while I read")}</button>;
}

export default function PlanIndexProgress({ index: given, priceOffer = false, compact = false, strip = false, onOpen, onReview, projectId = null, projectName = "", quietWhenReady = false, hidden = false, quietToast = false }) {
  const params = useParams();
  const pid = projectId || params.id || null;
  // what Stop indexing / Index again answered, until the parent's next poll brings a newer summary
  const [answered, setAnswered] = useState(null);
  useEffect(() => { setAnswered(null); }, [given]);
  const index = answered || given;
  const { status, eta, elapsed } = usePlanIndexProgress(pid, index, { projectName, onOpen, announce: pid !== SAMPLE_PROJECT_ID, quietToast });
  const market = useMarketplaceOpen();
  if (!status || hidden) return null;
  if (status.locked && !market) return null;   // the Indexer is hidden until the Marketplace opens
  // No Plan Indexer: nothing is being read, so no bar — the locked card (compact: one "Add Plan Indexer" action). On the canvas's
  // top strip it is one slim action too: the full card there ran across the canvas and covered Add condition and Download PDF
  // (TTV walk 2026-12-11); the free pages sit beside it (FreebiesChip) and the price is in its title and on the Sheets view.
  if (status.locked && strip) return (
    <div data-index-progress data-phase="locked" className="cv-strip-card" title={status.message}>
      {status.locked?.code === "cost_ok_required" ? <IndexCostOk detail={status.locked} strip onDone={(r) => setAnswered(r)} />
        : status.locked?.code === "card_required"
        ? <AddCardButton className="ot-btn ot-btn-sm" label={tx("Plan Indexer: add a card")} />
        : <AddFeatureAction feature="plan_indexer" className="ot-btn ot-btn-sm" label={tx("Add Plan Indexer")} />}
    </div>);
  if (status.locked) return compact
    ? <div data-index-progress data-phase="locked" className="ot-readprog is-compact" style={{ marginLeft: 12 }} title={status.message}>
        {status.locked?.code === "cost_ok_required" ? <IndexCostOk detail={status.locked} compact onDone={(r) => setAnswered(r)} />
          : status.locked?.code === "card_required"
          ? <AddCardButton className="ot-btn ot-btn-sm" label={tx("Plan Indexer: add a card")} />
          : <AddFeatureAction feature="plan_indexer" className="ot-btn ot-btn-sm" label={tx("Add Plan Indexer")} />}
      </div>
    : <PaidFeatureLocked feature="plan_indexer" detail={status.locked} compact />;
  if (quietWhenReady && quietInBar(status, index)) return null;
  const tone = status.warning ? "danger" : status.noSchedules || index.state === "unavailable" ? "warn" : status.ready ? "positive" : "info";
  // one honest line: the stage, what its count counts ("45 of 65 pages read"), and a time left only while one is known
  const words = progressWords(status);
  // the Plan Indexer's time left is not known: how long it has been reading instead ("Reading scales · 1:05")
  const left = !status.busy ? "" : status.indexer ? elapsedText(elapsed) : status.finishing ? "" : etaText(eta);
  const live = status.busy ? `${words}${left ? `, ${left}` : ""}` : status.title;

  if (strip) {
    // the canvas's top row (2026-12-10: "bigger and in a better place for them to see"): the stage, a wide bar and the percent
    const pct = status.overall == null ? null : Math.round(status.overall);
    const fill = status.warning ? "#FF9E8A" : tone === "warn" ? "#F5C542" : status.ready ? "#9AF0C0" : "#73AEFF";
    return (
      <div data-index-progress data-strip="" data-phase={index.progress?.stage || index.state} className="cv-strip-card">
        <button type="button" onClick={onOpen} disabled={!onOpen} title={`${status.title}. ${status.message}`} className="cv-strip-text">
          <b style={status.warning ? { color: "#F5C542" } : undefined}>{status.busy ? tx("Reading your plans") : status.title}</b>
          <span>{status.busy ? `${words}${left ? ` · ${left}` : ""}${status.price ? ` · ${status.price}` : ""}` : status.message}</span>
        </button>
        {status.busy && <>
          <span role="progressbar" aria-label={tx("Drawing reading progress")} aria-valuemin={0} aria-valuemax={100}
            aria-valuenow={status.overall ?? undefined} aria-valuetext={live} className="cv-strip-bar">
            <span className={pct == null ? "plan-index-pulse" : undefined} style={{ width: pct == null ? "35%" : `${pct}%`, background: fill }} />
          </span>
          {pct != null && <span className="cv-strip-pct">{pct}%</span>}
        </>}
        <PriceDropOffer show={priceOffer && status.busy} />
        <IndexActions pid={pid} status={status} onIndex={(r) => setAnswered(r)} />
      </div>
    );
  }
  if (compact) {
    // Compact sits in the dark canvas status bar.
    const color = status.warning ? "var(--status-danger, #FF9E8A)"
      : tone === "warn" ? "var(--status-warn, #F5C542)" : status.ready ? "#9AF0C0" : "var(--status-acc, #73AEFF)";
    return (
      <div data-index-progress data-phase={index.progress?.stage || index.state} className="ot-readprog is-compact" style={{ marginLeft: 12 }}>
        <button type="button" onClick={onOpen} disabled={!onOpen} title={`${status.title}. ${status.message}`}
          style={{ border: 0, padding: 0, background: "transparent", color, font: "inherit", cursor: onOpen ? "pointer" : "default", textAlign: "left", minWidth: 0 }}>
          <span style={{ display: "block", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", maxWidth: 420 }}>
            {status.busy ? `${words}${left ? ` · ${left}` : ""}${status.price ? ` · ${status.price}` : ""}` : status.title}
          </span>
        </button>
        <span role="progressbar" aria-label={tx("Drawing reading progress")} aria-valuemin={0} aria-valuemax={100}
          aria-valuenow={status.overall ?? undefined} aria-valuetext={live}
          style={{ width: 72, flexShrink: 0, height: 5, borderRadius: 3, background: "rgba(232,238,248,.22)", overflow: "hidden" }}>
          <span className={status.overall == null && status.busy ? "plan-index-pulse" : undefined}
            style={{ display: "block", height: "100%", width: status.overall == null ? "35%" : `${status.overall}%`, background: color, transition: "width 120ms linear" }} />
        </span>
        <PriceDropOffer show={priceOffer && status.busy} dark />
        <IndexActions pid={pid} status={status} onIndex={(r) => setAnswered(r)} dark />
      </div>
    );
  }

  return (
    <section className="ot-readprog" data-index-progress data-phase={index.progress?.stage || index.state} data-tone={tone} aria-label={tx("Plan reading")}>
      <div className="ot-readprog-head">
        <span className="ot-readprog-title">{status.title}</span>
        <span className="ot-readprog-meta">
          {status.busy ? [words, left, status.price].filter(Boolean).join(" · ") : status.message}
        </span>
        <span className="ot-readprog-actions">
          {status.warning && onReview && <button type="button" className="ot-btn ot-btn-sm" onClick={onReview}>{tx("See which pages")}</button>}
          {onOpen && <button type="button" className="ot-btn ot-btn-sm" onClick={onOpen}>{status.busy ? tx("Open the plans now") : tx("Open the plans")}</button>}
          <IndexActions pid={pid} status={status} onIndex={(r) => setAnswered(r)} />
        </span>
      </div>
      {status.busy && <p className="ot-help" style={{ margin: 0 }}>{tx("The Plan Indexer is reading sheet numbers, titles, scales, searchable text and schedules. Keep working; you'll get a notification when it's done.")}</p>}
      {(status.busy || status.overall === 100) && (
        <div className="ot-readprog-bar" role="progressbar" aria-label={tx("Drawing reading progress")} aria-valuemin={0} aria-valuemax={100}
          aria-valuenow={status.overall ?? undefined} aria-valuetext={live}>
          <span className={status.overall == null ? "plan-index-pulse" : undefined} style={{ width: status.overall == null ? "35%" : `${status.overall}%` }} />
        </div>
      )}
      {status.busy && (
        <ol className="ot-readprog-stages" aria-label={tx("Reading stages")}>
          {status.stages.map((s) => <li key={s.id} data-state={s.state} aria-current={s.state === "now" ? "step" : undefined}>{s.label}</li>)}
        </ol>
      )}
      {status.note && !status.busy && <p className="ot-help" style={{ margin: 0 }} data-plan-index-note>{status.note}</p>}
      <span className="ot-sr" aria-live="polite">{live}</span>
    </section>
  );
}
