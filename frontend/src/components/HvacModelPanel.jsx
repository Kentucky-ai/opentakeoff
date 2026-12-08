import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { api } from '../api.js';
import { authedFetch } from '../authToken.js';
import { track } from '../lib/track.js';
import { Icon } from '../brand/icons.jsx';
import { plainError } from '../lib/assistantRun.js';
import { toast } from '../lib/toast.js';
import './floorModelPanel.css';
import PaidFeatureLocked, { AddFeatureAction, paidFeatureOf } from './PaidFeatureLocked.jsx';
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

export function useHvacModel(projectId, sheet, { enabled = true } = {}) {
  const [status, setStatus] = useState(null);
  const [error, setError] = useState('');
  const [locked, setLocked] = useState(null);
  const [busy, setBusy] = useState(false);
  const [tick, setTick] = useState(0);
  const generation = useRef(0);
  const started = useRef(0);   // when this panel started a run (analytics: one finished/failed per run)

  useEffect(() => {
    generation.current++;
    setStatus(null); setError(''); setLocked(null); setBusy(false); setTick(0);
  }, [projectId, sheet]);

  const run = useCallback(async (submit = false) => {
    const current = generation.current;
    setBusy(true); setError('');
    try {
      if (submit) { started.current = Date.now(); track("model_run_started", { model: "hvac", sheets: 1 }); }
      const result = await (submit ? api.hvacStart(projectId, sheet) : api.hvacStatus(projectId, sheet));
      if (current === generation.current) { setStatus(result); setLocked(null); setTick(0); }
      // analytics: report the end of a run this panel started (once), not a cached answer read on open
      if (started.current && result?.state === 'done') {
        track("model_run_finished", { model: "hvac", seconds: Math.round((Date.now() - started.current) / 1000),
          items_found: (Number(result.grille_count) || 0) + (Number(result.equipment_count) || 0) + (Number(result.duct_count) || 0) });
        started.current = 0;
      } else if (started.current && result?.state === 'failed') { track("model_run_failed", { model: "hvac", reason_code: "failed" }); started.current = 0; }
      return result;
    } catch (e) {
      if (current !== generation.current) return null;
      if (started.current) { track("model_run_failed", { model: "hvac", reason_code: paidFeatureOf(e) ? "paid_feature_locked" : e?.timeout ? "timeout" : `http_${e?.status || 0}` }); started.current = 0; }
      if (paidFeatureOf(e)) setLocked(paidFeatureOf(e));
      else setError(plainError(e, tx("Could not reach the HVAC model")));
      return null;
    } finally {
      if (current === generation.current) setBusy(false);
    }
  }, [projectId, sheet]);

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
  return { status, error, locked, busy, run, state, active, elapsed, done: state === 'done', bad: state === 'failed' || !!error };
}

export function HvacModelBody({ hm, onAdd, onDownload = null, adding = false, downloading = '' }) {
  const { status, error, busy, run, state, active, elapsed, done, bad } = hm;
  if (hm.locked) return <PaidFeatureLocked feature="hosted_models" detail={hm.locked} compact />;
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
        {state === 'not_started' && (
          <button type="button" className="ot-btn ot-btn-primary ot-btn-sm" disabled={busy} onClick={() => run(true)}>
            {busy ? tx("Starting…") : tx("Find ductwork (Beta)")}
          </button>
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
      {state === 'not_started' && (
        <p className="fm-fine">{tx("Runs the Kentucky AI HVAC model (Beta) directly on this sheet — no Assistant required.")}</p>
      )}
    </>
  );
}

export default function HvacModelPanel({ projectId, sheet }) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState(null);
  const [adding, setAdding] = useState(false);
  const [downloading, setDownloading] = useState('');
  const btnRef = useRef(null);
  const cardRef = useRef(null);
  const hm = useHvacModel(projectId, sheet, { enabled: open });
  const { status, state, active, elapsed, done } = hm;

  // Open when clicked from Run models -> HVAC (Beta)
  useEffect(() => {
    const onOpen = (e) => {
      if (!e.detail || (e.detail.projectId && e.detail.projectId !== projectId)) return;
      e.preventDefault();
      setOpen(true);
    };
    window.addEventListener('otp:open-hvac-model', onOpen);
    return () => window.removeEventListener('otp:open-hvac-model', onOpen);
  }, [projectId]);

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
      <HvacModelBody hm={hm} onAdd={addToSheet} onDownload={downloadOutput} adding={adding} downloading={downloading} />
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
