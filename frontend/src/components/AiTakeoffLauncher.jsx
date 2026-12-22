// The AI takeoff launcher on the canvas (UI rewrite 2026-10-30, audit #19 / #21): choose the trade and the sheets
// (this sheet / pick sheets / all, with counts), see what the run will cover before it starts (the codes in scope from
// the schedules and legends, each sheet's scale), then run it — the same server takeoff the assistant runs, started
// from here with no chat message (backend/ai_takeoff_api.py). While it works it shows plain stages and
// a state per sheet ("A101 measured · A102 queued"), says "Reconnecting…" when it loses the server, and tells the
// person when it finishes (a toast here, the bell where the workspace has one). The result is a card
// (assistant/RunResultCard.jsx), not prose.
//
// The chat opens it prefilled (lib/assistantRun.js openLauncher → "otp:ai-takeoff-open"); a canvas link carries the
// same request (?ai_takeoff=1&ai_trade=…&ai_sheets=…&ai_start=1, or the bell's ?ai_run=<id>).
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useLocation } from "react-router";
import { assistantApi } from "./assistant/assistantApi.js";
import RunResultCard from "./assistant/RunResultCard.jsx";
import PaidFeatureLocked, { paidFeatureOf } from "./PaidFeatureLocked.jsx";
import { finishNote, launchScope, launcherRequest, plainError, runProgress, sheetName, STAGE_MARK } from "../lib/assistantRun.js";
import { toast } from "../lib/toast.js";
import { api } from "../api.js";
import { useBilling } from "../lib/billing.js";
import { freeLeftLine, freeModelSheets, modelRunWords, sheetRunWords } from "../lib/takeoffPrice.js";
import { ensureAddedModelsFresh, refreshAddedModels, useAddedModels } from "../hooks/useKentuckyExtensions.js";
import { modelRuns } from "../lib/modelRunEvents.js";
import { canvasScales, pushCanvasScales } from "../lib/assistantContext.js";
import { useAuth } from "../auth.jsx";
import { ScanStar } from "../brand/marks.jsx";
import { Icon } from "../brand/icons.jsx";
import "./assistant/assistant.css";
import "./aiTakeoffLauncher.css";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

const POLL_MS = 1500;
const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
const same = (a, b) => String(a || "").replace(/#1$/, "") === String(b || "").replace(/#1$/, "");
const DRAWING_MODEL_LIST = [
  { id: "floors", beta: true },
  { id: "hvac", beta: true },
  { id: "sprinklers", beta: true },
  { id: "walls" },
  { id: "doors" },
  { id: "windows" },
];
const modelLabel = (id) => ({ floors: tx("Floors & Rooms"), hvac: tx("HVAC"), sprinklers: tx("Fire Suppression"), walls: tx("Walls"), doors: tx("Doors"), windows: tx("Windows") }[id]);
const modelReviewLabel = (id, n) => ({
  doors: tx("Review doors ({{n}} left)", { n }),
  walls: tx("Review walls ({{n}} left)", { n }),
  windows: tx("Review windows ({{n}} left)", { n }),
  floors: tx("Review floors ({{n}} left)", { n }),
}[id]);

// `dock` (owner 2026-12-21): the button sits in the canvas's bottom tool dock, in place of "Run models" (this card already
// lists the drawing models), so the card opens above it.
export default function AiTakeoffLauncher({ projectId, sheetId = "", readOnly = false, reviews = {}, onReview, dock = false }) {
  const loc = useLocation();
  const { user } = useAuth();
  const added = useAddedModels();
  const billing = useBilling();
  const freeLine = freeLeftLine(freeModelSheets(billing));
  const [checkingModels, setCheckingModels] = useState(false);
  const [ranModels, setRanModels] = useState(null);
  const who = user?.name || "";
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState(null);
  const [scope, setScope] = useState(null);            // GET /ai-takeoff/scope
  const [scopeErr, setScopeErr] = useState("");
  const [trade, setTrade] = useState("");
  // The project's own trades first (scope row `mine`); the plans' other trades are one filter away, never offered
  // unasked (owner 2026-10-31: "when someone picks their trade, they shouldn't get other trades' condition suggestions").
  const [allTrades, setAllTrades] = useState(false);
  const [mode, setMode] = useState("sheet");
  const [picked, setPicked] = useState([]);
  const [preview, setPreview] = useState(null);
  const [run, setRun] = useState(null);                // the run on screen (live or finished)
  const [starting, setStarting] = useState(false);
  const [locked, setLocked] = useState(null);          // 402 paid_feature_locked: AI takeoff on Kentucky AI's hosted models
  const [reconnecting, setReconnecting] = useState(false);
  const [view, setView] = useState("setup");          // setup | run
  const [now, setNow] = useState(() => Date.now());
  const btnRef = useRef(null);
  const cardRef = useRef(null);
  const watched = useRef(new Set());                   // runs this tab watched running: their finish is announced
  const pendingStart = useRef(null);

  // ── scope: the trades this plan set has sheets for ──────────────────────
  const loadScope = useCallback(() => {
    setScopeErr("");
    return assistantApi.aiTakeoffScope(projectId).then((s) => { setScope(s); return s; })
      .catch((e) => { if (paidFeatureOf(e)) setLocked(paidFeatureOf(e)); else setScopeErr(plainError(e, tx("Couldn't read the plan set."))); return null; });
  }, [projectId]);
  useEffect(() => { setScope(null); setRun(null); setView("setup"); setTrade(""); setPicked([]); setAllTrades(false); }, [projectId]);
  useEffect(() => { if (open) ensureAddedModelsFresh(); }, [open]);
  useEffect(() => { if (open && !scope) loadScope(); }, [open, scope, loadScope]);
  const ranKey = `${projectId}|${sheetId}`;
  useEffect(() => {
    if (!open || !projectId || !sheetId) return undefined;
    let live = true;
    const look = { floors: added.floors && api.floorCvStatus, hvac: added.hvac && api.hvacStatus, sprinklers: added.sprinklers && api.sprinklerStatus };
    for (const [id, get] of Object.entries(look)) {
      if (!get) continue;
      get(projectId, sheetId).then((st) => {
        if (live) setRanModels((r) => ({ ...(r?.key === ranKey ? r : { key: ranKey }), [id]: st }));
      }, () => {});
    }
    return () => { live = false; };
  }, [open, projectId, sheetId, ranKey, added.floors, added.hvac, added.sprinklers]);
  const ranModelHere = (id) => (ranModels?.key === ranKey ? sheetRunWords(ranModels[id]) : "");
  const offeredModels = DRAWING_MODEL_LIST.filter(({ id }) => added[id]);
  const waitingReviews = Object.entries(reviews || {}).filter(([, n]) => n > 0);
  const waitingN = waitingReviews.reduce((a, [, n]) => a + n, 0);
  const runDrawingModel = useCallback((id) => {
    setOpen(false);
    const usd = Number(added.prices?.[id]);
    modelRuns.intend(id, { sheets: 1, price_usd: Number.isFinite(usd) ? usd : -1, free_sheet: !!freeLine });
    if (id === "floors") {
      window.dispatchEvent(new CustomEvent("otp:open-floor-model", { detail: { projectId, sheetId, autoRun: true }, cancelable: true }));
      return;
    }
    if (id === "hvac") {
      window.dispatchEvent(new CustomEvent("otp:open-hvac-model", { detail: { projectId, sheetId }, cancelable: true }));
      return;
    }
    if (id === "sprinklers") {
      window.dispatchEvent(new CustomEvent("otp:open-sprinkler-model", { detail: { projectId, sheetId }, cancelable: true }));
      return;
    }
    window.dispatchEvent(new CustomEvent("otp:open-suite", { detail: { projectId, kind: id, sheetId, autoRun: true }, cancelable: true }));
  }, [added.prices, freeLine, projectId, sheetId]);
  const listed = useMemo(() => (scope?.trades || []).filter((t) => allTrades || t.mine !== false || t.trade === trade),
    [scope, allTrades, trade]);
  const projectTrades = useMemo(() => listed.filter((t) => t.mine !== false), [listed]);
  const otherTrades = useMemo(() => listed.filter((t) => t.mine === false), [listed]);
  const hasHiddenCategory = useMemo(() => (scope?.trades || []).some((t) => t.mine === false), [scope]);
  const hiddenTrades = (scope?.trades || []).length - listed.length;
  const tradeRow = useMemo(() => (scope?.trades || []).find((t) => t.trade === trade) || null, [scope, trade]);
  useEffect(() => {
    if (!listed.length || tradeRow) return;
    // the first trade with the sheet on screen — the listed ones first, then one behind "Show all trades" (a demolition
    // sheet on screen opens on demolition, not on a trade with nothing on it) — else the first listed trade
    const here = (t) => !t.job_wide && t.sheets.some((s) => same(s.sheet_id, sheetId));
    setTrade((listed.find(here) || (scope?.trades || []).find(here) || listed[0]).trade);
  }, [listed, tradeRow, sheetId, scope]);
  const chosen = launchScope(tradeRow, mode, { screenSheet: sheetId, picked, max: scope?.max_sheets || 12 });
  useEffect(() => { if (tradeRow && chosen.mode !== mode) setMode(chosen.mode); }, [tradeRow, chosen.mode, mode]);

  // what the run will cover, before it starts
  const sheetKey = chosen.sheets.map((s) => s.sheet_id).join(",");
  useEffect(() => {
    setPreview(null);
    if (!open || !tradeRow || !sheetKey || view !== "setup") return undefined;
    let live = true;
    assistantApi.aiTakeoffPreview(projectId, tradeRow.trade, sheetKey.split(","))
      .then((p) => {
        if (!live) return;
        // a scale the canvas holds (picked in the Scale menu) counts here too; the run writes it before it starts
        const held = new Set(Object.keys(canvasScales(projectId)).map((k) => k.replace(/#1$/, "")));
        setPreview(p && Array.isArray(p.sheets) ? { ...p, sheets: p.sheets.map((s) => (s.scale === "missing" && held.has(String(s.sheet_id).replace(/#1$/, "")) ? { ...s, scale: "set" } : s)) } : p);
      }).catch(() => { if (live) setPreview({ failed: true }); });
    return () => { live = false; };
  }, [open, projectId, tradeRow, sheetKey, view]);

  // ── a run: follow it until it settles ───────────────────────────────────
  const progress = runProgress(run);
  const running = !!run && !progress?.finished;
  useEffect(() => {
    if (!run || !running) return undefined;
    let live = true, timer = null, misses = 0;
    const poll = async () => {
      try {
        const r = await assistantApi.aiTakeoffRun(projectId, run.id);
        if (!live) return;
        misses = 0; setReconnecting(false); setRun(r);
        if (!runProgress(r).finished) timer = setTimeout(poll, POLL_MS);
      } catch {
        if (!live) return;
        misses += 1; setReconnecting(true);
        timer = setTimeout(poll, Math.min(15000, POLL_MS * 2 ** Math.min(misses, 4)));
      }
    };
    timer = setTimeout(poll, POLL_MS);
    return () => { live = false; clearTimeout(timer); };
  }, [projectId, run?.id, running]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!running) return undefined;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [running]);
  // finished: the canvas reloads what it wrote, and the person hears about it
  const lastState = useRef("");
  useEffect(() => {
    if (!run) return;
    const was = lastState.current;
    lastState.current = `${run.id}:${run.state}`;
    if (!progress?.finished || !watched.current.has(run.id) || was === lastState.current) return;
    watched.current.delete(run.id);
    window.dispatchEvent(new CustomEvent("otp:assistant-wrote", { detail: { projectId } }));
    const tone = run.state === "done" ? "success" : ["needs_scale", "needs_model_ok"].includes(run.state) ? "warn" : "error";
    toast[tone](finishNote(run), { key: `ai-run:${run.id}`, action: { label: tx("Show result"), onClick: () => { setView("run"); setOpen(true); } } });
  }, [run, progress?.finished, projectId]);

  // a run already going (another tab, before a reload) shows on the button; the bell's link opens its card
  useEffect(() => {
    let live = true;
    const req = launcherRequest(loc.search);
    assistantApi.aiTakeoffRuns(projectId, 5).then((runs) => {
      if (!live) return;
      const wanted = req?.runId ? runs.find((r) => r.id === req.runId) : null;
      const going = runs.find((r) => r.state === "running");
      const show = wanted || going;
      if (show) {
        setRun(show);
        if (show.state === "running") watched.current.add(show.id);
        if (wanted) { setView("run"); setOpen(true); }
      }
    }).catch(() => {});
    return () => { live = false; };
  }, [projectId]);   // eslint-disable-line react-hooks/exhaustive-deps

  const start = useCallback(async (tradeName, sheets, approve = null) => {
    if (readOnly || !tradeName || !sheets?.length) return;
    setStarting(true);
    try {
      // a scale picked in the canvas's Scale menu counts for the run even if its save has not landed yet
      await pushCanvasScales(projectId, sheets, api.confirmScale);
      const r = await assistantApi.startAiTakeoff(projectId, tradeName, sheets, approve);
      watched.current.add(r.id);
      lastState.current = "";
      setRun(r); setView("run"); setReconnecting(false);
      if (tradeName === "floors") window.dispatchEvent(new CustomEvent("otp:floor-preview", { detail: { projectId } }));
      setLocked(null);
      if (r.joined) toast.info(tx("That takeoff is already running on these sheets — following it."), { key: `ai-run:${r.id}` });
    } catch (e) {
      if (paidFeatureOf(e)) { setLocked(paidFeatureOf(e)); setView("setup"); return; }
      toast.error(tx("The takeoff didn't start: {{plainError}}", { plainError: plainError(e, tx("the server didn't answer")) }), { key: "ai-start",
        action: { label: tx("Retry"), onClick: () => start(tradeName, sheets) } });
    } finally { setStarting(false); }
  }, [projectId, readOnly]);

  const stop = async () => {
    if (!run) return;
    try { await assistantApi.stopAiTakeoff(projectId, run.id); toast.info(tx("Stopping after the current step…"), { key: `ai-run:${run.id}` }); }
    catch (e) { toast.error(tx("Couldn't stop it: {{plainError}}", { plainError: plainError(e) }), { action: { label: tx("Retry"), onClick: stop } }); }
  };

  // ── prefilled from the chat or a link ───────────────────────────────────
  const prefill = useCallback(async ({ trade: t, sheets = [], autostart = false, approve = null }) => {
    setOpen(true);
    if (running) { setView("run"); return; }
    setView("setup");
    const s = scope || await loadScope();
    const row = (s?.trades || []).find((x) => x.trade === t) || null;
    if (row) {
      setTrade(row.trade);
      const valid = sheets.filter((k) => row.sheets.some((x) => same(x.sheet_id, k)));
      if (valid.length === 1 && same(valid[0], sheetId) && !row.job_wide) setMode("sheet");
      else if (valid.length && !row.job_wide) { setMode("pick"); setPicked(valid); }
      else setMode(row.job_wide ? "all" : sheets.length ? "pick" : "sheet");
      if (autostart) {
        const sc = launchScope(row, valid.length === 1 && same(valid[0], sheetId) ? "sheet" : valid.length ? "pick" : row.job_wide ? "all" : "sheet",
          { screenSheet: sheetId, picked: valid, max: s?.max_sheets || 12 });
        if (sc.ok && !sc.fellBack) start(row.trade, sc.sheets.map((x) => x.sheet_id), approve);
      }
    } else if (t) {
      toast.warn(tx("There's no AI takeoff for that trade on these sheets yet. Choose one below."));
    }
  }, [scope, loadScope, sheetId, running, start]);
  useEffect(() => {
    const onOpen = (e) => {
      if (!e.detail || e.detail.projectId !== projectId) return;
      e.detail.handled = true;
      pendingStart.current = e.detail;
      prefill(e.detail);
    };
    window.addEventListener("otp:ai-takeoff-open", onOpen);
    return () => window.removeEventListener("otp:ai-takeoff-open", onOpen);
  }, [projectId, prefill]);
  useEffect(() => {
    const req = launcherRequest(loc.search);
    if (!req) return;
    if (!req.runId && (req.trade || req.sheets.length)) prefill(req);
    else if (!req.runId) setOpen(true);
    // handled once: a reload of the same address must not start the takeoff again
    try {
      const q = new URLSearchParams(window.location.search);
      for (const k of ["ai_takeoff", "ai_trade", "ai_sheets", "ai_start", "ai_run", "ai_ok", "ai_max"]) q.delete(k);
      window.history.replaceState(window.history.state, "", `${window.location.pathname}${q.toString() ? `?${q}` : ""}${window.location.hash}`);
    } catch { /* the address keeps its request; the run itself joins a running one */ }
  }, [loc.search]);   // eslint-disable-line react-hooks/exhaustive-deps

  // ── the card's place: under the button, inside the viewport ─────────────
  const place = useCallback(() => {
    const r = btnRef.current?.getBoundingClientRect();
    if (!r) return;
    const w = Math.min(420, window.innerWidth - 24);
    const left = Math.max(12, Math.min(r.left, window.innerWidth - w - 12));
    if (dock) setPos({ bottom: window.innerHeight - r.top + 8, left, width: w, maxHeight: Math.max(240, r.top - 24) });
    else setPos({ top: r.bottom + 8, left, width: w, maxHeight: Math.max(240, window.innerHeight - r.bottom - 24) });
  }, [dock]);
  useLayoutEffect(() => {
    if (!open) return undefined;
    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => { window.removeEventListener("resize", place); window.removeEventListener("scroll", place, true); };
  }, [open, place]);
  useEffect(() => {
    if (!open) return undefined;
    const key = (e) => { if (e.key === "Escape" && !e.defaultPrevented) { setOpen(false); btnRef.current?.focus(); } };
    const down = (e) => {
      if (cardRef.current?.contains(e.target) || btnRef.current?.contains(e.target)) return;
      if (e.target.closest?.(".ot-toaster, .ot-dialog, [role='dialog'], [data-guide-layer]")) return;   // Foreman's own card
      setOpen(false);
    };
    document.addEventListener("keydown", key);
    document.addEventListener("mousedown", down);
    return () => { document.removeEventListener("keydown", key); document.removeEventListener("mousedown", down); };
  }, [open]);
  useEffect(() => { if (open) setTimeout(() => cardRef.current?.querySelector("select, button")?.focus(), 30); }, [open]);

  const elapsed = run ? (progress?.finished ? run.elapsed_s : Math.max(run.elapsed_s || 0, (now / 1000) - (run.started_at || now / 1000))) : 0;

  const card = open && pos && createPortal(
    // Foreman's model steps still name the old "Run models" button and menu (the flow comes from the platform: run-models,
    // run-models-menu, .rm-item[data-model], run-models-price-*, run-models-badge, run-models-marketplace); the dock button and
    // this card answer to those names so he points at AI takeoff and its models instead of saying he can't find them
    <section ref={cardRef} className="ait-card" role="dialog" aria-label={tx("AI takeoff")} data-guide-yield="" data-testid="run-models-menu"
      style={{ top: pos.top, bottom: pos.bottom, left: pos.left, width: pos.width, maxHeight: pos.maxHeight }}>
      <header className="ait-head">
        <strong>{tx("AI takeoff")}</strong>
        {view === "run" && !running && <button type="button" className="as-link-btn" onClick={() => setView("setup")}>{tx("New takeoff")}</button>}
        {view === "setup" && run && <button type="button" className="as-link-btn" onClick={() => setView("run")}>{running ? tx("Show progress") : tx("Last result")}</button>}
        <button type="button" className="ot-icon-btn" aria-label={tx("Close")} onClick={() => setOpen(false)}><Icon name="close" size={14} /></button>
      </header>

      {view === "setup" && (
        <div className="ait-body">
          {sheetId && (
            <div className="ait-models" data-testid="ait-drawing-models">
              <div className="ait-section-head">
                <h4>{tx("Drawing models (this sheet)")}</h4>
                {freeLine && offeredModels.length > 0 && <span className="ait-free-pill">{freeLine}</span>}
                {added.catalogue_error && (
                  <button type="button" className="as-link-btn ait-all-trades" disabled={checkingModels}
                    onClick={() => { setCheckingModels(true); refreshAddedModels().finally(() => setCheckingModels(false)); }}>
                    {checkingModels ? tx("Checking…") : tx("Refresh models")}
                  </button>
                )}
              </div>
              {waitingReviews.length > 0 && (
                <div className="ait-reviews">
                  {waitingReviews.map(([id, n]) => (
                    <button key={`review-${id}`} type="button" className="ot-btn ot-btn-sm" data-testid={`ait-review-${id}`}
                      onClick={() => { setOpen(false); onReview?.(id); }}>
                      {modelReviewLabel(id, n)}
                    </button>
                  ))}
                </div>
              )}
              {offeredModels.length > 0 && (
                <div className="ait-model-grid">
                  {offeredModels.map(({ id, beta }) => (
                    <button key={id} type="button" className="ait-model-btn rm-item" data-testid={`ait-model-${id}`} data-model={id} data-attr={`run-model-${id}`} disabled={readOnly}
                      onClick={() => runDrawingModel(id)}>
                      <span className="ait-model-name">
                        {modelLabel(id)}
                        {beta && <span className="fm-beta">{tx("Beta")}</span>}
                      </span>
                      <span className="ait-model-meta" data-testid={`run-models-price-${id}`}>{ranModelHere(id) || modelRunWords(added.prices?.[id], freeModelSheets(billing))}</span>
                    </button>
                  ))}
                </div>
              )}
              {added.loaded && added.error && !offeredModels.length && (
                <p className="ait-muted" role="status">
                  {tx("Couldn't check your models.")}{" "}
                  <button type="button" className="as-link-btn" disabled={checkingModels}
                    onClick={() => { setCheckingModels(true); refreshAddedModels().finally(() => setCheckingModels(false)); }}>
                    {checkingModels ? tx("Checking…") : tx("Retry")}
                  </button>
                </p>
              )}
              {added.loaded && !added.error && !offeredModels.length && (
                <a href="/marketplace" className="as-link-btn" data-testid="run-models-marketplace">{tx("Add models in the Marketplace")}</a>
              )}
            </div>
          )}

          <hr className="ait-sep" />
          <div className="ait-section-head">
            <h4>{tx("Full trade takeoff")}</h4>
          </div>

          {!scope && !scopeErr && !locked && <p className="ait-muted" role="status">{tx("Reading the plan set…")}</p>}
          {!scope && locked && <PaidFeatureLocked feature={locked.feature || "hosted_models"} detail={locked} compact />}
          {scopeErr && <p className="ait-bad" role="alert">{scopeErr} <button type="button" className="as-link-btn" onClick={loadScope}>{tx("Retry")}</button></p>}
          {scope && !scope.ready && <p className="ait-muted">{scope.why}</p>}
          {scope?.ready && !scope.trades.length && <p className="ait-muted" data-testid="ait-none-why">{scope.why_none || tx("None of these sheets is a plan an AI takeoff reads yet.")}</p>}
          {scope?.ready && scope.trades.length > 0 && !listed.length && <p className="ait-muted">{tx("None of this project's trades has an AI takeoff on these sheets.")}{" "}<button type="button" className="as-link-btn" onClick={() => setAllTrades(true)}>{tx("Show all trades")}</button></p>}
          {scope?.ready && tradeRow && (
            <>
              <div className="ait-field">
                <div className="ait-field-head">
                  <label htmlFor="ait-trade-select">{tx("Trade")}</label>
                  {hiddenTrades > 0 && (
                    <button type="button" className="as-link-btn ait-all-trades" data-testid="ait-show-all-trades"
                      onClick={() => setAllTrades(true)}>
                      <Tx k={"Show all trades (<0/> more)…"} c={[hiddenTrades]} />
                    </button>
                  )}
                  {hiddenTrades === 0 && allTrades && hasHiddenCategory && (
                    <button type="button" className="as-link-btn ait-all-trades" data-testid="ait-project-trades-only"
                      onClick={() => setAllTrades(false)}>
                      {tx("Project trades only")}
                    </button>
                  )}
                </div>
                <select id="ait-trade-select" className="ot-input" value={trade} onChange={(e) => {
                  setTrade(e.target.value); setPicked([]);
                }}>
                  {allTrades && projectTrades.length > 0 && otherTrades.length > 0 ? (
                    <>
                      <optgroup label={tx("Project trades")}>
                        {projectTrades.map((t) => <option key={t.trade} value={t.trade}>{t.label} ({t.sheets.length}{" "}{tx("sheet")}{t.sheets.length === 1 ? "" : "s"})</option>)}
                      </optgroup>
                      <optgroup label={tx("Other trades")}>
                        {otherTrades.map((t) => <option key={t.trade} value={t.trade}>{t.label} ({t.sheets.length}{" "}{tx("sheet")}{t.sheets.length === 1 ? "" : "s"})</option>)}
                      </optgroup>
                    </>
                  ) : (
                    listed.map((t) => <option key={t.trade} value={t.trade}>{t.label} ({t.sheets.length}{" "}{tx("sheet")}{t.sheets.length === 1 ? "" : "s"})</option>)
                  )}
                </select>
              </div>

              <fieldset className="ait-field ait-sheets">
                <legend>{tx("Sheets")}</legend>
                {chosen.options.includes("sheet") && (
                  <label className="ait-radio">
                    <input type="radio" name="ait-scope" checked={chosen.mode === "sheet"} onChange={() => setMode("sheet")} disabled={!chosen.here} />
                    <span>{tx("This sheet")}{chosen.here ? ` (${sheetName(chosen.here)})` : " " + tx("— not one for this trade")}</span>
                  </label>
                )}
                {chosen.options.includes("pick") && (
                  <label className="ait-radio">
                    <input type="radio" name="ait-scope" checked={chosen.mode === "pick"} onChange={() => setMode("pick")} />
                    <span>{tx("Pick sheets")}{chosen.mode === "pick" ? " " + tx("({{countN}} selected)", { countN: chosen.count }) : ""}</span>
                  </label>
                )}
                <label className="ait-radio">
                  <input type="radio" name="ait-scope" checked={chosen.mode === "all"} onChange={() => setMode("all")} />
                  <span>{tradeRow.job_wide ? tx("Every sheet this trade is drawn on ({{length}})", { length: tradeRow.sheets.length }) : tx("All {{length}} {{label2}} sheet{{v1}}", { length: tradeRow.sheets.length, label2: tradeRow.label.toLowerCase(), v1: tradeRow.sheets.length === 1 ? "" : "s" })}</span>
                </label>
                {chosen.mode === "pick" && (
                  <ul className="ait-pick">
                    {tradeRow.sheets.map((s) => {
                      const on = picked.some((p) => same(p, s.sheet_id));
                      return (
                        <li key={s.sheet_id}>
                          <label><input type="checkbox" checked={on}
                            onChange={() => setPicked((p) => (on ? p.filter((x) => !same(x, s.sheet_id)) : [...p, s.sheet_id]))} />
                            <span className="ait-sheet-no">{sheetName(s)}</span><span className="ait-sheet-title">{s.title}</span></label>
                        </li>
                      );
                    })}
                  </ul>
                )}
                {tradeRow.job_wide && <small className="ait-muted">{tx("This trade's takeoff reads its schedule and finds the tags across the set, so it runs on every sheet it is drawn on.")}</small>}
                {chosen.why && <small className="ait-warn">{chosen.why}</small>}
                {chosen.over > 0 && <small className="ait-warn"><Tx k={"One run takes <0/> sheets; the other <1/> need a second run."} c={[chosen.count, chosen.over]} /></small>}
              </fieldset>

              {chosen.ok && (
                <div className="ait-preview" aria-live="polite">
                  <h4>{tx("What this run covers")}</h4>
                  {!preview && <p className="ait-muted">{tx("Checking the scope…")}</p>}
                  {preview?.failed && <p className="ait-muted">{tx("Couldn't read the scope ahead of time. The run still reads it first.")}</p>}
                  {preview && !preview.failed && (
                    <>
                      <p>{chosen.sheets.map(sheetName).join(", ")}</p>
                      {preview.codes.length > 0
                        ? <p className="ait-codes">{preview.codes.slice(0, 10).map((c) => <span key={c.code} className={`ait-code${c.used_here ? "" : " is-quiet"}`} title={c.description || undefined}>{c.code}</span>)}
                            {preview.code_count > 10 && <span className="ait-muted"> +{preview.code_count - 10}{" "}{tx("more")}</span>}
                            <small className="ait-muted">{" "}{tx("from the schedules, legends and specs")}</small></p>
                        : <p className="ait-muted"><Tx k={"The documents name no <0/> codes, so items keep the takeoff tool's own conditions or become questions for you."} c={[tradeRow.label.toLowerCase()]} /></p>}
                      {preview.needs_scale && preview.sheets.some((s) => s.scale === "missing") && (
                        <p className="ait-warn">{preview.sheets.filter((s) => s.scale === "missing").map((s) => s.label).join(", ")}{" "}{tx("has no scale yet. The run stops there and offers the printed scale; nothing is guessed.")}</p>
                      )}
                      <p className="ait-muted"><Tx k={"Everything it finds is <0>suggested</0>: nothing reaches the estimate until you keep it."} c={[<b />]} /></p>
                    </>
                  )}
                </div>
              )}

              {locked && <PaidFeatureLocked feature="hosted_models" detail={locked} compact onClose={() => setLocked(null)} />}
              {/* no floor model step: it is not hooked up yet (2026-12-05); the floor takeoff below runs without it */}

              <div className="ait-actions">
                <button type="button" className="ot-btn ot-btn-primary" disabled={!chosen.ok || starting || running || readOnly}
                  title={readOnly ? tx("This seat can't run AI takeoff") : running ? tx("A takeoff is already running") : undefined}
                  onClick={() => start(tradeRow.trade, chosen.sheets.map((s) => s.sheet_id))}>
                  {starting ? tx("Starting…") : chosen.count ? tx("Take off {{label2}} on {{countN}} sheet{{v1}}", { label2: tradeRow.label.toLowerCase(), countN: chosen.count, v1: chosen.count === 1 ? "" : "s" })
                    : tx("Take off {{label2}}", { label2: tradeRow.label.toLowerCase() })}
                </button>
              </div>
            </>
          )}
        </div>
      )}

      {view === "run" && run && (
        <div className="ait-body">
          <div className={`ait-progress ait-progress-${progress.tone}`}>
            <div className="ait-progress-head" role="status" aria-live="polite">
              {running ? <ScanStar size={14} working /> : <span aria-hidden="true">{progress.tone === "ok" ? "✓" : "!"}</span>}
              <strong>{reconnecting ? tx("Reconnecting…") : `${run.label}: ${progress.title}`}</strong>
              <span className="ait-time">{clock(elapsed || 0)}</span>
            </div>
            {reconnecting && <p className="ait-warn">{tx("Lost the connection to the server. This reconnects by itself and then shows what the takeoff did; nothing you kept is affected.")}</p>}
            <p className="ait-sheetline" aria-label={tx("Sheets")}>{progress.line}</p>
            {progress.waited_s > 0 && running && <p className="ait-muted"><Tx k={"The drawings are still being read (<0/> so far)."} c={[clock(progress.waited_s)]} /></p>}
            {/* every step while it runs; once it finished cleanly the card below says what it did */}
            {!(progress.finished && (progress.tone === "ok" || run.state === "needs_model_ok")) && <ol className="ait-stages">
              {progress.stages.map((s) => (
                <li key={s.name} data-state={s.state}>
                  <span className="ait-mark" aria-hidden="true">{s.state === "active" ? <ScanStar size={11} working /> : STAGE_MARK[s.state]}</span>
                  <span>{s.label}</span><span className="ot-sr"> — {s.word}</span>
                </li>
              ))}
            </ol>}
            {running && <div className="ait-actions"><button type="button" className="ot-btn ot-btn-sm" onClick={stop}>{tx("Stop")}</button>
              <small className="ait-muted">{tx("You can close this and keep working; it tells you when it's done.")}</small></div>}
          </div>
          {progress.finished && run.result && (
            <RunResultCard card={{ ...run.result, elapsed_s: run.elapsed_s }} projectId={projectId} runId={run.id} who={who}
              onRunAgain={(t, sheets, approve) => start(t, sheets, approve)} />
          )}
          {progress.finished && !run.result && (
            <p className="ait-muted">{finishNote(run)} <button type="button" className="as-link-btn" onClick={() => start(run.trade, run.sheets.map((s) => s.sheet_id))}>{tx("Run it again")}</button></p>
          )}
        </div>
      )}
    </section>,
    document.body,
  );

  // A standing toolbar button, filled in the primary colour while idle (owner 2026-12-18: "we just need the AI takeoff
  // button more apparent on the UI"); More tools → AI takeoff and the assistant still open the same card.
  const idle = !open && !running && !(run && run.state === "done");
  return (
    <>
      <button ref={btnRef} type="button" data-tour={dock ? "run-models" : "ai-takeoff"} className={`ait-trigger${dock ? " ait-dock" : ""}${idle ? " is-idle" : ""}${running ? " is-running" : ""}${run && !running && run.state === "done" ? " is-done" : ""}`}
        aria-expanded={open} aria-haspopup="dialog" onClick={() => { setOpen((o) => !o); if (run && !open) setView(running ? "run" : view); }}
        title={running ? tx("AI takeoff: {{title}}", { title: progress.title }) : tx("AI takeoff: choose a trade and sheets, see the scope, run it")} data-testid="ai-takeoff">
        {running ? <ScanStar size={dock ? 16 : 13} working /> : <ScanStar size={dock ? 16 : 13} />}
        <span>{tx("AI takeoff")}</span>
        {running && <span className="ait-trigger-time">{reconnecting ? tx("Reconnecting…") : clock(elapsed || 0)}</span>}
        {/* a model review still waiting (the count "Run models" showed); the card's Review buttons reopen it */}
        {!running && waitingN > 0 && <span className="ait-trigger-badge" data-testid="run-models-badge"
          aria-label={tx("{{n}} waiting for review", { n: waitingN })}>{waitingN}</span>}
      </button>
      {card}
    </>
  );
}
