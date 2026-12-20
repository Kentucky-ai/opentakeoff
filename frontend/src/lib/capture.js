// The canvas's interaction hooks (tool picks, draw/pan/zoom episodes, AI proposal outcomes). The hosted app streamed
// these to POST /api/projects/{id}/events as a usage corpus; the local app sends nothing anywhere. The few hooks that say
// what the person just did (a tool, a condition, a sheet, a scale, a finished shape, a commit) are announced in the page
// as "ot:action" window events (lib/appActivity.js), with ids and numbers only, so an onboarding guide or an e2e run can
// follow along. Nothing here may throw or affect drawing.
import { appAction } from "./appActivity.js";
import { track, trackOnce, trackOncePersistent } from "./track.js";

const noop = () => undefined;
const SAY = new Set(["tool_select", "cond_select", "scale_set", "scale_confirmed", "commit", "draw_start", "undo"]);
const pick = (o, keys) => {
  const out = {};
  for (const k of keys) if (o && (typeof o[k] === "string" || typeof o[k] === "number" || typeof o[k] === "boolean")) out[k] = o[k];
  return out;
};

// Product analytics (lib/track.js) rides the same hooks: ids, counts and enums only, never a name or a shape.
const MEASURE_TOOLS = new Set(["area", "rect", "linear", "surface", "oneclick", "trace", "deduct", "deduct-rect", "count", "sweep", "stamp", "zone", "runpoint", "runpick"]);
const toolKind = (tool) => (tool === "linear" || tool === "sweep" ? "linear" : tool === "count" || tool === "stamp" ? "count" : tool === "surface" ? "surface" : "area");
const scaleMethod = (via) => (via === "standard_select" ? "preset" : via === "calibrate" || via === "check_recalibrate" ? "calibrate"
  : via === "same_size" ? "same_size" : "detected");
const countBucket = (n) => { const v = Math.floor(Number(n)); return !Number.isFinite(v) || v < 1 ? "0" : v === 1 ? "1" : v <= 5 ? "2-5" : v <= 10 ? "6-10" : v <= 25 ? "11-25" : v <= 100 ? "26-100" : "100+"; };
// Behaviour signals (where the canvas is hard to use), counts and tool names only:
//   takeoff_undo_burst     3+ undos within 10 s (one event per burst, when it ends)        {tool, count}
//   takeoff_quick_delete   a measurement deleted within 15 s of being drawn                 {tool}
//   takeoff_tool_thrash    5+ tool switches within 20 s with no measurement finished        {tool, switches}
//   first_measurement_completed  the first finished measurement after a project opens, once per project  {tool, seconds_since_project_open}
//   takeoff_session_summary  how much was measured while a project was open (sent when it closes: leaving the canvas, another
//                          project, the app closing), only when something was measured  {measurements, tools, sheets}
//                          measurements and sheets are buckets; takeoff_tool_used stays once per tool per sheet per session
// scale_set: one event per scale the person set; a bulk set (several sheets at once) is ONE event {bulk: true, sheets}
const UNDO_BURST = { n: 3, ms: 10_000 };
const QUICK_DELETE_MS = 15_000;
const THRASH = { n: 5, ms: 20_000 };
const UNDO_KINDS = new Set(["command_undo", "vertex_backspace", "undo_last_shape", "proposal_region_pop"]);   // not redo, not a skipped undo
const RECENT_MAX = 200;

/** One canvas's hooks. `deps` replaces the clock, the timer and the analytics calls (tests); the app uses the defaults. */
export function createCapture(deps = {}) {
  const now = deps.now || (() => Date.now());
  const later = deps.setTimeout || ((fn, ms) => setTimeout(fn, ms));
  const sink = { track, trackOnce, trackOncePersistent, ...(deps.sink || {}) };
  const here = { tool: "", sheet: "", project: "", createdAt: 0, openedAt: 0 };
  const undo = { start: 0, count: 0, tool: "" };
  const recent = new Map();          // gid -> {at, tool}: measurements drawn in the last moments (local keys only, never sent)
  let switches = [];                 // tool switches since the last finished measurement
  const session = { n: 0, tools: new Set(), sheets: new Set() };   // this project's measurements since it opened (local keys only)

  // One coarse event per completed canvas draw. Click counts describe the
  // interaction (including corrections), not the geometry of a saved polygon.
  let draw = null;
  const drawTools = new Set(["area", "rect", "linear", "surface", "deduct", "deduct-rect"]);
  function reportDraw(data) {
    const d = draw;
    draw = null;
    if (!d || d.tool !== here.tool || data?.cancelled) return;
    const px = d.max;
    sink.track("canvas_draw_completed", {
      tool: d.tool, corners: countBucket(data?.vertex_count), guided: countBucket(d.guided),
      forced: countBucket(d.forced), vector_snaps: countBucket(d.vector), limited: countBucket(d.limited),
      max_auto_px: !d.guided ? "none" : px <= 1 ? "up_to_1" : px <= 4 ? "1_to_4" : px <= 10 ? "4_to_10" : "over_10",
    });
  }

  function summary() {
    if (!session.n) return false;
    const props = { measurements: countBucket(session.n), tools: session.tools.size, sheets: countBucket(session.sheets.size) };
    session.n = 0; session.tools.clear(); session.sheets.clear();
    sink.track("takeoff_session_summary", props);
    return true;
  }

  function analyticsFor(type, data) {
    if (type === "tool_select" || type === "draw_start") here.tool = String(data?.tool || here.tool || "");
    if (type === "draw_start") {
      draw = drawTools.has(here.tool) ? { tool: here.tool, guided: 0, forced: 0, vector: 0, limited: 0, max: 0 } : null;
    } else if (type === "tool_select" && draw?.tool !== here.tool) draw = null;
    if (type === "scale_set") {
      const method = scaleMethod(data?.via);
      // a bulk set announces each sheet (the guide follows every one) but is one decision: one event, with how many sheets
      if (data?.bulk && !data?.bulk_first) return;
      sink.track("scale_set", { method, was_detected: method === "detected",
        ...(data?.bulk ? { bulk: true, sheets: Math.max(1, Math.round(Number(data.bulk_count) || 1)) } : {}) });
    }
    if (type === "tool_select") {
      const t = now();
      switches = [...switches.filter((at) => t - at <= THRASH.ms), t];
      if (switches.length >= THRASH.n) {
        sink.track("takeoff_tool_thrash", { tool: here.tool, switches: switches.length });
        switches = [];
      }
    }
    if (type === "undo" && UNDO_KINDS.has(data?.kind)) {
      const t = now();
      if (undo.count && t - undo.start <= UNDO_BURST.ms) { undo.count += 1; return; }
      Object.assign(undo, { start: t, count: 1, tool: here.tool });
      later(() => {
        try { if (undo.start === t && undo.count >= UNDO_BURST.n) sink.track("takeoff_undo_burst", { tool: undo.tool, count: undo.count }); }
        catch { /* never */ }
        if (undo.start === t) undo.count = 0;
      }, UNDO_BURST.ms + 1);
    }
    if (type === "shape_delete" && Array.isArray(data?.gids)) {
      const t = now();
      for (const gid of data.gids) {
        const made = gid != null && recent.get(gid);
        if (made && t - made.at <= QUICK_DELETE_MS) sink.track("takeoff_quick_delete", { tool: made.tool });
        if (gid != null) recent.delete(gid);
      }
    }
  }

  function measurementMade(data) {
    const tool = here.tool;
    if (!MEASURE_TOOLS.has(tool)) return;
    switches = [];
    if (data?.gid != null) {
      recent.set(data.gid, { at: now(), tool });
      if (recent.size > RECENT_MAX) recent.delete(recent.keys().next().value);
    }
    session.n += 1; session.tools.add(tool); session.sheets.add(here.sheet);
    sink.trackOnce(`tool:${here.project}:${here.sheet}:${tool}`, "takeoff_tool_used", { tool });
    if (here.project) {
      const secs = here.createdAt ? Math.max(0, Math.round((now() - here.createdAt) / 1000)) : -1;
      sink.trackOncePersistent(`first-measure:${here.project}`, "first_measurement_made", { tool, kind: toolKind(tool), seconds_since_project_created: secs });
      const open = here.openedAt ? Math.max(0, Math.round((now() - here.openedAt) / 1000)) : -1;
      sink.trackOncePersistent(`first-complete:${here.project}`, "first_measurement_completed", { tool, seconds_since_project_open: open });
    }
  }

  return {
    /** The open project (its id is only a local key for "once per project", never sent), when it was created, and when it opened. */
    setProject: (id, createdAt) => {
      const next = String(id || "");
      if (next !== here.project) { draw = null; try { summary(); } catch { /* never */ } here.openedAt = now(); }
      here.project = next; const t = Date.parse(createdAt || ""); here.createdAt = Number.isFinite(t) ? t : 0;
    },
    startSession: () => null,
    emit: (type, data) => {
      try { analyticsFor(type, data); } catch { /* never affects drawing */ }
      try {
        if (!SAY.has(type)) return;
        const extra = type === "commit"
          ? { conditions: Array.isArray(data?.conditions) ? data.conditions.length : Number(data?.conditions) || 0,
            shapes: Array.isArray(data?.shapes) ? data.shapes.length : Number(data?.shapes) || 0 }
          : type === "undo" ? { undo: String(data?.kind || ""), cmd_type: String(data?.cmd_type || "") }   // never `kind`: it names the event's sort
          : pick(data, ["tool", "prev", "via", "condition_id", "sheet", "label"]);
        appAction(`canvas:${type}`, extra);
      } catch { /* never affects drawing */ }
    },
    beginEpisode: noop,
    endEpisode: (kind, data) => {
      try { if (kind === "draw") reportDraw(data); } catch { /* analytics cannot affect the draw */ }
      try { if (kind === "draw" && !data?.cancelled) appAction("canvas:draw-end", pick(data, ["vertex_count", "area_sf"])); } catch { /* never */ }
      try { if (kind === "draw" && !data?.cancelled) measurementMade(data); } catch { /* never */ }
    },
    abortEpisode: (kind) => { if (kind === "draw") draw = null; },
    noteVertex: (v) => {
      if (!draw) return;
      if (Number.isFinite(v?.snap_dist_px)) draw.vector++;
      else if (Number.isFinite(v?.angle_px)) {
        if (v.forced) draw.forced++;
        else { draw.guided++; draw.max = Math.max(draw.max, v.angle_px); }
      } else if (v?.limited) draw.limited++;
    },
    noteUndo: noop,
    samplePoint: noop,
    samplingActive: () => false,
    setSheet: (key) => { if (String(key || "") !== here.sheet) draw = null; here.sheet = String(key || ""); try { appAction("canvas:sheet", { sheet: String(key || "") }); } catch { /* never */ } },
    /** "unmount" / "pagehide": the project closed, so its session summary goes now; a commit is not an end. */
    flush: (why) => { try { if (why === "unmount" || why === "pagehide") summary(); } catch { /* never */ } },
  };
}

export const capture = createCapture();
try { window.addEventListener("pagehide", () => capture.flush("pagehide")); } catch { /* no window (tests) */ }
