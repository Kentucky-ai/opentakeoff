// What the person is looking at, for the Assistant ("this sheet"). A page that
// knows more than the URL does (the takeoff canvas knows which sheet is on
// screen) publishes it here; the panel reads it when a message is sent. Tiny
// pub/sub on purpose — no React context, so publishing never re-renders a page.

let current = null;
const subs = new Set();

// Selection references only: quantities and geometry still come from backend tools.
export function canvasAssistantContext({ projectId, sheetId, sheetLabel, planView = true, selectedIds = [], shapes = [], activeConditionId = "", sequence = 0,
                                        conditions = [], calibration = "", viewport = null, runPoints = [], runMeasured = null }) {
  const selected = new Set(selectedIds);
  const selectedShapes = shapes.filter((s) => selected.has(s.id));
  const condTag = (id) => {
    const c = conditions.find((x) => x.id === id);
    return c ? String(c.finish_tag || c.tag || "").slice(0, 60) : "";
  };
  const onSheet = shapes.filter((s) => s.sheet_id === sheetId);
  return {
    projectId, sheetId, sheetLabel, planView,
    selectedShapeCount: selectedShapes.length,
    selectedShapes: selectedShapes.slice(0, 8)
      .map((s) => ({ shape_id: String(s.id).slice(0, 128), sheet_id: String(s.sheet_id || "").slice(0, 200),
                     ...(s.label ? { label: String(s.label).slice(0, 60) } : {}),
                     ...(condTag(s.condition_id) ? { condition: condTag(s.condition_id) } : {}),
                     ...(s.origin && s.origin.reviewed === false ? { pending: true } : {}) })),
    activeConditionId: String(activeConditionId).slice(0, 128),
    activeConditionTag: condTag(activeConditionId),
    sequence: Number.isSafeInteger(sequence) && sequence > 0 ? sequence : 0,
    // canvas scale state of the sheet on screen: "confirmed" | "unconfirmed" | "set" | "none"
    calibration: String(calibration || "").slice(0, 20),
    pendingOnSheet: onSheet.filter((s) => s.origin && s.origin.reviewed === false).length,
    shapesOnSheet: onSheet.length,
    // the visible part of the sheet, read when a message is sent (a getter, so panning never re-renders the panel)
    viewport: typeof viewport === "function" ? viewport : null,
    // the run the person pointed at (Point at a run): [start, end, via?] as page fractions, snapped to the line
    runPoints: Array.isArray(runPoints) ? runPoints.slice(0, 3) : [],
    // ...and the run the canvas measured between them (its pick, LF, system, size): the Assistant proposes it as is
    runMeasured: runMeasured && runMeasured.pick ? { pick: runMeasured.pick, total_lf: runMeasured.total_lf,
      system: runMeasured.system || "", size: runMeasured.size || "" } : null,
  };
}

// The visible part of the sheet on screen as page fractions [x0, y0, x1, y1] (3 places), or null when unknown.
export function viewportNorm(tf, container, img) {
  if (!tf || !container || !img || !img.w || !img.h || !tf.scale) return null;
  const w = container.clientWidth, h = container.clientHeight;
  if (!w || !h) return null;
  const clamp = (v) => Math.round(Math.min(1, Math.max(0, v)) * 1000) / 1000;
  const box = [clamp(-tf.x / tf.scale / img.w), clamp(-tf.y / tf.scale / img.h),
               clamp((w - tf.x) / tf.scale / img.w), clamp((h - tf.y) / tf.scale / img.h)];
  return box[2] > box[0] && box[3] > box[1] ? box : null;
}

// The scale state the canvas holds for one sheet, in the backend's words.
export function calibrationState(unitsPerPx, origin, regions) {
  if (regions && Object.keys(regions).length) return "set";
  if (!unitsPerPx) return "none";
  if (origin && typeof origin === "object" && "confirmed" in origin) return origin.confirmed === true ? "confirmed" : "unconfirmed";
  return "set";
}

// The schedule row/cell selected in the Schedules workspace: its own channel, because the canvas republishes the
// canvas context whenever it changes. Bounded pointers only; the assistant reads the row with query_table.
let scheduleSel = null;
export function scheduleSelection({ projectId, sheetId, tableTitle, rowKey, column } = {}) {
  const t = (v, n) => String(v || "").trim().slice(0, n);
  if (!projectId || (!t(rowKey, 60) && !t(tableTitle, 120))) return null;
  return { projectId, sheet_id: t(sheetId, 200), table_title: t(tableTitle, 120), row_key: t(rowKey, 60), column: t(column, 60) };
}
export function publishScheduleSelection(sel) {
  scheduleSel = sel || null;
  for (const fn of subs) { try { fn(current); } catch { /* a listener's fault stays its own */ } }
}
export function getScheduleSelection(projectId) {
  return scheduleSel && scheduleSel.projectId === projectId ? scheduleSel : null;
}

export function publishAssistantContext(ctx) {
  current = ctx ? { ...ctx } : null;
  for (const fn of subs) { try { fn(current); } catch { /* a listener's fault stays its own */ } }
}

export function getAssistantContext() {
  return current;
}

export function subscribeAssistantContext(fn) {
  subs.add(fn);
  return () => subs.delete(fn);
}

// Ask the canvas (if it is mounted) to open a sheet; returns true when a canvas
// for that project handled it, so the caller doesn't also navigate.
export function requestOpenSheet(projectId, sheetId) {
  const ev = new CustomEvent("otp:open-sheet", { detail: { projectId, sheetId, handled: false }, cancelable: true });
  window.dispatchEvent(ev);
  return ev.detail.handled === true;
}

// The agent worked on a sheet (opened it for the run, or proposed shapes on it): a sheet that is not open
// yet joins the FRONT of the canvas's tab bar. The canvas never switches to it by itself (live 2026-10-18,
// Office: it jumped to GI-011 mid-run); the tab is there to click (owner 2026-10-27).
export function announceAgentSheet(projectId, sheetId) {
  if (!projectId || !sheetId) return;
  window.dispatchEvent(new CustomEvent("otp:agent-sheet", { detail: { projectId, sheetId } }));
}

export function requestOpenEvidence(projectId, focus) {
  const ev = new CustomEvent('otp:open-evidence', { detail: { projectId, focus, handled: false } });
  window.dispatchEvent(ev);
  return ev.detail.handled;
}

// The scales the open canvas holds right now, by sheet key: {upp, label, confirmed}. A scale picked in the canvas's
// Scale menu lives here at once; the server copy follows on the next save, which can be late or refused (field report
// 2026-12-05: the Scale menu showed 3/32" = 1'-0" while AI takeoff said the sheet had no confirmed scale). {} with no
// canvas open.
export function canvasScales(projectId) {
  const ev = new CustomEvent("otp:canvas-scales", { detail: { projectId, scales: null } });
  window.dispatchEvent(ev);
  return ev.detail.scales || {};
}

const bareKey = (k) => String(k || "").replace(/#1$/, "");

// Before a run that needs a scale: every chosen sheet whose canvas scale a person picked (a standard scale) is written
// to the server as confirmed, so the run's scale check reads what the Scale menu shows. Returns the sheets written.
export async function pushCanvasScales(projectId, sheetIds, confirmScale) {
  const held = canvasScales(projectId);
  const byKey = new Map(Object.entries(held).map(([k, v]) => [bareKey(k), v]));
  const done = [];
  for (const sid of sheetIds || []) {
    const s = byKey.get(bareKey(sid));
    if (!s || !(s.upp > 0) || !s.label || s.confirmed === false) continue;
    try { await confirmScale(projectId, sid, s.label); done.push(sid); } catch { /* the run's own check still says so */ }
  }
  return done;
}

// "Set the scale" on a run's result: open the sheet and arm the scale tool on it (calibrate from a known length).
// Returns whether an open canvas took it.
export function requestCalibrate(projectId, sheetId) {
  const ev = new CustomEvent("otp:arm-calibrate", { detail: { projectId, sheetId, handled: false } });
  window.dispatchEvent(ev);
  return ev.detail.handled === true;
}
