import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "../api.js";
import { Icon } from "../brand/icons.jsx";
import { plainError } from "../lib/assistantRun.js";
import { toast } from "../lib/toast.js";
import { modelRuns } from "../lib/modelRunEvents.js";
import {
  COVERAGE_MODES,
  DEFAULT_COVERAGE_STATE,
  HAZARD_CLASSES,
  normalizeHazardClass,
} from "../lib/sprinklerCoverage.js";
import "./floorModelPanel.css";
import PaidFeatureLocked, { AddFeatureAction, modelLockOf as paidFeatureOf } from "./PaidFeatureLocked.jsx";
import { tx } from "../i18n/index.js";

// Fire Suppression & Sprinkler Model (Beta) + toggleable NFPA 13 Sprinkler Head Coverage Add-On.
// Mirrors HvacModelPanel.jsx / FloorModelPanel.jsx: one click from Run models -> Fire Suppression,
// streams live progress, lands sprinkler heads & drawn piping as Suggested shapes, and lets the
// estimator toggle the NFPA 13 sprinkler head coverage overlay on/off as an add-on on the canvas.
const ACTIVE = new Set(["submitting", "queued", "running"]);
const POLL_MS = 2000;
const LABEL = {
  disabled: tx("Not set up on this workspace"),
  not_started: tx("Ready to find sprinkler heads on this sheet"),
  submitting: tx("Sending the sheet…"),
  queued: tx("Waiting for a model slot…"),
  running: tx("Reading the fire protection plan…"),
  done: tx("Fire suppression ready"),
  failed: tx("Processing failed"),
};
const clock = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
const fmt = (n) => (Number.isFinite(Number(n)) ? Math.round(Number(n)).toLocaleString() : "0");

export function sprinklerOutcome(result) {
  if (result?.state === "done") return { state: "done", items: Number(result.head_count) || 0 };
  if (result?.state === "failed") return { state: "failed", reason: "model_failed" };
  if (result?.state === "disabled") return { state: "failed", reason: "disabled" };
  if (result?.state === "not_started") return { state: "not_started" };
  return null;
}

const scaleRefusal = (e) => e?.status === 422 && /scale/i.test(String(e?.message || e?.detail || ""));

export function useSprinklerModel(projectId, sheet, { enabled = true } = {}) {
  const [status, setStatus] = useState(null);
  const [error, setError] = useState("");
  const [locked, setLocked] = useState(null);
  const [needsScale, setNeedsScale] = useState(false);
  const [busy, setBusy] = useState(false);
  const [tick, setTick] = useState(0);
  const generation = useRef(0);
  const runKey = `sprinklers:${projectId}:${sheet}`;

  useEffect(() => {
    generation.current++;
    setStatus(null);
    setError("");
    setLocked(null);
    setNeedsScale(false);
    setBusy(false);
    setTick(0);
    return () => {
      if (modelRuns.isOpen("sprinklers", runKey)) {
        modelRuns.follow("sprinklers", () => api.sprinklerStatus(projectId, sheet).then(sprinklerOutcome), runKey);
      }
    };
  }, [projectId, sheet]); // eslint-disable-line react-hooks/exhaustive-deps

  const run = useCallback(async (submit = false, opts = {}) => {
    const current = generation.current;
    setBusy(true);
    setError("");
    try {
      if (submit) {
        setNeedsScale(false);
        modelRuns.start("sprinklers", { sheets: 1 }, runKey);
      }
      const result = await (submit
        ? api.sprinklerStart(projectId, sheet, opts)
        : api.sprinklerStatus(projectId, sheet));
      if (current === generation.current) {
        setStatus(result);
        setLocked(null);
        setTick(0);
      }
      modelRuns.observe("sprinklers", sprinklerOutcome(result), runKey);
      return result;
    } catch (e) {
      if (submit || paidFeatureOf(e)) modelRuns.fail("sprinklers", e, runKey);
      if (current !== generation.current) return null;
      if (paidFeatureOf(e)) setLocked(paidFeatureOf(e));
      else if (scaleRefusal(e)) setNeedsScale(true);
      else setError(plainError(e, tx("Could not reach the Fire Suppression model")));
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
  return {
    status, error, locked, busy, run, state, active, elapsed, needsScale,
    done: state === "done",
    bad: state === "failed" || !!error,
  };
}

export default function SprinklerModelPanel({
  projectId,
  sheet,
  hasScale,
  onSetScale = null,
  coverageState = DEFAULT_COVERAGE_STATE,
  onCoverageChange = null,
  liveCoverage = null,
  onServerCoverage = null,
}) {
  const [open, setOpen] = useState(false);
  const [adding, setAdding] = useState(false);
  const [pos, setPos] = useState(null);
  const btnRef = useRef(null);
  const cardRef = useRef(null);

  const sm = useSprinklerModel(projectId, sheet, { enabled: open });
  const { status, error, busy, run, state, active, elapsed, done, bad } = sm;

  // Propagate server coverage_qa upward whenever a finished sheet result arrives
  useEffect(() => {
    if (done && status?.coverage_qa && onServerCoverage) {
      onServerCoverage(sheet, status.coverage_qa);
      if (status.coverage_qa.hazard_class && onCoverageChange && !coverageState.userPickedHazard) {
        onCoverageChange({
          ...coverageState,
          hazardClass: normalizeHazardClass(status.coverage_qa.hazard_class),
        });
      }
    }
  }, [done, sheet, status?.coverage_qa]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const onOpen = (e) => {
      const d = e.detail || {};
      if (d.projectId && d.projectId !== projectId) return;
      if (d.sheetId && d.sheetId !== sheet) return;
      e.preventDefault();
      setOpen(true);
      if (d.enableCoverage && onCoverageChange) {
        onCoverageChange({ ...coverageState, enabled: true });
      }
    };
    window.addEventListener("otp:open-sprinkler-model", onOpen);
    return () => window.removeEventListener("otp:open-sprinkler-model", onOpen);
  }, [projectId, sheet, coverageState, onCoverageChange]);

  const place = useCallback(() => {
    const anchor = btnRef.current || document.querySelector('[data-testid="run-models"]');
    const r = anchor?.getBoundingClientRect();
    const w = Math.min(372, window.innerWidth - 24);
    if (!r) { setPos({ top: 56, left: Math.max(12, window.innerWidth - w - 16), width: w }); return; }
    setPos({ top: r.bottom + 8, left: Math.max(12, Math.min(r.right - w, window.innerWidth - w - 12)), width: w });
  }, []);

  useLayoutEffect(() => {
    if (!open) return undefined;
    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => { window.removeEventListener("resize", place); window.removeEventListener("scroll", place, true); };
  }, [open, place]);

  useEffect(() => {
    if (!open) return undefined;
    const key = (e) => { if (e.key === "Escape") { setOpen(false); btnRef.current?.focus(); } };
    const down = (e) => { if (!cardRef.current?.contains(e.target) && !btnRef.current?.contains(e.target)) setOpen(false); };
    document.addEventListener("keydown", key);
    document.addEventListener("mousedown", down);
    return () => { document.removeEventListener("keydown", key); document.removeEventListener("mousedown", down); };
  }, [open]);

  const addToSheet = useCallback(async () => {
    setAdding(true);
    try {
      const res = await api.sprinklerPropose(projectId, sheet);
      window.dispatchEvent(new CustomEvent("otp:assistant-wrote", { detail: { projectId } }));
      if (res?.proposed_count > 0) {
        toast.success(tx("Added {{n}} suggested fire protection items to the sheet — review and Keep them.", { n: res.proposed_count }));
        setOpen(false);
      } else {
        toast.info(tx("Nothing new to add: these are already on the sheet."));
      }
    } catch (e) {
      toast.error(plainError(e, tx("Could not add Fire Suppression results to the sheet")));
    } finally {
      setAdding(false);
    }
  }, [projectId, sheet]);

  const noScale = hasScale === false && (state === "not_started" || sm.needsScale);
  const pct = typeof status?.progress_pct === "number" ? Math.max(0, Math.min(100, status.progress_pct)) : null;
  const liveLabel = active && status?.stage_label ? status.stage_label : (LABEL[state] || state);
  const qa = liveCoverage || status?.coverage_qa || null;

  const updateCov = (patch) => {
    if (onCoverageChange) onCoverageChange({ ...coverageState, ...patch });
  };

  const card = open && pos && createPortal(
    <section
      ref={cardRef}
      className="fm-card"
      role="dialog"
      aria-label={tx("Fire Suppression (Beta)")}
      data-testid="sprinkler-model-card"
      style={{ top: pos.top, left: pos.left, width: pos.width }}
    >
      <header className="fm-head">
        <strong>{tx("Fire Suppression")}<span className="fm-beta">{tx("Beta")}</span></strong>
        <button type="button" className="fm-x" aria-label={tx("Close")} onClick={() => setOpen(false)}>
          <Icon name="close" size={14} />
        </button>
      </header>
      <p className="fm-lede">
        {tx("Finds sprinkler heads, drawn branch/main piping and NFPA 13 spacing QA on fire protection plans. Everything lands as Suggested until you Keep it.")}
      </p>

      {sm.locked ? (
        <PaidFeatureLocked
          feature="hosted_models"
          detail={sm.locked}
          compact
          from="sprinkler_model"
          resume={{ label: tx("Run Fire Suppression now"), event: "otp:open-sprinkler-model", detail: { projectId, sheetId: sheet } }}
        />
      ) : (
        <>
          {status || error ? (
            <div className={`fm-status${bad ? " is-bad" : done ? " is-done" : ""}`} role="status" aria-live="polite">
              <div className="fm-line">
                <span className="fm-state">{error ? tx("Could not check the sheet") : liveLabel}</span>
                {active && pct != null && <span className="fm-time">{pct}%</span>}
                {elapsed != null && active && <span className="fm-time">{clock(elapsed)}</span>}
                {done && status.head_count != null && <span className="fm-time">{status.head_count} {tx("heads")}</span>}
              </div>
              {(active || done) && (
                <div
                  className={`fm-bar${active && pct == null ? " is-running" : ""}${pct != null ? " is-det" : ""}`}
                  role="progressbar"
                  aria-label={tx("Fire suppression processing")}
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={done ? 100 : (pct ?? undefined)}
                >
                  <span style={done ? { width: "100%" } : (pct != null ? { width: `${pct}%` } : undefined)} />
                </div>
              )}
              {done && (
                <p className="fm-note" data-testid="sprinkler-summary">
                  {tx("{{heads}} sprinkler heads", { heads: status.head_count ?? 0 })}
                  {status.pipe_lf > 0 && ` · ${fmt(status.pipe_lf)} LF pipe`}
                  {status.fitting_count > 0 && ` · ${status.fitting_count} fittings`}
                  {status.model_version && <><br /><span style={{ opacity: 0.7 }}>{status.model_version}</span></>}
                </p>
              )}
              {(error || (status?.message && !active)) && <p className="fm-note">{error || status.message}</p>}
            </div>
          ) : (
            <div className="fm-status" role="status"><span className="fm-state">{tx("Checking this sheet…")}</span></div>
          )}

          <div className="fm-actions">
            {(state === "not_started" || sm.needsScale) && (
              <button
                type="button"
                className="ot-btn ot-btn-primary ot-btn-sm"
                disabled={busy || noScale}
                data-testid="sprinkler-run"
                onClick={() => run(true, { include_coverage: true, hazard_class: coverageState.hazardClass })}
              >
                {busy ? tx("Starting…") : tx("Find sprinklers (Beta)")}
              </button>
            )}
            {noScale && onSetScale && (
              <button type="button" className="ot-btn ot-btn-sm" onClick={() => { setOpen(false); onSetScale(); }}>
                {tx("Set scale")}
              </button>
            )}
            {done && (
              <button type="button" className="ot-btn ot-btn-primary ot-btn-sm" disabled={adding} onClick={addToSheet} data-testid="sprinkler-add">
                {adding ? tx("Adding to the sheet…") : tx("Add to sheet")}
              </button>
            )}
            {bad && (
              <button type="button" className="ot-btn ot-btn-sm" disabled={busy} onClick={() => run(true, { include_coverage: true, hazard_class: coverageState.hazardClass })}>
                {busy ? tx("Trying…") : tx("Retry")}
              </button>
            )}
            {state === "disabled" && <AddFeatureAction feature="hosted_models" className="ot-btn ot-btn-sm" />}
          </div>
        </>
      )}

      {/* Toggleable Sprinkler Head Coverage Add-On (works both from hosted model results AND live canvas sprinkler counts) */}
      <div
        data-testid="sprinkler-coverage-addon"
        style={{
          marginTop: 12,
          paddingTop: 10,
          borderTop: "1px solid var(--ink-faint)",
          display: "flex",
          flexDirection: "column",
          gap: 8,
        }}
      >
        <label style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, cursor: "pointer", fontWeight: 600, fontSize: "var(--fs-s)" }}>
          <span>{tx("Sprinkler head coverage (NFPA 13)")}</span>
          <input
            type="checkbox"
            data-testid="sprinkler-coverage-toggle"
            checked={!!coverageState.enabled}
            onChange={(e) => updateCov({ enabled: e.target.checked })}
          />
        </label>

        {coverageState.enabled && (
          <div style={{ display: "flex", flexDirection: "column", gap: 7, fontSize: "var(--fs-xs)" }}>
            <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
              <label style={{ flex: 1, display: "flex", flexDirection: "column", gap: 2 }}>
                <span style={{ color: "var(--ink-muted)" }}>{tx("Hazard class")}</span>
                <select
                  data-testid="sprinkler-coverage-hazard"
                  value={normalizeHazardClass(coverageState.hazardClass)}
                  onChange={(e) => updateCov({ hazardClass: e.target.value, userPickedHazard: true })}
                  style={{ padding: "4px 6px", fontSize: "var(--fs-xs)" }}
                >
                  {Object.values(HAZARD_CLASSES).map((hc) => (
                    <option key={hc.id} value={hc.id}>
                      {`${hc.label} (${hc.maxAreaSf} SF / ${hc.maxSpacingFt}' max)`}
                    </option>
                  ))}
                </select>
              </label>
              <label style={{ flex: 1, display: "flex", flexDirection: "column", gap: 2 }}>
                <span style={{ color: "var(--ink-muted)" }}>{tx("Overlay")}</span>
                <select
                  data-testid="sprinkler-coverage-mode"
                  value={coverageState.mode || "both"}
                  onChange={(e) => updateCov({ mode: e.target.value })}
                  style={{ padding: "4px 6px", fontSize: "var(--fs-xs)" }}
                >
                  {COVERAGE_MODES.map((m) => (
                    <option key={m.id} value={m.id}>{m.label}</option>
                  ))}
                </select>
              </label>
            </div>

            <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer", color: "var(--ink-muted)" }}>
              <input
                type="checkbox"
                checked={coverageState.showLabels !== false}
                onChange={(e) => updateCov({ showLabels: e.target.checked })}
              />
              <span>{tx("Show SF & <6' spacing labels on canvas")}</span>
            </label>

            {qa && qa.head_count > 0 ? (
              <div
                data-testid="sprinkler-coverage-stats"
                style={{
                  padding: "6px 8px",
                  borderRadius: "var(--r-1)",
                  background: "var(--paper-warm, rgba(0,0,0,0.03))",
                  border: "1px solid var(--ink-faint)",
                  lineHeight: 1.45,
                }}
              >
                <div>
                  <strong>{fmt(qa.coverage_sf?.total_protected_sf)} SF</strong>{" "}
                  {tx("protected across {{n}} heads (median {{med}} SF/head)", {
                    n: qa.head_count,
                    med: qa.coverage_sf?.median_per_head_sf ?? 0,
                  })}
                </div>
                <div style={{ color: "var(--ink-muted)" }}>
                  {tx("Spacing: median {{med}}' · min {{min}}' · max {{max}}'", {
                    med: qa.nn_spacing_ft?.median ?? 0,
                    min: qa.nn_spacing_ft?.min ?? 0,
                    max: qa.nn_spacing_ft?.max ?? 0,
                  })}
                </div>
                {(qa.cold_soldering_lt_6ft > 0 || qa.over_spaced_count > 0 || qa.over_area_count > 0) && (
                  <div style={{ marginTop: 3, color: "#b91c1c", fontWeight: 600 }}>
                    {qa.cold_soldering_lt_6ft > 0 && `${qa.cold_soldering_lt_6ft} cold-soldering (<6') `}
                    {qa.over_spaced_count > 0 && `· ${qa.over_spaced_count} over-spaced `}
                    {qa.over_area_count > 0 && `· ${qa.over_area_count} over-area`}
                  </div>
                )}
              </div>
            ) : (
              <p className="fm-note" style={{ margin: 0 }}>
                {tx("Run Fire Suppression or place sprinkler head counts on a scaled sheet to view NFPA 13 coverage.")}
              </p>
            )}
          </div>
        )}
      </div>
    </section>,
    document.body,
  );

  // Stay unobtrusive when idle; show a pill on the top bar while running, open, or when coverage overlay is active
  if (!open && !active && !coverageState.enabled) return card || null;
  return (
    <>
      <button
        ref={btnRef}
        type="button"
        className={`fm-trigger${active ? " is-running" : ""}${done || coverageState.enabled ? " is-done" : ""}`}
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        aria-haspopup="dialog"
        data-testid="sprinkler-model-trigger"
        title={coverageState.enabled ? tx("Fire Suppression · Coverage ON") : tx("Fire Suppression (Beta)")}
      >
        {active && <span className="fm-dot" aria-hidden="true" />}
        <span>{coverageState.enabled ? tx("Coverage ON") : tx("Fire Suppression")}</span>
        {active && pct != null && <span className="fm-trigger-time">{pct}%</span>}
        {active && pct == null && elapsed != null && <span className="fm-trigger-time">{clock(elapsed)}</span>}
      </button>
      {card}
    </>
  );
}
