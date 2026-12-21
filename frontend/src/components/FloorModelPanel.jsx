import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { api } from '../api.js';
import { Icon } from '../brand/icons.jsx';
import { plainError } from '../lib/assistantRun.js';
import { toast } from '../lib/toast.js';
import { modelRuns } from '../lib/modelRunEvents.js';
import './floorModelPanel.css';
import PaidFeatureLocked, { AddFeatureAction, modelLockOf as paidFeatureOf } from './PaidFeatureLocked.jsx';
import { tx } from "../i18n/index.js";
import { useAddedModels } from "../hooks/useKentuckyExtensions.js";
import { useBilling } from "../lib/billing.js";
import { freeModelSheets, modelRunWords } from "../lib/takeoffPrice.js";
import { checkFailed } from "../lib/modelCheck.js";
import { askBeforeAdd, defaultCopy, duplicateChoices, duplicatePlan, floorAddButton, floorCardState, floorElapsed, floorJobKey,
  checkedFloorPreview, floorCopyDifference, floorCopyPreview, floorOverlap, landedFor, overlapText, roomsAddedCount, roomsSummary, serverAdding, serverCopies, shouldAutoAdd, indexPending, leftOutText } from "../lib/floorResult.js";

// CV-only Floors & Rooms Model (Beta): one click from Run models -> Floors & Rooms (Beta), zero Assistant needed.
// Streams live stage_label + progress_pct (5% -> 100%) from Modal L40S, then proposes all CAD-snapped rooms onto
// the canvas as Suggested shapes ready to Keep or adjust.
const ACTIVE = new Set(['submitting', 'queued', 'running']);
const POLL_MS = 2000;
const LABEL = {
  disabled: tx("Not set up on this workspace"),
  not_started: tx("Ready to find rooms on this sheet"),
  submitting: tx("Sending the sheet…"),
  queued: tx("Waiting for a model slot…"),
  running: tx("Finding rooms…"),
  submission_unknown: tx("Needs a check by support"),
  done: tx("Rooms ready"),
  failed: tx("Processing failed"),
};
const clock = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;

// A status answer as a run outcome (lib/modelRuns.js): done (with the rooms found), failed, or still going.
export function floorOutcome(result) {
  if (result?.state === 'done') return { state: 'done', items: Number(checkedFloorPreview(result).room_count ?? result.rooms_found ?? result.object_count) || 0 };
  if (result?.state === 'failed') return { state: 'failed', reason: 'model_failed' };
  if (result?.state === 'submission_unknown') return { state: 'failed', reason: 'submission_unknown' };
  if (result?.state === 'disabled') return { state: 'failed', reason: 'disabled' };
  if (result?.state === 'not_started') return { state: 'not_started' };
  return null;
}

export function useFloorModel(projectId, sheet, { enabled = true } = {}) {
  const [status, setStatus] = useState(null);
  const [statusAt, setStatusAt] = useState(0);   // when the status was read: a look after this page's add says what is left
  const [error, setError] = useState('');
  const [locked, setLocked] = useState(null);
  const [busy, setBusy] = useState(false);
  const [tick, setTick] = useState(0);
  const generation = useRef(0);
  const lastState = useRef('');   // the last state shown: a poll of a running job that fails once is not "not run yet"
  // analytics (lib/modelRuns.js): one run per project sheet, started when sent, ended once (followed if the panel goes away)
  const runKey = `floors:${projectId}:${sheet}`;

  useEffect(() => {
    generation.current++;
    setStatus(null); setError(''); setLocked(null); setBusy(false); setTick(0);
    return () => {
      if (modelRuns.isOpen('floors', runKey)) modelRuns.follow('floors', () => api.floorCvStatus(projectId, sheet).then(floorOutcome), runKey);
    };
  }, [projectId, sheet]); // eslint-disable-line react-hooks/exhaustive-deps

  const run = useCallback(async (submit = false) => {
    const current = generation.current;
    setBusy(true); setError('');
    try {
      if (submit) modelRuns.start('floors', { sheets: 1 }, runKey);
      const result = checkedFloorPreview(await (submit ? api.floorCvStart(projectId, sheet) : api.floorCvStatus(projectId, sheet)));
      if (current === generation.current) { setStatus(result); setStatusAt(Date.now()); setLocked(null); setTick(0); lastState.current = result?.state || ''; }
      modelRuns.observe('floors', floorOutcome(result), runKey);
      return result;
    } catch (e) {
      if (submit || paidFeatureOf(e)) modelRuns.fail('floors', e, runKey);
      if (current !== generation.current) return null;
      if (paidFeatureOf(e)) setLocked(paidFeatureOf(e));
      // only looking (the panel opening, a refresh): the sheet has no run to show, so the panel opens ready to run with a
      // note, not a red "Could not check the sheet" (live test 2026-12-14); a run that fails is still said as a failure
      else if (!submit && !ACTIVE.has(lastState.current)) setStatus(checkFailed(e, tx("The Floors & Rooms model couldn't be reached to look up this sheet's last run.")));
      else setError(plainError(e, tx("Could not reach the floor model")));
      return null;
    } finally {
      if (current === generation.current) setBusy(false);
    }
  }, [projectId, sheet, runKey]);

  const state = status?.state;
  const active = ACTIVE.has(state);
  const adding = state === 'done' && status?.adding === true;   // the server's add of this job runs: look again until it lands
  const waitIndex = indexPending(status);                        // the set's index is still finishing: look again until ready
  useEffect(() => { if (enabled && sheet && !status && !error && !locked) run(); }, [enabled, sheet, status, error, locked, run]);
  useEffect(() => {
    if (!adding && !waitIndex) return undefined;
    const poll = setInterval(() => run(false), POLL_MS);
    return () => clearInterval(poll);
  }, [adding, waitIndex, run]);
  useEffect(() => {
    if (!active) return undefined;
    const poll = setInterval(() => run(false), POLL_MS);
    const sec = setInterval(() => setTick((t) => t + 1), 1000);
    return () => { clearInterval(poll); clearInterval(sec); };
  }, [active, run]);
  const elapsed = floorElapsed(status, tick, active);   // stopped at the finish: no ticks once the job is done
  return {
    status, statusAt, error, locked, busy, run, state, active, elapsed,
    done: state === 'done',
    bad: state === 'failed' || state === 'submission_unknown' || !!error,
  };
}

export function FloorModelBody({ fm, projectId = '', sheet = '', onTakeOff, takeOff = floorAddButton(), compact = false,
  duplicate = null, copy = 'both', onCopy = null, overlap = null, onSetScale = null }) {
  const { status, error, busy, run, state, active, elapsed, done } = fm;
  // the start route's 422 "Set the sheet scale first": a step to take, not a failure (new-user walk 2026-12-18: a red
  // "Could not check the sheet" was the first thing a new user saw on an unscaled sheet)
  const noScale = !!error && /scale first/i.test(error);
  const bad = fm.bad && !noScale;
  const added = useAddedModels();
  const billing = useBilling();
  const price = modelRunWords(added.prices?.floors, freeModelSheets(billing));   // the run's price before the click
  const [allRooms, setAllRooms] = useState(false);   // "N more" opens the whole room list (and only that)
  if (floorCardState(fm) === 'locked') return <PaidFeatureLocked feature="hosted_models" detail={fm.locked} compact from="floor_model" model="floors"
    resume={{ label: tx("Find rooms now"), event: "otp:open-floor-model", detail: { projectId, sheetId: sheet, autoRun: true } }} />;
  const pct = typeof status?.progress_pct === 'number' ? Math.max(0, Math.min(100, status.progress_pct)) : null;
  const liveLabel = active && status?.stage_label ? status.stage_label : (LABEL[state] || state);
  const choosing = done && onTakeOff && duplicate && takeOff.state === 'ready';
  const difference = choosing ? floorCopyDifference(status, duplicate) : "";
  const preview = choosing ? floorCopyPreview(status, duplicate, copy) : status;
  const found = done ? roomsSummary(preview, allRooms ? Infinity : 12) : null;
  return (
    <>
      {floorCardState(fm) === 'status' ? (
        <div className={`fm-status${bad ? ' is-bad' : done ? ' is-done' : ''}`} role="status" aria-live="polite">
          <div className="fm-line">
            <span className="fm-state">{noScale ? tx("Set this sheet's scale first") : error ? tx("Could not check the sheet") : liveLabel}</span>
            {active && pct != null && <span className="fm-time">{pct}%</span>}
            {elapsed != null && (active || (done && elapsed > 0)) && <span className="fm-time">{clock(elapsed)}</span>}
            {done && preview.room_count != null && <span className="fm-time">{preview.room_count}{" "}{tx("rooms")}{found.total ? ` ${found.total}` : ''}</span>}
          </div>
          {done && preview.rooms?.some(r => r.copy_split) && (
            <p className="fm-note">{tx("Two rooms were separated using the other plan copy. Check the dividing wall before keeping them.")}</p>
          )}
          {done && found.rows.length > 0 && (
            <div className="fm-note" role="list" aria-label={tx("Rooms found")} data-testid="floor-model-rooms">
              {found.rows.map((r, i) => (
                <div key={i} className="fm-line" role="listitem"><span className="fm-state">{r.name}</span><span className="fm-time">{r.sf}</span></div>
              ))}
              {(found.more > 0 || allRooms) && (
                // only toggles the list: its own button (never a submit), its click kept from the card around it
                <button type="button" className="fm-line fm-more" aria-expanded={allRooms} data-testid="floor-model-rooms-more"
                  onClick={(e) => { e.preventDefault(); e.stopPropagation(); setAllRooms((v) => !v); }}>
                  {allRooms ? tx("Show fewer") : tx("{{n}} more", { n: found.more })}
                </button>
              )}
            </div>
          )}
          {(active || done) && (
            <div
              className={`fm-bar${active && pct == null ? ' is-running' : ''}${pct != null ? ' is-det' : ''}`}
              role="progressbar" aria-label={tx("Room processing")}
              aria-valuemin={0} aria-valuemax={100} aria-valuenow={done ? 100 : (pct ?? undefined)}
              aria-valuetext={done ? tx("Done") : (pct != null ? `${liveLabel} (${pct}%)` : tx("Processing"))}
            >
              <span style={done ? { width: '100%' } : (pct != null ? { width: `${pct}%` } : undefined)} />
            </div>
          )}
          {active && (
            <p className="fm-note">
              {status?.queue_position ? tx("{{queue_position}} ahead in the queue.", { queue_position: status.queue_position }) + " " : ''}
              {tx("Updates live — you can close this card and keep working.")}
            </p>
          )}
          {noScale ? <p className="fm-note">{tx("The model measures in feet, so it needs the sheet's scale.")}{" "}
            {onSetScale && <button type="button" className="ot-btn ot-btn-sm" onClick={onSetScale} data-testid="floor-set-scale">{tx("Set scale")}</button>}</p>
            : (error || (status?.message && !active)) && <p className="fm-note">{error || status.message}</p>}
        </div>
      ) : (
        <div className="fm-status" role="status"><span className="fm-state">{tx("Checking this sheet…")}</span></div>
      )}
      {done && onTakeOff && takeOff.state === 'waiting' && (
        <p className="fm-note" role="status" data-testid="floor-model-index-pending">
          {tx("The drawing index is still finishing; this usually takes a minute or two. The rooms can be added when it is ready.")}
        </p>
      )}
      {choosing && (
        // a plan drawn twice on the sheet (QA 2026-12-15: both copies traced, about 2x the area): said before the add,
        // with the copy to add
        <div className="fm-note" role="radiogroup" aria-label={tx("Which copy to add")} data-testid="floor-model-duplicate">
          <p className="fm-note">{tx("This sheet may show the floor plan twice — check the area before adding")}</p>
          {difference && <p className="fm-note"><strong>{difference}</strong></p>}
          {duplicateChoices(duplicate).map((c) => (
            <label key={c.id} className="fm-line">
              <span className="fm-state">
                <input type="radio" name={`fm-copy-${sheet}`} value={c.id} checked={copy === c.id} onChange={() => onCopy?.(c.id)} />{" "}{c.label}{duplicate.copies[c.id]?.finish_plan ? tx(" · Finish plan") : ""}
              </span>
              <span className="fm-time">{c.detail}</span>
            </label>
          ))}
        </div>
      )}
      {done && onTakeOff && overlap && takeOff.state === 'ready' && (
        // a floor already taken off (this sheet's own floor areas, or the same floor on another sheet): said before the
        // add, which then waits for the person's press
        <p className="fm-note" role="status" data-testid="floor-model-overlap">{overlapText(overlap)}</p>
      )}
      <div className="fm-actions">
        {state === 'not_started' && (
          <button type="button" className="ot-btn ot-btn-primary ot-btn-sm" disabled={busy} onClick={() => run(true)}>
            {busy ? tx("Starting…") : tx("Find rooms (Beta)")}
          </button>
        )}
        {done && onTakeOff && (
          <button type="button" className="ot-btn ot-btn-primary ot-btn-sm" disabled={takeOff.disabled} onClick={() => onTakeOff()}
            data-testid="floor-model-add" aria-pressed={takeOff.state === 'added' ? true : undefined}>
            {overlap && takeOff.state === 'ready' ? tx("Add anyway") : takeOff.label}
          </button>
        )}
        {bad && state !== 'submission_unknown' && (
          <button type="button" className="ot-btn ot-btn-sm" disabled={busy} onClick={() => run(true)}>
            {busy ? tx("Trying…") : tx("Retry")}
          </button>
        )}
        {state === 'disabled' && <AddFeatureAction feature="hosted_models" className="ot-btn ot-btn-sm" />}
        {state !== 'disabled' && !bad && !compact && !active && (
          <button type="button" className="ot-btn ot-btn-sm" disabled={busy} onClick={() => run(false)}>
            {busy ? tx("Checking…") : tx("Refresh")}
          </button>
        )}
      </div>
      {state === 'not_started' && (
        <p className="fm-fine">{tx("Runs the Kentucky AI Floors & Rooms Model (Beta) directly on this sheet — no Assistant required.")}{" "}<span data-testid="floor-model-price">{price}</span></p>
      )}
    </>
  );
}

export default function FloorModelPanel({ projectId, sheet, onTakeOff = null, onSetScale = null }) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState(null);
  const [proposingKey, setProposingKey] = useState('');   // the job whose add is in flight ('' when none)
  const [added, setAdded] = useState(null);                // {key, count}: the job whose rooms landed, and how many
  const [wantAutoRun, setWantAutoRun] = useState(false);
  const btnRef = useRef(null);
  const cardRef = useRef(null);
  const autoProposedRef = useRef('');
  const autoStartedRef = useRef('');
  const wasActiveRef = useRef(false);
  const fm = useFloorModel(projectId, sheet, { enabled: open || wantAutoRun });
  const { status, state, active, elapsed, done, busy, run } = fm;
  const jobKey = floorJobKey(projectId, sheet, status);
  // an add of this job under way on the server (started here, in another tab, or before the browser closed)
  const serverAdd = serverAdding(status);
  const waitIndex = indexPending(status);   // the set's index is still finishing: nothing is added or asked yet
  const proposing = proposingKey === jobKey || serverAdd;
  const landed = landedFor({ added, status, key: jobKey, statusAt: fm.statusAt });   // this page's add, or what the server says is left
  // opened again: look at the sheet afresh, so rooms dismissed meanwhile are not still counted as on the sheet
  useEffect(() => { if (open && done && !busy) run(false); }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  // a plan drawn twice on the sheet: the copy to add, per job (the copy kept with the job, else the larger, until the person picks)
  // the server's read of the sheet's room numbers first, else the model's rooms looking alike
  const duplicate = useMemo(() => (done ? (serverCopies(status) || duplicatePlan(status?.rooms)) : null), [done, status]);
  const [copyPick, setCopyPick] = useState(null);   // {key, id}
  const copy = copyPick?.key === jobKey ? copyPick.id : defaultCopy(duplicate, status?.keep_box);   // the choice kept with the job
  const keepBox = duplicateChoices(duplicate).find((c) => c.id === copy)?.keep_box || null;
  const overlap = useMemo(() => floorOverlap(status), [status]);   // a floor already taken off: asked before the add

  useEffect(() => {
    autoProposedRef.current = '';
    autoStartedRef.current = '';
    wasActiveRef.current = false;
    setWantAutoRun(false);
  }, [projectId, sheet]);

  // Open & auto-run when clicked from Run models -> Floors & Rooms (Beta), or resumed after adding a card
  useEffect(() => {
    const onOpen = (e) => {
      if (!e.detail || (e.detail.projectId && e.detail.projectId !== projectId)) return;
      if (e.detail.sheetId && e.detail.sheetId !== sheet) return;
      e.preventDefault();
      setOpen(true);
      if (e.detail.autoRun) {
        autoProposedRef.current = '';
        autoStartedRef.current = '';
        setWantAutoRun(true);
      }
    };
    window.addEventListener('otp:open-floor-model', onOpen);
    return () => window.removeEventListener('otp:open-floor-model', onOpen);
  }, [projectId, sheet]);

  const place = useCallback(() => {
    const anchor = btnRef.current || document.querySelector('[data-testid="ai-takeoff"]');
    const r = anchor?.getBoundingClientRect();
    const w = Math.min(360, window.innerWidth - 24);
    if (!r) {
      setPos({ top: 56, left: Math.max(12, window.innerWidth - w - 16), width: w });
      return;
    }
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

  useEffect(() => {
    if (!open) return undefined;
    const key = (e) => { if (e.key === 'Escape') { setOpen(false); btnRef.current?.focus(); } };
    const down = (e) => { if (!cardRef.current?.contains(e.target) && !btnRef.current?.contains(e.target)) setOpen(false); };
    document.addEventListener('keydown', key);
    document.addEventListener('mousedown', down);
    return () => { document.removeEventListener('keydown', key); document.removeEventListener('mousedown', down); };
  }, [open]);

  const proposeRooms = useCallback(async () => {
    if (onTakeOff) {
      setOpen(false);
      onTakeOff();
      return;
    }
    const key = jobKey;   // the busy and done states belong to this job, whatever the card shows when the answer comes
    setProposingKey(key);
    try {
      const res = await api.floorCvPropose(projectId, sheet, keepBox, !!duplicate && copy === 'both');
      if (res?.status === 'choose_copy' || res?.status === 'index_pending') { setOpen(true); run(false); return; }   // the card says why   // a plan drawn twice and no copy chosen: the card asks
      const count = roomsAddedCount(res);
      if (count) setAdded({ key, count, at: Date.now() });
      // Reveal the Flooring trade lens if the user is currently filtered to another trade (e.g. Doors)
      // so the newly added (or already-present) room polygons appear immediately on the canvas.
      window.dispatchEvent(new CustomEvent('otp:assistant-wrote', {
        detail: { projectId, sheetId: sheet, revealPackage: 'flooring', openReview: (res?.proposed_count || 0) > 0 },
      }));
      if (res?.proposed_count > 0) {
        toast.success(tx("Added {{n}} suggested rooms to the sheet — review and Keep them.", { n: res.proposed_count }));
        if (leftOutText(res)) toast.info(leftOutText(res));   // the pieces of the copy not placed, said, never silent
        setOpen(false);
      } else if (res?.already_count > 0) {
        toast.info(tx("All {{n}} detected rooms are already on this sheet — showing Flooring.", { n: res.already_count }));
        setOpen(false);
      } else {
        toast.info(res?.message || tx("No new floor rooms to add on this sheet."));
      }
    } catch (e) {
      toast.error(plainError(e, tx("Could not add rooms to the sheet")));
    } finally {
      setProposingKey((k) => (k === key ? '' : k));
    }
  }, [onTakeOff, projectId, sheet, jobKey, keepBox, duplicate, copy, run]);

  // Auto-start when opened from Run models -> Floors & Rooms (Beta) (or resumed after adding a card) and sheet hasn't been processed yet
  useEffect(() => {
    if (!wantAutoRun || busy || (!fm.locked && state !== 'not_started')) return;
    const key = `${projectId}|${sheet}`;
    if (autoStartedRef.current === key) return;
    autoStartedRef.current = key;
    run(true);
  }, [wantAutoRun, busy, fm.locked, state, projectId, sheet, run]);

  // Track active runs so when the GPU worker finishes (active -> done), rooms populate onto the sheet automatically
  useEffect(() => {
    if (active) wasActiveRef.current = true;
  }, [active]);

  // an add this page only watched (it ran on the server) has landed: show its rooms on the canvas, as this page's own add does
  const sawServerAddRef = useRef(false);
  useEffect(() => {
    if (serverAdd) { sawServerAddRef.current = true; return; }
    if (!sawServerAddRef.current || !done) return;
    sawServerAddRef.current = false;
    window.dispatchEvent(new CustomEvent('otp:assistant-wrote', { detail: { projectId, sheetId: sheet, revealPackage: 'flooring', openReview: true } }));
  }, [serverAdd, done, projectId, sheet]);

  // once per job: an open from Run models on a sheet whose rooms already landed shows "N rooms on the sheet", it does not
  // run the whole add again (bug 2026-12-15: every open re-ran it and the card sat on "Adding rooms…")
  useEffect(() => {
    if (serverAdd || waitIndex) return;   // the server's add runs, or the index is not ready: nothing is asked or added yet
    if (done && wantAutoRun && landed?.key === jobKey) { setWantAutoRun(false); return; }
    if (askBeforeAdd({ done, watched: wasActiveRef.current, wantAutoRun, key: jobKey, lastKey: autoProposedRef.current, added: landed,
      needsChoice: !!duplicate || !!overlap })) {
      // the person chooses: the card opens on the question, nothing is added by itself
      autoProposedRef.current = jobKey;
      wasActiveRef.current = false;
      setWantAutoRun(false);
      setOpen(true);
      return;
    }
    if (!shouldAutoAdd({ done, busy: !!proposingKey || serverAdd, watched: wasActiveRef.current, wantAutoRun, key: jobKey, lastKey: autoProposedRef.current,
      added: landed, duplicate: !!duplicate || !!overlap, dismissed: Number(status?.dismissed) || 0 })) return;
    autoProposedRef.current = jobKey;
    wasActiveRef.current = false;
    setWantAutoRun(false);
    proposeRooms();
  }, [done, proposingKey, serverAdd, waitIndex, wantAutoRun, jobKey, landed, proposeRooms, duplicate, overlap]);

  const pct = typeof status?.progress_pct === 'number' ? status.progress_pct : null;
  const card = open && pos && createPortal(
    <section ref={cardRef} className="fm-card" role="dialog" aria-label={tx("Floors & Rooms (Beta)")} style={{ top: pos.top, left: pos.left, width: pos.width }}>
      <header className="fm-head">
        <strong>{tx("Floors & Rooms")}<span className="fm-beta">{tx("Beta")}</span></strong>
        <button type="button" className="fm-x" aria-label={tx("Close")} onClick={() => setOpen(false)}><Icon name="close" size={14} /></button>
      </header>
      <p className="fm-lede">{tx("Traces every floor room on this sheet straight from CAD walls and doors. Rooms land as Suggested until you Keep them.")}</p>
      <FloorModelBody fm={fm} projectId={projectId} sheet={sheet} onTakeOff={proposeRooms}
        onSetScale={onSetScale ? () => { setOpen(false); onSetScale(); } : null}
        takeOff={floorAddButton({ busyKey: proposingKey, added: landed, key: jobKey, adding: serverAdd, waiting: waitIndex })}
        duplicate={duplicate} copy={copy} onCopy={(id) => setCopyPick({ key: jobKey, id })} overlap={overlap} />
    </section>,
    document.body,
  );

  // Stay unobtrusive when idle & closed (launched from Run models -> Floors & Rooms Beta);
  // show a live progress pill on the top bar while running, placing rooms, or when open!
  if (!open && !active && !proposing) return card || null;
  return (
    <>
      <button ref={btnRef} type="button" className={`fm-trigger${(active || proposing) ? ' is-running' : ''}${done && !proposing ? ' is-done' : ''}`}
        onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-haspopup="dialog" data-testid="floor-model-trigger"
        title={proposing ? tx("Placing rooms on sheet…") : active ? `${status?.stage_label || LABEL[state]}${pct != null ? ` (${pct}%)` : ''}` : tx("Floors & Rooms (Beta)")}>
        {(active || proposing) && <span className="fm-dot" aria-hidden="true" />}
        <span>{proposing ? tx("Placing rooms…") : tx("Floors")}</span>
        {active && pct != null && <span className="fm-trigger-time">{pct}%</span>}
        {active && pct == null && elapsed != null && <span className="fm-trigger-time">{clock(elapsed)}</span>}
        {done && !proposing && status?.room_count != null && <span className="fm-trigger-time">{landed?.count ?? floorCopyPreview(status, duplicate, copy).room_count}</span>}
      </button>
      {card}
    </>
  );
}
