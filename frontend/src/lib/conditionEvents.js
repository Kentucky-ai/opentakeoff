// condition_created's properties, always both (friction fix 2026-12: the event arrived without kind / via, so the funnel could not
// tell an auto-made "Area 1" from a library pick). Pure (scripts/test_friction_analytics.mjs). Never the condition's name.
export const CONDITION_KINDS = Object.freeze(["area", "linear", "count", "surface"]);
export const CONDITION_VIAS = Object.freeze(["dialog", "auto", "library", "trade", "schedule", "assistant", "other"]);

/** {kind, via}: kind one of CONDITION_KINDS (a measure such as "floor_area" is an area), via one of CONDITION_VIAS. */
export function conditionCreatedProps(measure, via) {
  const m = String(measure || "").toLowerCase();
  const kind = CONDITION_KINDS.includes(m) ? m : m.includes("linear") || m === "length" ? "linear" : m.includes("count") ? "count" : m.includes("surface") ? "surface" : "area";
  const v = String(via || "").toLowerCase();
  return { kind, via: CONDITION_VIAS.includes(v) ? v : v ? "other" : "dialog" };
}
