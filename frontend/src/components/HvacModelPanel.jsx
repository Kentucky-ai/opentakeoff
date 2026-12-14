import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { api } from '../api.js';
import { authedFetch } from '../authToken.js';
import { modelRuns } from '../lib/modelRunEvents.js';
import { Icon } from '../brand/icons.jsx';
import { plainError } from '../lib/assistantRun.js';
import { toast } from '../lib/toast.js';
import './floorModelPanel.css';
import PaidFeatureLocked, { AddFeatureAction, modelLockOf as paidFeatureOf } from './PaidFeatureLocked.jsx';
import { tx } from "../i18n/index.js";

// HVAC model (Beta), one click from Run models -> HVAC, no Assistant needed. Same shape as the Floors & Rooms panel
// (FloorModelPanel.jsx, its card styles): the sheet goes to the Kentucky AI HVAC model, progress shows live, and the
// finished sheet's ductwork by system, flex, piping, grilles / registers / diffusers and equipment land on the canvas as
// Suggested shapes under Mechanical conditions, ready to Keep or dismiss. Anything the model is unsure of is marked "check".
const ACTIVE = new Set(['submitting', 'queued', 'running']);
const POLL_MS = 2000;
const LABEL = {
  disabled: tx("Not set up on this workspace"),
  not_started: tx("Ready to find ductwork on this sheet"),
  submitting: tx("Sending the sheet…"),
  queued: tx("Waiting for a model slot…"),
  running: tx("Reading the mechanical plan…"),
  done: tx("Ductwork ready"),
  failed: tx("Processing failed"),
};
const clock = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
const feet = (n) => (Number.isFinite(Number(n)) ? Math.round(Number(n)).toLocaleString() : '0');

// A status answer as a run outcome (lib/modelRuns.js): done (with what it found), failed, or still going.
export function hvacOutcome(result) {
  if (result?.state === 'done') {
    return { state: 'done', items: (Number(result.grille_count) || 0) + (Number(result.equipment_count) || 0) + (Number(result.duct_count) || 0) };
  }
  if (result?.state === 'failed') return { state: 'failed', reason: 'model_failed' };
  if (result?.state === 'disabled') return { state: 'failed', reason: 'disabled' };
  if (result?.state === 'not_started') return { state: 'not_started' };
  return null;
}

/** "Set the sheet scale first" from the start route (422): the run waits for a scale, it did not fail. */
export const scaleRefusal = (e) => e?.status === 422 && /scale/i.test(String(e?.message || e?.detail || ''));

export function useHvacModel(projectId, sheet, { enabled = true } = {}) {
  const [status, setStatus] = useState(null);
  const [error, setError] = useState('');
  const [locked, setLocked] = useState(null);
  const [needsScale, setNeedsScale] = useState(false);
  const [busy, setBusy] = useState(false);
  const [tick, setTick] = useState(0);
  const generation = useRef(0);
  // analytics (lib/modelRuns.js): one run per project sheet; started when the sheet is really sent, ended by a status answer,
  // an error, the timeout or the app closing, and followed in the background if this panel goes away while it runs
  const runKey = `hvac:${projectId}:${sheet}`;

  useEffect(() => {
    generation.current++;
    setStatus(null); setError(''); setLocked(null); setNeedsScale(false); setBusy(false); setTick(0);
    return () => {
      if (modelRuns.isOpen('hvac', runKey)) modelRuns.follow('hvac', () => api.hvacStatus(projectId, sheet).then(hvacOutcome), runKey);
    };
  }, [projectId, sheet]); // eslint-disable-line react-hooks/exhaustive-deps

  const run = useCallback(async (submit = false) => {
    const current = generation.current;
    setBusy(true); setError('');
    try {
      if (submit) { setNeedsScale(false); modelRuns.start('hvac', { sheets: 1 }, runKey); }
      const result = await (submit ? api.hvacStart(projectId, sheet) : api.hvacStatus(projectId, sheet));
      if (current === generation.current) { setStatus(result); setLocked(null); setTick(0); }
      modelRuns.observe('hvac', hvacOutcome(result), runKey);   // ends a run this panel started (a cached answer read on open is not one)
      return result;
    } catch (e) {
      // a refused start ends the run; a status poll that failed once leaves it running (the next poll, the background follow
      // or the timeout ends it)
      if (submit || paidFeatureOf(e)) modelRuns.fail('hvac', e, runKey);
      if (current !== generation.current) return null;
      if (paidFeatureOf(e)) setLocked(paidFeatureOf(e));
      else if (scaleRefusal(e)) setNeedsScale(true);
      else setError(plainError(e, tx("Could not reach the HVAC model")));
      return null;
    } finally {
      if (current === generation.current) setBusy(false);
    }
  }, [projectId, sheet, runKey]);

  const state = status?.state;
  const active = ACTIVE.has(state);
  useEffect(() => { if (enabled && sheet && !status && !error && !locked) run(); }, [enabled, sheet, status, error, locked, run]);
  useEffect(() => {
    if (!active) return undefined;
    const poll = setInterval(() => run(false), POLL_MS);
    const sec = setInterval(() => setTick((t) => t + 1), 1000);
    return () => { clearInterval(poll); clearInterval(sec); };
  }, [active, run]);
  const elapsed = status?.elapsed_seconds != null ? status.elapsed_seconds + tick : null;
  return { status, error, locked, busy, run, state, active, elapsed, needsScale, done: state === 'done', bad: state === 'failed' || !!error };
}

/** Whether Run must wait for a scale: the canvas knows (hasScale, live), else the server's not_started answer, else a refused start.
 *  Not when the server offers a printed scale the run sets itself (status.scale_offer), unless a start was refused for it. */
export function scaleMissing({ hasScale, status, needsScale }) {
  if (hasScale === true) return false;
  if (status?.scale_offer === true && !needsScale) return false;
  if (hasScale === false) return true;
  return status?.scale_set === false || !!needsScale;
}

export function HvacModelBody({ hm, projectId = '', sheet = '', onAdd, onDownload = null, adding = false, downloading = '', hasScale, onSetScale = null }) {
  const { status, error, busy, run, state, active, elapsed, done, bad } = hm;
  // a paid or permission refusal is the paid-feature lock (Add the model / Add a card); once a card is saved the person is
  // offered the run again via a mount-safe event (never re-run on its own: it is charged, and never a stale unmounted hook closure)
  if (hm.locked) return <PaidFeatureLocked feature="hosted_models" detail={hm.locked} compact from="hvac_model"
    resume={{ label: tx("Run HVAC now"), event: "otp:open-hvac-model", detail: { projectId, sheetId: sheet, autoRun: true } }} />;
  const noScale = scaleMissing({ hasScale, status, needsScale: hm.needsScale }) && (state === 'not_started' || hm.needsScale);
  const pct = typeof status?.progress_pct === 'number' ? Math.max(0, Math.min(100, status.progress_pct)) : null;
  const liveLabel = active && status?.stage_label ? status.stage_label : (LABEL[state] || state);
  const review = Number(status?.review_count) || 0;
  const fittings = Number(status?.fitting_count) || 0;
  const accessories = Number(status?.accessory_count) || 0;
  return (
    <>
      {status || error ? (
        <div className={`fm-status${bad ? ' is-bad' : done ? ' is-done' : ''}`} role="status" aria-live="polite">
          <div className="fm-line">
            <span className="fm-state">{error ? tx("Could not check the sheet") : liveLabel}</span>
            {active && pct != null && <span className="fm-time">{pct}%</span>}
            {elapsed != null && active && <span className="fm-time">{clock(elapsed)}</span>}
          </div>
          {(active || done) && (
            <div className={`fm-bar${active && pct == null ? ' is-running' : ''}${pct != null ? ' is-det' : ''}`} role="progressbar"
              aria-label={tx("HVAC processing")} aria-valuemin={0} aria-valuemax={100} aria-valuenow={done ? 100 : (pct ?? undefined)}
              aria-valuetext={done ? tx("Done") : (pct != null ? `${liveLabel} (${pct}%)` : tx("Processing"))}>
              <span style={done ? { width: '100%' } : (pct != null ? { width: `${pct}%` } : undefined)} />
            </div>
          )}
          {done && (
            <p className="fm-note" data-testid="hvac-summary">
              {tx("{{lf}} ft of duct · {{grilles}} grilles, registers and diffusers · {{equipment}} pieces of equipment", {
                lf: feet(status.duct_lf), grilles: status.grille_count ?? 0, equipment: status.equipment_count ?? 0 })}
              {(fittings > 0 || accessories > 0) && (
                <><br />{tx("{{fittings}} fittings · {{accessories}} dampers, valves and risers", { fittings, accessories })}</>
              )}
              {review > 0 && <><br />{tx("{{n}} items are marked to check.", { n: review })}</>}
              {status.model_version && <><br /><span style={{ opacity: 0.7 }}>{status.model_version}</span></>}
            </p>
          )}
          {active && (
            <p className="fm-note">
              {status?.queue_position ? tx("{{queue_position}} ahead in the queue.", { queue_position: status.queue_position }) + " " : ''}
              {tx("Updates live — you can close this card and keep working.")}
            </p>
          )}
          {(error || (status?.message && !active)) && <p className="fm-note">{error || status.message}</p>}
        </div>
      ) : (
        <div className="fm-status" role="status"><span className="fm-state">{tx("Checking this sheet…")}</span></div>
      )}
      <div className="fm-actions">
        {(state === 'not_started' || hm.needsScale) && (
          <button type="button" className="ot-btn ot-btn-primary ot-btn-sm" disabled={busy || noScale} onClick={() => run(true)}
            aria-describedby={noScale ? 'hvac-needs-scale' : undefined} data-testid="hvac-run"
            title={noScale ? tx("Set this sheet's scale first") : undefined}>
            {busy ? tx("Starting…") : tx("Find ductwork (Beta)")}
          </button>
        )}
        {noScale && onSetScale && (
          <button type="button" className="ot-btn ot-btn-sm" onClick={onSetScale} data-testid="hvac-set-scale">{tx("Set scale")}</button>
        )}
        {done && onAdd && (
          <button type="button" className="ot-btn ot-btn-primary ot-btn-sm" disabled={adding} onClick={onAdd}>
            {adding ? tx("Adding to the sheet…") : tx("Add to sheet")}
          </button>
        )}
        {done && onDownload && (
          <>
            <button type="button" className="ot-btn ot-btn-sm" disabled={!!downloading} onClick={() => onDownload('pdf')}
              title={tx("Download the vector color-coded overlay PDF (overlay_by_size.pdf)")}>
              {downloading === 'pdf' ? tx("Downloading…") : tx("Overlay PDF")}
            </button>
            <button type="button" className="ot-btn ot-btn-sm" disabled={!!downloading} onClick={() => onDownload('csv')}
              title={tx("Download the HVAC bid sheet CSV (bidsheet.csv)")}>
              {downloading === 'csv' ? tx("Downloading…") : tx("Bid sheet CSV")}
            </button>
          </>
        )}
        {bad && (
          <button type="button" className="ot-btn ot-btn-sm" disabled={busy} onClick={() => run(true)}>
            {busy ? tx("Trying…") : tx("Retry")}
          </button>
        )}
        {state === 'disabled' && <AddFeatureAction feature="hosted_models" className="ot-btn ot-btn-sm" />}
        {state !== 'disabled' && !bad && !active && state !== 'not_started' && (
          <button type="button" className="ot-btn ot-btn-sm" disabled={busy} onClick={() => run(false)}>
            {busy ? tx("Checking…") : tx("Refresh")}
          </button>
        )}
      </div>
      {noScale && (
        <p className="fm-note" id="hvac-needs-scale" role="status" data-testid="hvac-needs-scale">
          {tx("Set this sheet's scale first: the HVAC model measures ductwork in feet.")}</p>
      )}
      {hm.needsScale && !noScale && (
        <p className="fm-note" role="status">{tx("The scale is still being saved. Try again in a moment.")}</p>
      )}
      {state === 'not_started' && (
        <p className="fm-fine">{tx("Runs the Kentucky AI HVAC model (Beta) directly on this sheet — no Assistant required.")}</p>
      )}
    </>
  );
}

export default function HvacModelPanel({ projectId, sheet, hasScale, onSetScale = null }) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState(null);
  const [adding, setAdding] = useState(false);
  const [downloading, setDownloading] = useState('');
  const [wantAutoRun, setWantAutoRun] = useState(false);
  const btnRef = useRef(null);
  const cardRef = useRef(null);
  const autoStartedRef = useRef('');
  const hm = useHvacModel(projectId, sheet, { enabled: open || wantAutoRun });
  const { status, state, active, elapsed, done, busy, run } = hm;

  useEffect(() => {
    autoStartedRef.current = '';
    setWantAutoRun(false);
  }, [projectId, sheet]);

  // Open when clicked from Run models -> HVAC (Beta), or resumed after adding a card (autoRun: true)
  useEffect(() => {
    const onOpen = (e) => {
      if (!e.detail || (e.detail.projectId && e.detail.projectId !== projectId)) return;
      if (e.detail.sheetId && e.detail.sheetId !== sheet) return;
      e.preventDefault();
      setOpen(true);
      if (e.detail.autoRun) {
        autoStartedRef.current = '';
        setWantAutoRun(true);
      }
    };
    window.addEventListener('otp:open-hvac-model', onOpen);
    return () => window.removeEventListener('otp:open-hvac-model', onOpen);
  }, [projectId, sheet]);

  // Auto-start only when explicitly asked (e.g. user clicked "Run HVAC now" after adding a card)
  useEffect(() => {
    if (!wantAutoRun || busy) return;
    if (scaleMissing({ hasScale, status, needsScale: hm.needsScale })) { setWantAutoRun(false); return; }
    if (!hm.locked && state !== 'not_started') {
      if (state) setWantAutoRun(false);
      return;
    }
    const key = `${projectId}|${sheet}`;
    if (autoStartedRef.current === key) return;
    autoStartedRef.current = key;
    setWantAutoRun(false);
    run(true);
  }, [wantAutoRun, busy, state, hasScale, status, hm.needsScale, hm.locked, projectId, sheet, run]);

  const place = useCallback(() => {
    const anchor = btnRef.current || document.querySelector('[data-testid="run-models"]');
    const r = anchor?.getBoundingClientRect();
    const w = Math.min(360, window.innerWidth - 24);
    if (!r) { setPos({ top: 56, left: Math.max(12, window.innerWidth - w - 16), width: w }); return; }
    setPos({ top: r.bottom + 8, left: Math.max(12, Math.min(r.right - w, window.innerWidth - w - 12)), width: w });
  }, []);

  useLayoutEffect(() => {
    if (!open) return undefined;
    place();
    window.addEventListener('resize', place);
    window.addEventListener('scroll', place, true);
    return () => { window.removeEventListener('resize', place); window.removeEventListener('scroll', place, true); };
  }, [open, place]);

  useEffect(() => {
    if (!open) return undefined;
    const key = (e) => { if (e.key === 'Escape') { setOpen(false); btnRef.current?.focus(); } };
    const down = (e) => { if (!cardRef.current?.contains(e.target) && !btnRef.current?.contains(e.target)) setOpen(false); };
    document.addEventListener('keydown', key);
    document.addEventListener('mousedown', down);
    return () => { document.removeEventListener('keydown', key); document.removeEventListener('mousedown', down); };
  }, [open]);

  const addToSheet = useCallback(async () => {
    setAdding(true);
    try {
      const res = await api.hvacPropose(projectId, sheet);
      window.dispatchEvent(new CustomEvent('otp:assistant-wrote', { detail: { projectId } }));
      if (res?.proposed_count > 0) {
        toast.success(res.review_count > 0
          ? tx("Added {{n}} suggested items to the sheet. {{check}} are marked to check — review and Keep them.", { n: res.proposed_count, check: res.review_count })
          : tx("Added {{n}} suggested items to the sheet — review and Keep them.", { n: res.proposed_count }));
        setOpen(false);
      } else {
        toast.info(tx("Nothing new to add: these are already on the sheet."));
      }
    } catch (e) {
      toast.error(plainError(e, tx("Could not add the HVAC results to the sheet")));
    } finally {
      setAdding(false);
    }
  }, [projectId, sheet]);

  const downloadOutput = useCallback(async (kind) => {
    setDownloading(kind);
    try {
      const r = await authedFetch(api.hvacArtifactUrl(projectId, sheet, kind));
      if (!r.ok) {
        const txt = await r.text().catch(() => '');
        throw new Error(txt || `HTTP ${r.status}`);
      }
      const blob = await r.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = kind === 'pdf' ? 'overlay_by_size.pdf' : 'bidsheet.csv';
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
    } catch (e) {
      toast.error(plainError(e, tx("That output is not available for this sheet yet")));
    } finally {
      setDownloading('');
    }
  }, [projectId, sheet]);

  const pct = typeof status?.progress_pct === 'number' ? status.progress_pct : null;
  const card = open && pos && createPortal(
    <section ref={cardRef} className="fm-card" role="dialog" aria-label={tx("HVAC (Beta)")} data-testid="hvac-model-card" style={{ top: pos.top, left: pos.left, width: pos.width }}>
      <header className="fm-head">
        <strong>{tx("HVAC")}<span className="fm-beta">{tx("Beta")}</span></strong>
        <button type="button" className="fm-x" aria-label={tx("Close")} onClick={() => setOpen(false)}><Icon name="close" size={14} /></button>
      </header>
      <p className="fm-lede">{tx("Finds ductwork by system and size (with unlabeled runs flagged as Needs size), plus fittings, dampers, grilles and equipment. Everything lands as Suggested until you Keep it.")}</p>
      <HvacModelBody hm={hm} projectId={projectId} sheet={sheet} onAdd={addToSheet} onDownload={downloadOutput} adding={adding} downloading={downloading}
        hasScale={hasScale} onSetScale={onSetScale ? () => { setOpen(false); onSetScale(); } : null} />
    </section>,
    document.body,
  );

  // Stay unobtrusive when idle & closed; show a live progress pill on the top bar while running or when open.
  if (!open && !active) return card || null;
  return (
    <>
      <button ref={btnRef} type="button" className={`fm-trigger${active ? ' is-running' : ''}${done ? ' is-done' : ''}`}
        onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-haspopup="dialog" data-testid="hvac-model-trigger"
        title={active ? `${status?.stage_label || LABEL[state]}${pct != null ? ` (${pct}%)` : ''}` : tx("HVAC (Beta)")}>
        {active && <span className="fm-dot" aria-hidden="true" />}
        <span>{tx("HVAC")}</span>
        {active && pct != null && <span className="fm-trigger-time">{pct}%</span>}
        {active && pct == null && elapsed != null && <span className="fm-trigger-time">{clock(elapsed)}</span>}
      </button>
      {card}
    </>
  );
}
