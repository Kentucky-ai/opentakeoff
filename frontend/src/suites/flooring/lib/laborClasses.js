// Labor-class subgroups per finish type — the grouped condition-type picker sets
// {flooring_type, labor_class} in ONE pick, because "it's essentially labor types":
// wall/pattern/herringbone tile, broadloom vs carpet tile, heat-weld sheet vinyl…
// each subgroup emits its own labor label in the estimate (takeoff.py
// _LABOR_CLASS_LABEL is the backend mirror — extend both together).
// "" = the type's standard install (no special label).
// thin_brick (2026-09-03) is a WALL subgroup like wall: its regions commit as wall SF and
// it books to its own labor rate; stone books to Stone Labor on every subgroup.

// Per-condition finish type (mirrors backend FlooringType). Canonical home here
// with the labor subgroups so the canvas top bar and the docked TakeoffsPanel's
// appearance editor render the SAME grouped picker (moved from TakeoffCanvas.jsx
// — the panel can't import from the canvas without a cycle).
export const FLOORING_TYPES = ["unknown", "carpet_tile", "carpet", "lvt", "vct", "sheet_vinyl", "rubber", "ceramic", "porcelain", "stone", "terrazzo", "hardwood", "epoxy", "polished_concrete", "base", "stairs", "transition", "other"];

export const LABOR_CLASSES = {
  terrazzo: [["", "system not set"], ["epoxy", "cast-in-place epoxy"], ["cementitious", "cast-in-place cementitious"], ["precast", "precast terrazzo tile"]],
  ceramic: [["", "floor tile"], ["wall", "wall tile"], ["thin_brick", "thin brick"], ["pattern", "pattern tile"], ["herringbone", "herringbone tile"]],
  porcelain: [["", "floor tile"], ["wall", "wall tile"], ["thin_brick", "thin brick"], ["pattern", "pattern tile"], ["herringbone", "herringbone tile"]],
  stone: [["", "floor tile"], ["wall", "wall tile"], ["thin_brick", "thin brick"], ["pattern", "pattern tile"], ["herringbone", "herringbone tile"]],
  lvt: [["", "standard"], ["pattern", "pattern"], ["herringbone", "herringbone"]],
  carpet_tile: [["", "carpet tile"], ["broadloom", "broadloom"]],
  // "" is NOT stretch-in (2026-09-27): a method nobody stated stays the install Decision
  // (doc_conditions.needs_for). Stretch-in is its own explicit pick — it is what fires
  // the "pad + tack strip" standing rule, so it must never be assumed.
  carpet: [["", "method not set"], ["stretch_in", "stretch-in (over pad)"], ["glue_down", "glue-down / double-glue"]],
  sheet_vinyl: [["", "standard"], ["heat_weld", "heat-weld"], ["flash_cove", "flash cove"]],
  rubber: [["", "tile"], ["sheet", "sheet"], ["stair_treads", "stair treads"]],
  // stairs drawn on the plan (lib/stairs.js): the labor structure they are priced by —
  // a carpet runner per step + per SY of runner; resilient treads / risers per step
  stairs: [["", "per step"], ["carpet_runner", "carpet runner (per step + per SY)"], ["resilient", "resilient treads / risers"]],
  // two tile-base branches, because they are different PURCHASES, not one with an
  // option: catalog pieces are bought by the LF, field-cut base is bought as field
  // tile by the SF and always gets a capping profile.
  base: [["", "cove"], ["millwork", "millwork"], ["tile", "tile base — cove/bullnose"], ["tile_field_cut", "tile base — field cut + cap"], ["integral_cove", "integral cove — welded sheet"], ["terrazzo_cove", "integral cove — terrazzo"]],
};

// options for a grouped <select>: types with subgroups render as an <optgroup>,
// the rest stay flat. Value encodes both: "flooring_type|labor_class".
export function laborClassLabel(ft, lc) {
  const g = LABOR_CLASSES[ft];
  const hit = g && g.find(([v]) => v === (lc || ""));
  return hit ? hit[1] : "";
}
