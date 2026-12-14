// A new condition's measure, unit and look (UI rewrite 2026-10-30, audit #57, #80). The Add condition dialog asks for
// the tag, the measure type (Area / Linear / Count, plus Volume for another trade) and its unit, and gives every new
// condition a high-contrast colour no other condition on the job is using yet. Lines and counts carry no hatch.
// Pure: no React, no DOM (scripts/test_condition_defaults.mjs).

// Ordered for contrast on a drawing and against the pink/red of suggested shapes: blues, greens, ambers and purples
// first; reds, pinks, greys and olive (which read as linework or as a suggestion) never come up as a default.
export const HIGH_CONTRAST = ["#2563eb", "#059669", "#d97706", "#9333ea", "#0891b2", "#ea580c", "#4f46e5", "#0d9488",
  "#65a30d", "#86198f", "#0284c7", "#b8860b", "#2f7d54", "#c96442"];

// Light area hatches that keep the plan readable underneath (no brick or plank — they read as a material).
const AREA_HATCHES = ["diag", "grid", "diag2", "cross", "horiz", "vert", "lvp", "tile24"];

export const MEASURES = {
  area: { label: "Area", unit: { imperial: "SF", metric: "m²" }, tool: "area" },
  linear: { label: "Linear", unit: { imperial: "LF", metric: "m" }, tool: "linear" },
  count: { label: "Count", unit: { imperial: "EA", metric: "EA" }, tool: "count" },
  volume: { label: "Volume", unit: { imperial: "CY", metric: "m³" }, tool: "area", note: "area × depth" },
};

// The measure types a dialog offers. "each" was a second name for count — one choice now.
export const measureChoices = (trade = "general") => (trade === "flooring" ? ["area", "linear", "count"] : ["area", "linear", "count", "volume"]);
export const normalizeMeasure = (m) => (m === "each" ? "count" : MEASURES[m] ? m : "area");
export const measureUnit = (m, units = "imperial") => MEASURES[normalizeMeasure(m)].unit[units === "metric" ? "metric" : "imperial"];

// The measure a condition's NAME points to, as a hint until the person picks one ("1- Remove Doors" under General is a
// count, not an area; "Wall base" runs linear). A name that also says a surface ("Wall tile", "Door paint") gives no
// hint: the trade's own measure stands. -> "count" | "linear" | null
const COUNT_WORDS = /\b(doors?|windows?|fixtures?|devices?|outlets?|receptacles?|switch(es)?|sinks?|toilets?|lavator(y|ies)|urinals?|faucets?|diffusers?|grilles?|registers?|sprinkler heads?|heads?|hydrants?|jacks?|luminaires?|light fixtures?|bollards?|signs?|anchors?|each|ea)\b/i;
const LINEAR_WORDS = /\b(walls?|partitions?|base|baseboards?|trim|mouldings?|moldings?|casings?|curbs?|railings?|handrails?|rails?|cove|edging|nosings?|pipes?|piping|conduits?|fenc(e|es|ing)|gutters?|linear|lf)\b/i;
const SURFACE_WORDS = /\b(paint(ing)?|tile|tiling|carpet|flooring|floors?|ceilings?|finish(es)?|coating|sealer|slab|roofing|area|sf|sq\.? ?ft|insulation|drywall|gyp(sum)?( board)?)\b/i;
export function measureFromName(name = "") {
  const s = String(name || "").replace(/[_-]+/g, " ");
  if (!s.trim() || SURFACE_WORDS.test(s)) return null;
  if (COUNT_WORDS.test(s)) return "count";
  if (LINEAR_WORDS.test(s)) return "linear";
  return null;
}

// The first high-contrast colour no condition uses yet; once all are taken, rotate by count.
export function nextColor(conditions = []) {
  const used = new Set((conditions || []).map((c) => String(c?.color || "").toLowerCase()));
  return HIGH_CONTRAST.find((c) => !used.has(c)) || HIGH_CONTRAST[(conditions || []).length % HIGH_CONTRAST.length];
}

// { color, fill, hatch } for a new condition. Lines and counts: no hatch, no fill — the line is the condition.
export function defaultAppearance(conditions = [], measure = "area", color = "") {
  const m = normalizeMeasure(measure);
  const c = color || nextColor(conditions);
  if (m === "linear" || m === "count") return { color: c, fill: c, hatch: "solid" };
  // a volume is a placed material (slab, footing, fill): it draws in the concrete stipple, never a tile or plank pattern
  // (concrete trade check 2026-11-21: a 4" slab came up as "Large tile 24×24")
  if (m === "volume") return { color: c, fill: c, hatch: "concrete" };
  const areas = (conditions || []).filter((x) => !x?.measure_kind || x.measure_kind === "area" || x.measure_kind === "volume").length;
  return { color: c, fill: c, hatch: AREA_HATCHES[areas % AREA_HATCHES.length] };
}

// ── pitch / slope (audit #80) ────────────────────────────────────────────────────────────────────────────────────────
// A pitched roof or ramp is drawn in plan; its true surface is longer by the slope factor √(1 + (rise/12)²). The
// condition carries the rise in inches per 12 of run; areas and runs drawn along the slope are multiplied by it.
export function pitchFactor(rise) {
  const r = Number(rise);
  if (!Number.isFinite(r) || r <= 0) return 1;
  return Math.sqrt(1 + (r / 12) ** 2);
}
export const pitchLabel = (rise) => (Number(rise) > 0 ? `${+Number(rise).toFixed(2)}/12` : "");

/** A condition multiplier as typed: any number above 0 is kept to 4 places (×1.5 stays ×1.5); blank, zero or nonsense is
 *  ×1 (trade check 2026-11-21: the field truncated 1.5 to 1 without a word). */
export function multiplierValue(raw) {
  const v = Number.parseFloat(String(raw ?? "").replace(",", "."));
  return Number.isFinite(v) && v > 0 ? Math.round(v * 10000) / 10000 : 1;
}
