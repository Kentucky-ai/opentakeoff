import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { api } from '../api.js';
import { Icon } from '../brand/icons.jsx';
import { plainError } from '../lib/assistantRun.js';
import './floorModelPanel.css';
import PaidFeatureLocked, { AddFeatureAction, paidFeatureOf } from './PaidFeatureLocked.jsx';
import { tx } from "../i18n/index.js";

// AI rooms: process one sheet with the hosted floor model, then take off its rooms. Two ways to show it:
//   inline  inside the AI takeoff launcher (AiTakeoffLauncher.jsx) for a floors run on this sheet — the launcher's
//           own "Take off rooms" runs the floors takeoff with no chat message (audit #19, #22)
//   button  a toolbar button with a card portalled to <body> (the canvas toolbar scrolls sideways and clips anything
//           that drops out of it), for a page that wants it on its own
// While a sheet is processing the status refreshes on its own and the time shown runs; there is no fixed estimate
// (audit #21: "usually under a minute" stayed on screen for minutes). Done offers the takeoff; failed offers Retry.
const ACTIVE = new Set(['submitting', 'queued', 'running']);
const POLL_MS = 5000;
const LABEL = {
  disabled: tx("Not set up on this workspace"),
  not_started: tx("Not processed yet"),
  submitting: tx("Sending the sheet…"),
  queued: tx("Waiting for a model slot…"),
  running: tx("Finding rooms…"),
  submission_unknown: tx("Needs a check by support"),
  done: tx("Rooms ready to take off"),
  failed: tx("Processing failed"),
};
const clock = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;

export function useFloorModel(projectId, sheet, { enabled = true } = {}) {
  const [status, setStatus] = useState(null);
  const [error, setError] = useState('');
  // 402 paid_feature_locked: the floor model runs on Kentucky AI's hosted models (a paid feature)
  const [locked, setLocked] = useState(null);
  const [busy, setBusy] = useState(false);
  const [tick, setTick] = useState(0);              // seconds since the last status, so the clock runs between polls
  const generation = useRef(0);

  useEffect(() => { generation.current++; setStatus(null); setError(''); setLocked(null); setBusy(false); setTick(0); }, [projectId, sheet]);

  const run = useCallback(async (submit = false) => {
    const current = generation.current;
    setBusy(true); setError('');
    try {
      const result = await (submit ? api.processFloorSheet(projectId, sheet) : api.floorModelStatus(projectId, sheet));
      if (current === generation.current) { setStatus(result); setLocked(null); setTick(0); }
    } catch (e) {
      if (current !== generation.current) return;
      if (paidFeatureOf(e)) setLocked(paidFeatureOf(e));
      else setError(plainError(e, tx("Could not reach the floor model")));
    }
    finally { if (current === generation.current) setBusy(false); }
  }, [projectId, sheet]);

  const state = status?.state;
  const active = ACTIVE.has(state);
  useEffect(() => { if (enabled && sheet && !status && !error && !locked) run(); }, [enabled, sheet, status, error, locked, run]);
  useEffect(() => {
    if (!active) return undefined;
    const poll = setInterval(() => run(), POLL_MS);
    const sec = setInterval(() => setTick((t) => t + 1), 1000);
    return () => { clearInterval(poll); clearInterval(sec); };
  }, [active, run]);
  const elapsed = status?.elapsed_seconds != null ? status.elapsed_seconds + tick : null;
  return { status, error, locked, busy, run, state, active, elapsed, done: state === 'done',
           bad: state === 'failed' || state === 'submission_unknown' || !!error };
}

export function FloorModelBody({ fm, onTakeOff, takeOffBusy = false, compact = false }) {
  const { status, error, busy, run, state, active, elapsed, done, bad } = fm;
  if (fm.locked) return <PaidFeatureLocked feature="hosted_models" detail={fm.locked} compact />;
  return (
    <>
      {status || error ? (
        <div className={`fm-status${bad ? ' is-bad' : done ? ' is-done' : ''}`} role="status" aria-live="polite">
          <div className="fm-line">
            <span className="fm-state">{error ? tx("Could not check the sheet") : (LABEL[state] || state)}</span>
            {elapsed != null && <span className="fm-time">{clock(elapsed)}</span>}
            {done && status.room_count != null && <span className="fm-time">{status.room_count}{" "}{tx("rooms")}</span>}
          </div>
          {(active || done) && (
            <div className={`fm-bar${active ? ' is-running' : ''}`} role="progressbar" aria-label={tx("Room processing")}
              aria-valuemin={0} aria-valuemax={100} aria-valuenow={done ? 100 : undefined}
              aria-valuetext={done ? tx("Done") : elapsed != null ? tx("{{clock}} so far", { clock: clock(elapsed) }) : tx("Processing")}>
              <span style={done ? { width: '100%' } : undefined} />
            </div>
          )}
          {active && <p className="fm-note">{status?.queue_position ? tx("{{queue_position}} ahead in the queue.", { queue_position: status.queue_position }) + " " : ''}{tx("This updates by itself, and you can keep working.")}</p>}
          {(error || (status?.message && !active)) && <p className="fm-note">{error || status.message}</p>}
        </div>
      ) : (
        <div className="fm-status" role="status"><span className="fm-state">{tx("Checking this sheet…")}</span></div>
      )}
      <div className="fm-actions">
        {state === 'not_started' && (
          <button type="button" className="ot-btn ot-btn-primary ot-btn-sm" disabled={busy} onClick={() => run(true)}>
            {busy ? tx("Starting…") : tx("Find the rooms")}
          </button>
        )}
        {done && onTakeOff && (
          <button type="button" className="ot-btn ot-btn-primary ot-btn-sm" disabled={takeOffBusy} onClick={onTakeOff}>
            {takeOffBusy ? tx("Starting…") : tx("Take off rooms")}
          </button>
        )}
        {bad && state !== 'submission_unknown' && (
          <button type="button" className="ot-btn ot-btn-sm" disabled={busy} onClick={() => run(state === 'failed')}>
            {busy ? tx("Trying…") : tx("Retry")}
          </button>
        )}
        {/* the floor model is not on this company's account: its Marketplace item (or the sign-in), never a dead end */}
        {state === 'disabled' && <AddFeatureAction feature="hosted_models" className="ot-btn ot-btn-sm" />}
        {state !== 'disabled' && !bad && !compact && (
          <button type="button" className="ot-btn ot-btn-sm" disabled={busy} onClick={() => run()}>{busy ? tx("Checking…") : tx("Refresh")}</button>
        )}
      </div>
      {state === 'not_started' && <p className="fm-fine">{tx("Runs on Kentucky AI's hosted floor model for this sheet.")}</p>}
    </>
  );
}

export default function FloorModelPanel({ projectId, sheet, onTakeOff = null }) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState(null);
  const btnRef = useRef(null);
  const cardRef = useRef(null);
  const fm = useFloorModel(projectId, sheet, { enabled: open });
  const { status, state, active, elapsed, done } = fm;

  // Place the card under the button, inside the viewport; follow scrolls and resizes.
  const place = useCallback(() => {
    const r = btnRef.current?.getBoundingClientRect();
    if (!r) return;
    const w = Math.min(360, window.innerWidth - 24);
    const left = Math.max(12, Math.min(r.right - w, window.innerWidth - w - 12));
    setPos({ top: r.bottom + 8, left, width: w });
  }, []);
  useLayoutEffect(() => {
    if (!open) return undefined;
    place();
    window.addEventListener('resize', place);
    window.addEventListener('scroll', place, true);
    return () => { window.removeEventListener('resize', place); window.removeEventListener('scroll', place, true); };
  }, [open, place]);

  // Close on Escape or a click outside the card and the button.
  useEffect(() => {
    if (!open) return undefined;
    const key = (e) => { if (e.key === 'Escape') { setOpen(false); btnRef.current?.focus(); } };
    const down = (e) => { if (!cardRef.current?.contains(e.target) && !btnRef.current?.contains(e.target)) setOpen(false); };
    document.addEventListener('keydown', key);
    document.addEventListener('mousedown', down);
    return () => { document.removeEventListener('keydown', key); document.removeEventListener('mousedown', down); };
  }, [open]);

  const card = open && pos && createPortal(
    <section ref={cardRef} className="fm-card" role="dialog" aria-label={tx("AI rooms")} style={{ top: pos.top, left: pos.left, width: pos.width }}>
      <header className="fm-head">
        <strong>{tx("AI rooms")}</strong>
        <button type="button" className="fm-x" aria-label={tx("Close")} onClick={() => setOpen(false)}><Icon name="close" size={14} /></button>
      </header>
      <p className="fm-lede">{tx("Finds every floor room on this sheet. When it's done, take off the rooms, then review each boundary before you keep it.")}</p>
      <FloorModelBody fm={fm} onTakeOff={onTakeOff ? () => { setOpen(false); onTakeOff(); } : null} />
    </section>,
    document.body,
  );

  return (
    <>
      <button ref={btnRef} type="button" className={`fm-trigger${active ? ' is-running' : ''}${done ? ' is-done' : ''}`}
        onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-haspopup="dialog"
        title={active ? tx("AI rooms: {{v1}}", { v1: LABEL[state] }) : tx("AI rooms: find the rooms on this sheet with the floor model")}>
        {active && <span className="fm-dot" aria-hidden="true" />}
        <span>{tx("AI rooms")}</span>
        {active && elapsed != null && <span className="fm-trigger-time">{clock(elapsed)}</span>}
        {done && status.room_count != null && <span className="fm-trigger-time">{status.room_count}</span>}
      </button>
      {card}
    </>
  );
}
