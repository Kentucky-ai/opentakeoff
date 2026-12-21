import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { api } from '../api.js';
import { authedFetch } from '../authToken.js';
import { modelRuns } from '../lib/modelRunEvents.js';
import { Icon } from '../brand/icons.jsx';
import { plainError } from '../lib/assistantRun.js';
import { toast } from '../lib/toast.js';
import { addLabel, addedText, costNote, ductText, kindsText, heldNote, heldReady, hvacCardState, hvacChipShown, hvacLooks, needsTotals, rerunNote, notAddedText, outputOffered, responseErrorText } from '../lib/hvacResult.js';
import './floorModelPanel.css';
import PaidFeatureLocked, { AddFeatureAction, modelLockOf as paidFeatureOf } from './PaidFeatureLocked.jsx';
import { tx } from "../i18n/index.js";
import { useAddedModels } from "../hooks/useKentuckyExtensions.js";
import { checkFailed } from "../lib/modelCheck.js";
import { refreshBilling, useBilling } from "../lib/billing.js";
import { freeModelSheets, modelRunWords } from "../lib/takeoffPrice.js";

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

// A status answer as a run outcome (lib/modelRuns.js): done (with what it found), failed, or still going.
export function hvacOutcome(result) {
  if (result?.state === 'done') {
    return { state: 'done', items: Number(result.object_count) || 0 };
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
  const [rerun, setRerun] = useState('');   // why Run again changed nothing (lib/hvacResult.rerunNote)
  const [tick, setTick] = useState(0);
  const generation = useRef(0);
  const lastState = useRef('');   // the last state shown: a poll of a running job that fails once is not "not run yet"
  const jobRef = useRef('');        // the job the card shows: Run again that answers with it again changed nothing
  // analytics (lib/modelRuns.js): one run per project sheet; started when the sheet is really sent, ended by a status answer,
  // an error, the timeout or the app closing, and followed in the background if this panel goes away while it runs
  const runKey = `hvac:${projectId}:${sheet}`;

  useEffect(() => {
    generation.current++;
    setStatus(null); setError(''); setLocked(null); setNeedsScale(false); setBusy(false); setTick(0); setRerun('');
    return () => {
      if (modelRuns.isOpen('hvac', runKey)) modelRuns.follow('hvac', () => api.hvacStatus(projectId, sheet).then(hvacOutcome), runKey);
    };
  }, [projectId, sheet]); // eslint-disable-line react-hooks/exhaustive-deps

  const run = useCallback(async (submit = false) => {
    const current = generation.current;
    setBusy(true); setError('');
    const priorJob = jobRef.current;
    const priorState = lastState.current;
    try {
      if (submit) { setNeedsScale(false); setRerun(''); modelRuns.start('hvac', { sheets: 1 }, runKey); }
      let result = await (submit ? api.hvacStart(projectId, sheet) : api.hvacStatus(projectId, sheet));
      // a finished answer without its totals: read them now (a done card never polls again)
      if (submit && needsTotals(result)) result = await api.hvacStatus(projectId, sheet).catch(() => result);
      if (current === generation.current) {
        setStatus(result); setLocked(null); setTick(0); lastState.current = result?.state || '';
        if (submit) setRerun(rerunNote(result, priorJob));
      }
      // a run that just finished used a free sheet or was billed: the free sheets left are read again for the cost line
      if (result?.state === 'done' && (submit || ACTIVE.has(priorState))) refreshBilling(true);
      modelRuns.observe('hvac', hvacOutcome(result), runKey);   // ends a run this panel started (a cached answer read on open is not one)
      return result;
    } catch (e) {
      // a refused start ends the run; a status poll that failed once leaves it running (the next poll, the background follow
      // or the timeout ends it)
      if (submit || paidFeatureOf(e)) modelRuns.fail('hvac', e, runKey);
      if (current !== generation.current) return null;
      if (paidFeatureOf(e)) setLocked(paidFeatureOf(e));
      else if (scaleRefusal(e)) setNeedsScale(true);
      // only looking (the panel opening): not a red failure, the panel opens ready to run with a note (live test 2026-12-14)
      else if (!submit && !ACTIVE.has(lastState.current)) setStatus(checkFailed(e, tx("The HVAC model couldn't be reached to look up this sheet's last run.")));
      else setError(plainError(e, tx("Could not reach the HVAC model")));
      return null;
    } finally {
      if (current === generation.current) setBusy(false);
    }
  }, [projectId, sheet, runKey]);

  const state = status?.state;
  jobRef.current = status?.job_id || '';
  const active = ACTIVE.has(state);
  useEffect(() => { if (enabled && sheet && !status && !error && !locked) run(); }, [enabled, sheet, status, error, locked, run]);
  useEffect(() => {
    if (!active) return undefined;
    const poll = setInterval(() => run(false), POLL_MS);
    const sec = setInterval(() => setTick((t) => t + 1), 1000);
    return () => { clearInterval(poll); clearInterval(sec); };
  }, [active, run]);
  const elapsed = status?.elapsed_seconds != null ? status.elapsed_seconds + tick : null;
  // this job's results are on the sheet (the server says so from now on too): Add to sheet reads "Added to sheet"
  // (the runs held for the scale's confirmation stay offered until an add lands them: held_count from its answer)
  const markAdded = useCallback((jobId, heldCount) => setStatus((s) => (s && (!jobId || s.job_id === jobId)
    ? { ...s, added: true, ...(heldCount != null ? { held_count: heldCount, ...(heldCount ? {} : { held_ready: false, held_rerun: false }) } : {}) }
    : s)), []);
  return { status, error, locked, busy, run, state, active, elapsed, needsScale, markAdded, rerun, done: state === 'done', bad: state === 'failed' || !!error };
}

/** Whether Run must wait for a scale: the canvas knows (hasScale, live), else the server's not_started answer, else a refused start.
 *  Not when the server offers a printed scale the run sets itself (status.scale_offer), unless a start was refused for it. */
export function scaleMissing({ hasScale, status, needsScale }) {
  if (hasScale === true) return false;
  if (status?.scale_offer === true && !needsScale) return false;
  if (hasScale === false) return true;
  return status?.scale_set === false || !!needsScale;
}

function ReviewAreas({ plan, sheet }) {
  if (!plan) return null;
  return (
    <details className="hvac-schedules" data-testid="hvac-areas">
      <summary>{plan.areas.length ? (plan.areas.length === 1 ? tx("Inspect 1 plan area") : tx("Inspect {{n}} plan areas", { n: plan.areas.length })) : tx("Check plan coverage")}</summary>
      <div>{tx("Model totals can miss work. Check the original drawing for gaps, including outside these areas.")}</div>
      {Object.entries(plan.count_differences).map(([key, counts]) => (
        <div key={key} className="hvac-warning">{key === "equipment" ? tx("Equipment") : tx("Air devices")} · {tx("{{a}} reported, {{b}} located", { a: counts.reported, b: counts.located })}</div>
      ))}
      {plan.areas.length > 0 && <div>{tx("Select an area to zoom. Longest flagged footage first. Each run appears once, by its center.")}</div>}
      <div className="hvac-issues">
        {plan.areas.map(area => (
          <button type="button" key={area.area} onClick={() => window.dispatchEvent(new CustomEvent('otp:canvas-frame', {
            detail: { sheetId: sheet, box: area.box },
          }))}>
            <strong>{area.area}</strong> · {[
              area.runs > 0 && (area.runs === 1 ? tx("1 run ({{ft}} ft)", { ft: area.known_lf }) : tx("{{n}} runs ({{ft}} ft)", { n: area.runs, ft: area.known_lf })),
              area.devices > 0 && (area.devices === 1 ? tx("1 unpaired device") : tx("{{n}} unpaired devices", { n: area.devices })),
              area.marks > 0 && (area.marks === 1 ? tx("1 open mark") : tx("{{n}} open marks", { n: area.marks })),
            ].filter(Boolean).join(' · ')}
          </button>
        ))}
      </div>
    </details>
  );
}

function ScheduleReview({ projectId, sheet, status }) {
  const first = status.schedule_review;
  const [page, setPage] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const review = page || first;
  if (!review) return null;
  const message = {
    indexer_required: tx("Add Plan Indexer to compare schedule marks."),
    no_index: tx("Schedule checks need an indexed plan set."),
    no_schedules: tx("No matching HVAC schedules were indexed."),
    stale: tx("Sheet or index changed. Refresh before comparing marks."),
    no_scale: tx("Set scale to compare marks."),
    unavailable: tx("Schedule checks are unavailable. Refresh to retry."),
  };
  const cad = review.cad || {};
  const showCad = !!(cad.blocks || cad.repeated_figures || cad.ducts || cad.duct_gaps || cad.native_unavailable || cad.vectors_unavailable);
  if (!showCad && review.state !== 'ready') return <p className="fm-note">{message[review.state]}</p>;
  const reason = {
    cad_duct: tx("Check the system and width"),
    cad_gap: tx("Check for a missing duct run"),
    cad_conflict: tx("Check CAD against the model and schedule"),
    text_only: tx("Schedule mark found in page text. Verify the symbol."),
    no_device: tx("No nearby device"),
    ambiguous_location: tx("Several possible matches"),
    ambiguous_schedule: tx("Check the schedule row"),
    different_tag: tx("Model reads a different mark"),
    missing_tag: tx("Model has no mark"),
  };
  const jump = ([l, t, r, b]) => {
    const x = (l + r) / 2, y = (t + b) / 2;
    const box = [Math.max(0, x - .08), Math.max(0, y - .08), Math.min(1, x + .08), Math.min(1, y + .08)];
    window.dispatchEvent(new CustomEvent('otp:canvas-frame', { detail: { sheetId: sheet, box } }));
  };
  const turn = async offset => {
    setBusy(true); setError('');
    try {
      const next = await api.hvacReview(projectId, sheet, offset);
      if (next.job_id !== status.job_id) throw new Error(tx("The run changed. Refresh the result."));
      setPage(next);
    } catch (err) { setError(plainError(err, tx("Refresh the result to try again."))); }
    finally { setBusy(false); }
  };
  const offset = review.offset || 0;
  return (
    <details className="hvac-schedules" data-testid="hvac-schedules">
      <summary>{showCad ? tx("Drawing checks · {{n}} open", { n: review.total }) : review.tags ? tx("Schedule checks · {{n}} open", { n: review.total }) : tx("No schedule marks located on this plan")}</summary>
      {review.state !== 'ready' && <div>{message[review.state]}</div>}
      {cad.blocks > 0 && <div>{tx("CAD blocks · {{n}} / Paired devices · {{m}}", { n: cad.blocks, m: cad.paired || 0 })}</div>}
      {cad.repeated_figures > 0 && <div>{tx("Repeated PDF symbols · {{n}}", { n: cad.repeated_figures })}</div>}
      {(cad.schedules > 0 || cad.legends > 0) && <div>{tx("Schedule links · {{n}} / Legend links · {{m}}", { n: cad.schedules || 0, m: cad.legends || 0 })}</div>}
      {cad.ducts > 0 && <div>{tx("Runs with paired duct lines · {{n}}", { n: cad.ducts })}</div>}
      {cad.traced > 0 ? <div>{tx("{{n}} CAD runs replace {{m}} model fragments. Check both ends before estimating.", { n: cad.traced, m: cad.replaced })}</div>
        : showCad && <div>{tx("Drawing clues are for review only. No quantities were added.")}</div>}
      {(cad.native_unavailable || cad.vectors_unavailable || cad.truncated || cad.vector_limit) &&
        <div>{tx("Some drawing checks were unavailable. Verify coverage on the sheet.")}</div>}
      {review.legend_hints > 0 && <div>{tx("Legend references · {{n}}", { n: review.legend_hints })}</div>}
      {review.state === 'ready' && (!showCad || review.tags > 0) && <div>{tx("Plan marks · {{n}} / Nearby devices · {{m}} / Matching labels · {{a}}",
        { n: review.tags, m: review.paired, a: review.agreed })}</div>}
      {(!showCad || review.tags > 0) && review.devices_without_anchor > 0 && <div>{tx("Devices without a paired mark · {{n}}", { n: review.devices_without_anchor })}</div>}
      {review.total > 0 && <p>{showCad ? tx("Select a location to inspect it on the drawing.") : tx("Select a mark to inspect its location. Check the leader before changing a device.")}</p>}
      <div className="hvac-issues">
        {review.issues.map((item, i) => (
          <button type="button" key={offset + i} onClick={() => jump(item.box)}>
            <strong>{item.mark}</strong> · {item.reason === "repeat_note" ? tx("TYP ({{n}}) · check the group before counting", { n: item.typ }) : reason[item.reason]} {item.model_tag && ('(' + item.model_tag + ')')}
            {item.span_ft > 0 && <small>{tx("Check span · {{n}} ft / Line spacing · {{m}} in", { n: item.span_ft, m: item.spacing_in })}</small>}
            {item.sheet && <small>{item.sheet}</small>}
          </button>
        ))}
      </div>
      {offset > 0 && <button type="button" className="ot-btn ot-btn-sm" disabled={busy} onClick={() => turn(Math.max(0, offset - 10))}>{tx("Previous")}</button>}
      {offset + review.issues.length < review.total && <button type="button" className="ot-btn ot-btn-sm" disabled={busy} onClick={() => turn(offset + 10)}>{tx("Next")}</button>}
      {error && <div role="alert">{error}</div>}
    </details>
  );
}

export function HvacModelBody({ hm, projectId = '', sheet = '', onAdd, onDownload = null, adding = false, downloading = '', hasScale, scaleConfirmed, onSetScale = null }) {
  const { status, error, busy, run, state, active, elapsed, done, bad } = hm;
  const added = useAddedModels();
  const billing = useBilling();
  const price = modelRunWords(added.prices?.hvac, freeModelSheets(billing));   // the run's price before the click
  // a paid or permission refusal is the paid-feature lock (Add the model / Add a card); once a card is saved the person is
  // offered the run again via a mount-safe event (never re-run on its own: it is charged, and never a stale unmounted hook closure)
  if (hvacCardState(hm) === 'locked') return <PaidFeatureLocked feature="hosted_models" detail={hm.locked} compact from="hvac_model" model="hvac"
    resume={{ label: tx("Run HVAC now"), event: "otp:open-hvac-model", detail: { projectId, sheetId: sheet, autoRun: true } }} />;
  const noScale = scaleMissing({ hasScale, status, needsScale: hm.needsScale }) && (state === 'not_started' || hm.needsScale);
  const pct = typeof status?.progress_pct === 'number' ? Math.max(0, Math.min(100, status.progress_pct)) : null;
  const liveLabel = active && status?.stage_label ? status.stage_label : (LABEL[state] || state);
  const review = Number(status?.review_count) || 0;
  const fittings = Number(status?.fitting_count) || 0;
  const accessories = Number(status?.accessory_count) || 0;
  const addHeld = heldReady(status, scaleConfirmed);      // runs held for the scale, which is confirmed now
  const held = heldNote(status, scaleConfirmed);
  const runCount = Number(status?.items_by_kind?.runs) || 0;
  const checkScale = done && !status?.added && scaleConfirmed === false && runCount > 0;
  const countsOnly = Number(status?.items_by_kind?.total) > runCount;
  return (
    <>
      {hvacCardState(hm) === 'status' ? (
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
              {status.items_by_kind ? (
                // what Add to sheet places, counted the way its toast counts (lib/hvacResult.kindsText)
                <>{ductText(status)}<br /><span data-testid="hvac-kinds">{kindsText(status.items_by_kind)}</span></>
              ) : (
                <>{ductText(status)} · {tx("{{grilles}} grilles, registers and diffusers · {{equipment}} pieces of equipment", {
                  grilles: status.grille_count ?? 0, equipment: status.equipment_count ?? 0 })}
                  {(fittings > 0 || accessories > 0) && (
                    <><br />{tx("{{fittings}} fittings · {{accessories}} dampers, valves and risers", { fittings, accessories })}</>
                  )}</>
              )}
              {review > 0 && <><br />{tx("{{n}} items are marked to check.", { n: review })}</>}
              {Number(status.pipe_lf) > 0 && <><br /><strong>{tx("{{n}} ft of piping", { n: Number(status.pipe_lf).toLocaleString() })}</strong></>}
              {status.unsized_runs > 0 && <><br />{tx("Runs missing a size · {{n}}", { n: status.unsized_runs })}</>}
              {status.skipped_items > 0 && <><br />{tx("Items without usable geometry · {{n}}", { n: status.skipped_items })}</>}
              {status.model_version && <><br /><span className="hvac-version" title={status.model_version}>{status.model_version.split("-").slice(0, 2).join("-")}</span></>}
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
      {done && Object.entries(status.length_differences || {}).map(([group, lf]) => (
        <p className="hvac-warning" key={group} role="status" data-testid="hvac-length-check">
          <strong>{({ flex: tx("Check flex"), pipe: tx("Check piping"), duct: tx("Check rigid duct") })[group]}</strong>
          {" "}{tx("The model reports {{a}} ft. The lines measure {{b}} ft.", { a: lf.model, b: lf.drawing })}
        </p>
      ))}
      {done && status.flex_paths > 0 && <p className="fm-note">{tx("Curved flex paths · {{n}}", { n: status.flex_paths })}</p>}
      {done && status.flex_paths_invalid && <p className="hvac-warning">{tx("Flex paths failed validation. Verify the original runs.")}</p>}
      {done && status.flex_material_difference && (
        <p className="hvac-warning" data-testid="hvac-material-check">
          {tx("Flex material list shows {{a}} ft. The model reports {{b}} ft.",
            { a: status.flex_material_difference.bom, b: status.flex_material_difference.model })}
        </p>
      )}
      {done && status.estimate_check_count > 0 && <p className="fm-note">{(status.estimate_check_count === 1 ? tx("Review before estimating · 1 run") : tx("Review before estimating · {{n}} runs", { n: status.estimate_check_count }))}</p>}
      {done && <ReviewAreas plan={status.review_plan} sheet={sheet} />}
      {done && <ScheduleReview key={status.job_id + sheet + JSON.stringify(status.schedule_review)} projectId={projectId} sheet={sheet} status={status} />}
      {checkScale && (
        <div className="hvac-warning" role="status" data-testid="hvac-scale-warning">
          <strong>{(runCount === 1 ? tx("Confirm the scale to add 1 run.") : tx("Confirm the scale to add {{n}} runs.", { n: runCount }))}</strong>
          {countsOnly && <div>{tx("Until then, only counts can be added.")}</div>}
          {onSetScale && <button className="ot-btn ot-btn-sm ot-btn-primary" type="button" onClick={onSetScale}
            data-testid="hvac-review-scale">{tx("Check scale")}</button>}
        </div>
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
          <button type="button" className="ot-btn ot-btn-primary ot-btn-sm" disabled={adding || (checkScale && !countsOnly) || (!!status?.added && !addHeld)} onClick={onAdd}
            data-testid="hvac-add" aria-pressed={status?.added && !addHeld ? true : undefined}>
            {checkScale && countsOnly && !adding ? tx("Add counts only") : adding ? tx("Adding to the sheet…") : addLabel(status, scaleConfirmed)}
          </button>
        )}
        {done && (
          <button type="button" className="ot-btn ot-btn-sm" disabled={busy} onClick={() => run(true)} data-testid="hvac-run-again"
            title={tx("Send this sheet to the HVAC model again (a sheet already run at this scale is not charged again)")}>
            {busy ? tx("Starting…") : tx("Run again")}
          </button>
        )}
        {done && onDownload && (
          <>
            {outputOffered(status, 'pdf') && (
              <button type="button" className="ot-btn ot-btn-sm" disabled={!!downloading} onClick={() => onDownload('pdf')}
                title={tx("Download the vector color-coded overlay PDF (overlay_by_size.pdf)")}>
                {downloading === 'pdf' ? tx("Downloading…") : tx("Overlay PDF")}
              </button>
            )}
            {outputOffered(status, 'csv') && (
              <button type="button" className="ot-btn ot-btn-sm" disabled={!!downloading} onClick={() => onDownload('csv')}
                title={tx("Download the HVAC bid sheet CSV (bidsheet.csv)")}>
                {downloading === 'csv' ? tx("Downloading…") : tx("Bid sheet CSV")}
              </button>
            )}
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
      {done && held && <p className="fm-note" role="status" data-testid="hvac-held">{held}</p>}
      {done && hm.rerun && <p className="fm-note" role="status" data-testid="hvac-rerun-note">{hm.rerun}</p>}
      {done && costNote(status, added.prices?.hvac, freeModelSheets(billing)) && (
        <p className="fm-fine" data-testid="hvac-cost-note">{costNote(status, added.prices?.hvac, freeModelSheets(billing))}</p>
      )}
      {noScale && (
        <p className="fm-note" id="hvac-needs-scale" role="status" data-testid="hvac-needs-scale">
          {tx("Set this sheet's scale first: the HVAC model measures ductwork in feet.")}</p>
      )}
      {hm.needsScale && !noScale && (
        <p className="fm-note" role="status">{tx("The scale is still being saved. Try again in a moment.")}</p>
      )}
      {state === 'not_started' && (
        <p className="fm-fine">{tx("Runs the Kentucky AI HVAC model (Beta) directly on this sheet — no Assistant required.")}{" "}<span data-testid="hvac-model-price">{price}</span></p>
      )}
    </>
  );
}

export default function HvacModelPanel({ projectId, sheet, hasScale, scaleConfirmed, onSetScale = null }) {
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState(null);
  const [adding, setAdding] = useState(false);
  const [downloading, setDownloading] = useState('');
  const [wantAutoRun, setWantAutoRun] = useState(false);
  const btnRef = useRef(null);
  const cardRef = useRef(null);
  const autoStartedRef = useRef('');
  const addedModels = useAddedModels();
  // a company with the HVAC model looks at the sheet as it opens, so a finished run keeps its chip after a reload
  const hm = useHvacModel(projectId, sheet, { enabled: hvacLooks({ open, autoRun: wantAutoRun, added: !!addedModels.hvac, sheet }) });
  const { status, state, active, elapsed, done, busy, run } = hm;
  // the scale confirmed (or changed) after an add held runs for it: read the status again, so the card offers them
  const heldCount = Number(status?.held_count) || 0;
  useEffect(() => { if (heldCount > 0 && scaleConfirmed) run(false); }, [scaleConfirmed]); // eslint-disable-line react-hooks/exhaustive-deps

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
    const anchor = btnRef.current || document.querySelector('[data-testid="ai-takeoff"]');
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
      if (res?.added) hm.markAdded(hm.status?.job_id, Number(res.held_count) || 0);
      const missing = notAddedText(res);
      if (res?.proposed_count > 0) {
        const added = addedText(res);
        if (missing) toast.warn(`${added} ${missing}`);
        else toast.success(added);
        setOpen(false);
      } else if (missing) {
        toast.warn(missing);
      } else {
        toast.info(tx("Nothing new to add: these are already on the sheet."));
      }
    } catch (e) {
      if (e?.status === 409) window.dispatchEvent(new CustomEvent('otp:assistant-wrote', { detail: { projectId } }));
      toast.error(plainError(e, tx("Could not add the HVAC results to the sheet")));
    } finally {
      setAdding(false);
    }
  }, [projectId, sheet, hm.markAdded, hm.status?.job_id]);

  const downloadOutput = useCallback(async (kind) => {
    setDownloading(kind);
    try {
      const r = await authedFetch(api.hvacArtifactUrl(projectId, sheet, kind));
      if (!r.ok) {
        // the route's words through the app's error toast, never its JSON body as it came
        const txt = await r.text().catch(() => '');
        throw new Error(responseErrorText(r.status, txt));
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
    <section ref={cardRef} className="fm-card hvac-card" role="dialog" aria-label={tx("HVAC (Beta)")} data-testid="hvac-model-card" style={{ top: pos.top, left: pos.left, width: pos.width }}>
      <header className="fm-head">
        <strong>{tx("HVAC")}<span className="fm-beta">{tx("Beta")}</span></strong>
        <button type="button" className="fm-x" aria-label={tx("Close")} onClick={() => setOpen(false)}><Icon name="close" size={14} /></button>
      </header>
      <p className="fm-lede">{tx("Review suggested ductwork, piping, fittings and devices before keeping them.")}</p>
      <HvacModelBody hm={hm} projectId={projectId} sheet={sheet} onAdd={addToSheet} onDownload={downloadOutput} adding={adding} downloading={downloading}
        hasScale={hasScale} scaleConfirmed={scaleConfirmed} onSetScale={onSetScale ? () => { setOpen(false); onSetScale(); } : null} />
    </section>,
    document.body,
  );

  // Stay unobtrusive when idle & closed; show a live progress pill on the top bar while running or when open.
  if (!hvacChipShown({ open, active, done })) return card || null;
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
