// A condition's height in feet: ONE number, whichever field a record carries it in.
//
// cond.height_ft is the field; params.height_ft is its mirror (another trade's condition keeps its height in params, where
// the build-up formulas and the parameter metadata read it). Every writer sets both together (withConditionHeight), and
// every reader asks conditionHeightFt, so the H box, the canvas, the Estimate, the commit and the exports read the same
// height (Linear tool check 2026-12-16: the parameter box wrote params.height_ft = 7 alone, both boxes showed 7 and the
// Estimate kept pricing 390.48 LF × 9).
//
// A record saved before that, where the two disagree: another trade's condition reads params.height_ft (what its H box and
// its parameter list showed, and the field its parameter list wrote last); any other condition reads height_ft (what its
// H box showed). backend/condition_height.py condition_height_ft keeps the same rule.
const given = (v) => v != null && v !== "" && typeof v !== "boolean" && Number.isFinite(Number(v));

/** The condition's height in feet, or null when it states none. */
export function conditionHeightFt(cond) {
  if (!cond || typeof cond !== "object") return null;
  const own = cond.height_ft, param = cond.params?.height_ft;
  if (cond.trade && given(param)) return Number(param);
  if (given(own)) return Number(own);
  return given(param) ? Number(param) : null;
}

/** A condition patch with its height kept in one piece: a patch that sets params.height_ft also sets height_ft, and one
 *  that sets height_ft also sets params.height_ft when the condition keeps one there (another trade's condition, or a
 *  record that already has it). A patch that changes neither is returned as it is. */
export function withConditionHeight(cond, patch) {
  if (!patch || typeof patch !== "object") return patch;
  const before = cond?.params || {};
  const pp = patch.params && typeof patch.params === "object" ? patch.params : null;
  const paramChanged = pp && Object.hasOwn(pp, "height_ft") && pp.height_ft !== before.height_ft;
  const paramDropped = pp && !Object.hasOwn(pp, "height_ft") && Object.hasOwn(before, "height_ft");
  if (Object.hasOwn(patch, "height_ft")) {
    // the height itself was set: the mirror follows it
    const v = patch.height_ft;
    const params = { ...before, ...(pp || {}) };
    if (!given(v)) { if (!Object.hasOwn(params, "height_ft")) return patch; delete params.height_ft; }
    else if (cond?.trade || Object.hasOwn(params, "height_ft")) params.height_ft = Number(v);
    else return patch;
    return { ...patch, params };
  }
  if (paramChanged) return { ...patch, height_ft: given(pp.height_ft) ? Number(pp.height_ft) : null };
  if (paramDropped) return { ...patch, height_ft: null };
  if (pp && Object.hasOwn(pp, "height_ft") && given(pp.height_ft) && Number(cond?.height_ft) !== Number(pp.height_ft) && cond?.trade) {
    // a params patch that carries a saved disagreement along: settle it on the value this condition reads
    return { ...patch, height_ft: Number(pp.height_ft) };
  }
  return patch;
}
