// The canvas's interaction hooks (tool picks, draw/pan/zoom episodes, AI proposal outcomes). The hosted app streamed
// these to POST /api/projects/{id}/events as a usage corpus; the local app sends nothing anywhere. The few hooks that say
// what the person just did (a tool, a condition, a sheet, a scale, a finished shape, a commit) are announced in the page
// as "ot:action" window events (lib/appActivity.js), with ids and numbers only, so an onboarding guide or an e2e run can
// follow along. Nothing here may throw or affect drawing.
import { appAction } from "./appActivity.js";
import { track, trackOnce, trackOncePersistent } from "./track.js";

const noop = () => undefined;
const SAY = new Set(["tool_select", "cond_select", "scale_set", "scale_confirmed", "commit", "draw_start"]);
const pick = (o, keys) => {
  const out = {};
  for (const k of keys) if (o && (typeof o[k] === "string" || typeof o[k] === "number" || typeof o[k] === "boolean")) out[k] = o[k];
  return out;
};

// Product analytics (lib/track.js) rides the same hooks: ids, counts and enums only, never a name or a shape.
const MEASURE_TOOLS = new Set(["area", "rect", "linear", "surface", "oneclick", "trace", "deduct", "deduct-rect", "count", "sweep", "stamp", "zone", "runpoint", "runpick"]);
const toolKind = (tool) => (tool === "linear" || tool === "sweep" ? "linear" : tool === "count" || tool === "stamp" ? "count" : tool === "surface" ? "surface" : "area");
const scaleMethod = (via) => (via === "standard_select" ? "preset" : via === "calibrate" || via === "check_recalibrate" ? "calibrate" : "detected");
// Behaviour signals (where the canvas is hard to use), counts and tool names only:
//   takeoff_undo_burst     3+ undos within 10 s (one event per burst, when it ends)        {tool, count}
//   takeoff_quick_delete   a measurement deleted within 15 s of being drawn                 {tool}
//   takeoff_tool_thrash    5+ tool switches within 20 s with no measurement finished        {tool, switches}
//   first_measurement_completed  the first finished measurement after a project opens, once per project  {tool, seconds_since_project_open}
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

  function analyticsFor(type, data) {
    if (type === "tool_select" || type === "draw_start") here.tool = String(data?.tool || here.tool || "");
    if (type === "scale_set") {
      const method = scaleMethod(data?.via);
      sink.track("scale_set", { method, was_detected: method === "detected" });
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
      if (next !== here.project) here.openedAt = now();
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
          : pick(data, ["tool", "prev", "via", "condition_id", "sheet", "label"]);
        appAction(`canvas:${type}`, extra);
      } catch { /* never affects drawing */ }
    },
    beginEpisode: noop,
    endEpisode: (kind, data) => {
      try { if (kind === "draw" && !data?.cancelled) appAction("canvas:draw-end", pick(data, ["vertex_count", "area_sf"])); } catch { /* never */ }
      try { if (kind === "draw" && !data?.cancelled) measurementMade(data); } catch { /* never */ }
    },
    abortEpisode: noop,
    noteVertex: noop,
    noteUndo: noop,
    samplePoint: noop,
    samplingActive: () => false,
    setSheet: (key) => { here.sheet = String(key || ""); try { appAction("canvas:sheet", { sheet: String(key || "") }); } catch { /* never */ } },
    flush: noop,
  };
}

export const capture = createCapture();
