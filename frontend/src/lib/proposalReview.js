// Review of the assistant's suggested takeoff from the chat: the canvas owns Keep (its own path — correction capture,
// room labels, autosave), so the chat asks it over one window event, 'otp:proposals'. This file is the pure half:
// listing a sheet's suggestions with their quantity and the flags a person should look at first, grouped by condition
// with per-unit subtotals, and the request helper the chat card uses. Node-tested (scripts/test_proposal_review.mjs).
//
// Bands are never scores: a suggestion is "Needs review" when its own record says why (traced off a raster image, a
// weak trace or sweep match, a match the sweep first withheld), otherwise "Suggested". Nothing reads as verified until
// a person keeps it.
export const WEAK = 0.6;

export function proposalFlags(origin = {}) {
  const flags = [];
  if (origin.raster_traced) flags.push("Traced from the image, not the drawing's lines");
  const trace = Number(origin.trace?.confidence);
  if (Number.isFinite(trace) && trace < WEAK) flags.push("Weak line trace");
  const sweep = Number(origin.sweep?.score);
  if (Number.isFinite(sweep) && sweep < WEAK) flags.push("Weak symbol match");
  if (origin.sweep?.accepted_from_withheld) flags.push("A match the count first held back");
  if (origin.flagged_for_revision) flags.push("Crosses linework the revision changed");
  if (origin.existing_check?.status === "warn") {
    const ev = origin.existing_check.evidence || {};
    const n = Number(ev.existing_notes_on_sheet) || 0;
    if (origin.existing_check.likely_existing) flags.push(`Likely existing (${origin.existing_check.likely_existing}): the existing walls on this kind of plan are drawn thick. Check before keeping.`);
    flags.push(`Renovation set: these may be existing walls. Check them before keeping.${n ? ` (${n} existing note${n === 1 ? "" : "s"} on this sheet; ${Number(ev.existing_lf_left_out) || 0} LF read as existing)` : ""}`);
  }
  return flags;
}

/** One suggestion's quantity in its natural unit: SF for areas, LF for runs, EA for counts. */
export function proposalMeasure(shape) {
  const c = shape.computed || {};
  if (shape.measure_role === "count") return { qty: 1, unit: "EA" };
  // a deduct (a hole in a pour, a column cutout) comes off its condition's area: it reads negative, so a group's total is net
  // (Pass 2 sitework, in the browser: a 191 SF footing strip's group header read 3,628 SF, the hole added to the ring)
  if (Number(c.area_sf) > 0 && shape.measure_role !== "linear") return { qty: shape.measure_role === "deduct" ? -Number(c.area_sf) : Number(c.area_sf), unit: "SF" };
  if (Number(c.perimeter_lf) > 0) return { qty: Number(c.perimeter_lf), unit: "LF" };
  return { qty: null, unit: "" };
}

// The pending proposals (origin.reviewed === false) on `sheetId` (all sheets when empty), newest condition first.
export function proposalItems(shapes, conditions, { sheetId = "", labelOf = (s) => s } = {}) {
  const cond = new Map((conditions || []).map((c) => [c.id, c]));
  const one = (k) => String(k || "").replace(/#1$/, "");
  return (shapes || []).filter((s) => s && s.origin && s.origin.reviewed === false && (!sheetId || one(s.sheet_id) === one(sheetId)))
    .map((s) => {
      const c = cond.get(s.condition_id) || {};
      const flags = proposalFlags(s.origin);
      return { id: s.id, sheet_id: s.sheet_id, sheet: labelOf(s.sheet_id) || s.sheet_id, tag: c.finish_tag || c.tag || c.name || "Unassigned",
        condition_id: s.condition_id || "", color: c.color || "",
        label: s.label || s.origin?.room_number || "", ...proposalMeasure(s), flags, band: flags.length ? "review" : "proposed" };
    });
}

// Totals per unit and per band, for the card's header ("12 proposed · 3 need review · 1,240 SF").
export function proposalSummary(items) {
  const byUnit = {};
  for (const i of items || []) if (i.unit && i.qty != null) byUnit[i.unit] = (byUnit[i.unit] || 0) + i.qty;
  const flagged = (items || []).filter((i) => i.band === "review").length;
  return { total: (items || []).length, flagged, unflagged: (items || []).length - flagged,
    byUnit: Object.fromEntries(Object.entries(byUnit).map(([u, q]) => [u, Math.round(q * 100) / 100])) };
}

// Rows grouped by condition (first appearance order), each with its own per-unit subtotal, so one header never adds
// square feet to each ("CPT-1 · 12 · 1,240 SF", "RB-1 · 3 · 310 LF") — audit #62/#65.
export function proposalGroups(items) {
  const groups = new Map();
  for (const i of items || []) {
    const k = i.condition_id || i.tag;
    let g = groups.get(k);
    if (!g) { g = { key: k, tag: i.tag, color: i.color || "", items: [], flagged: 0, qty: 0, unit: "", mixed: false }; groups.set(k, g); }
    g.items.push(i);
    if (i.band === "review") g.flagged++;
    if (i.qty != null && i.unit) {
      if (!g.unit) g.unit = i.unit;
      if (g.unit === i.unit) g.qty += i.qty; else g.mixed = true;
    }
  }
  return [...groups.values()].map((g) => ({ ...g, qty: Math.round(g.qty * 100) / 100 }));
}

// Ask the open canvas for this project: op = list | accept | reject | locate (accept = Keep, reject = Dismiss; locate
// zooms the canvas to the shapes and highlights them). Returns null when no canvas for the project is mounted (the
// card then offers to open the sheet instead).
export function requestProposals(projectId, op, { sheetId = "", ids = [] } = {}) {
  if (typeof window === "undefined") return null;
  const detail = { projectId, op, sheetId, ids, handled: false, result: null };
  window.dispatchEvent(new CustomEvent("otp:proposals", { detail }));
  return detail.handled ? detail.result : null;
}

// sheet id -> the sheet's number from a saved annotations document ("A610"), for listing suggestions with no canvas open
export function docSheetLabel(doc) {
  const by = new Map((doc?.sheets || []).filter((x) => x && x.sheet_id)
    .map((x) => [String(x.sheet_id), String(x.sheet_number || x.label || x.name || "")]));
  return (id) => by.get(String(id)) || by.get(String(id).replace(/#1$/, "")) || "";
}

// A suggested next step that keeps suggestions ("Keep the TL3 shape", "Keep these 22 suggestions", "Keep everything")
// is the person's own Keep click, so it runs the canvas's Keep instead of asking the model, which cannot keep for them
// (live 2026-11-05: the chip came back "I can't Keep it for you — that click is yours"). Returns null for any other
// text; else { ids, tag, flaggedLeft }. A named condition keeps that condition's suggestions, flagged ones included
// (the person named them); otherwise the unflagged ones, as the canvas's Keep does.
const KEEP_CHIP = /^\s*(?:yes[,.]?\s+)?(?:keep|accept)\b/i;
export function keepChipTarget(text, items) {
  const t = String(text || "");
  if (!KEEP_CHIP.test(t) || /\b(?:don'?t|not|no)\b/i.test(t)) return null;
  const list = items || [];
  const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const named = (g) => new RegExp(`(?<![\\w-])${esc(g)}(?![\\w-])`, "i").test(t);
  const tags = [...new Set(list.map((i) => i.tag).filter((g) => g && g !== "Unassigned"))].filter(named);
  // "Keep the A610 faces": a sheet the chip names narrows it to that sheet's suggestions (the person named them)
  const sheets = [...new Set(list.map((i) => i.sheet).filter((g) => g && g.length >= 2))].filter(named);
  const pick = tags.length || sheets.length;
  const chosen = pick ? list.filter((i) => (!tags.length || tags.includes(i.tag)) && (!sheets.length || sheets.includes(i.sheet)))
    : list.filter((i) => i.band !== "review");
  return { ids: chosen.map((i) => i.id), tag: [...tags, ...sheets].join(", "), flaggedLeft: pick ? 0 : list.length - chosen.length };
}

// "Keep all" away from the canvas (the Estimate tab, a run's result card): the pending suggestions, on `sheets` when
// given, that the canvas's own Keep everything keeps by default: the unflagged ones; flagged ones stay for a look.
// Same { ids, tag, flaggedLeft } shape as keepChipTarget, so both run through components/assistant/keepSuggestions.js.
export function keepAllTarget(items, sheets = []) {
  const one = (k) => String(k || "").replace(/#1$/, "");
  const on = new Set((sheets || []).map(one));
  const list = (items || []).filter((i) => !on.size || on.has(one(i.sheet_id)));
  const ids = list.filter((i) => i.band !== "review").map((i) => i.id);
  return { ids, tag: "", flaggedLeft: list.length - ids.length };
}
