// From a new condition to the first measurement on the canvas: a condition made with Add condition becomes the active
// one with its drawing tool armed, and a one-time hint (once per app session) says to click on the plan. Picking a row
// in the condition list activates that condition and arms its tool the same way. Pure apart from sessionStorage, which is optional
// (scripts/test_canvas_first_measure.mjs).
import { preferredTool, toolAllowed } from "./measurePolicy.js";
import { MEASURES, normalizeMeasure } from "./conditionDefaults.js";

/** The tool a condition is drawn with: what it used this session, the role its shapes were drawn in, its policy's tool,
 *  else its measure's tool. */
export function drawToolFor(cond, sessionTool = "", recentRole = "") {
  if (!cond) return "";
  const want = preferredTool({ flooringType: cond, sessionTool, recentRole });
  if (want) return want;
  const t = MEASURES[normalizeMeasure(cond.measure_kind)]?.tool || "area";
  return toolAllowed(cond, t) ? t : "";
}

export const DRAW_HINT_KEY = "ot.canvas.drawHintShown";

function sessionStore() {
  try { return typeof sessionStorage === "undefined" ? null : sessionStorage; } catch { return null; }
}

/** Creates the once-per-session gate for the draw hint. take() is true the first time only. */
export function createDrawHint(storage = sessionStore()) {
  let shown = false;
  return {
    take() {
      if (shown) return false;
      shown = true;
      try {
        if (storage?.getItem(DRAW_HINT_KEY) === "1") return false;
        storage?.setItem(DRAW_HINT_KEY, "1");
      } catch { /* storage blocked: once per page load */ }
      return true;
    },
  };
}

export const drawHint = createDrawHint();

/** A click on a condition row (anywhere on the row, not on one of its own buttons) picks the condition. */
export function rowPick(target, row) {
  const b = target?.closest?.("button, a, input, select, textarea, [role='button']");
  return !b || b === row || !row?.contains?.(b);
}

/**
 * What a click on a condition row does: "reassign" (a takeoff is selected under Select: it moves to the condition and no
 * tool is armed), "arm" (the condition becomes active and its drawing tool is armed) or "pick" (it only becomes active: a
 * read-only seat, a shape mid-trace, or a deliberate mode such as markup or calibrate).
 */
export function rowPickAction({ tool = "select", selectedId = null, selectedCount = 0, readOnly = false, drafting = false, measureTools = [] } = {}) {
  // a selection of any size moves (tester W15: with several takeoffs selected the click armed the tool instead)
  if (tool === "select" && (selectedId || selectedCount > 0)) return "reassign";
  if (readOnly || drafting) return "pick";
  if (tool !== "select" && !measureTools.includes(tool)) return "pick";
  return "arm";
}

/** The selected takeoffs a row pick moves to `condId`: { move, proposals }. `move`: those not on it already, reviewed;
 *  `proposals`: suggestions not yet reviewed, which stay where they were proposed (a rail click never books one). */
export function rowMoveSplit(shapes = [], ids = [], condId = "") {
  const want = new Set(ids || []);
  const picked = (shapes || []).filter((s) => s && want.has(s.id) && s.condition_id !== condId);
  return { move: picked.filter((s) => s.origin?.reviewed !== false), proposals: picked.filter((s) => s.origin?.reviewed === false) };
}

/** The one-click way into measuring what a schedule's Yes left with nothing on the plans ("still to take off: …"): the
 *  first such condition, the sheet to open (the schedule's own sheet, page 1 as its bare file name) and the tool to arm.
 *  null when nothing is left or no tool draws it. (live 2026-12-14: the message named what was left and offered no way in)
 *  @param {object[]} uncounted conditions Yes made with no mark placed, in the message's order
 *  @param {(id: string) => string} sheetOf the schedule sheet a condition came from */
export function scheduleTakeOff(uncounted, sheetOf = () => "") {
  for (const c of uncounted || []) {
    const tool = drawToolFor(c);
    if (!tool) continue;
    return { id: c.id, tag: c.finish_tag || "", tool, count: tool === "count", sheet: String(sheetOf(c.id) || "").replace(/#1$/, "") };
  }
  return null;
}
