// A condition as the canvas mints it (TakeoffCanvas mintCondition): pure, so the package it is filed in can be checked
// from what the Add condition dialog hands over (coordinator check of 16d16de23: G-1, General picked under "Another
// trade…" with the picker on Doors, was saved in "doors" — the dialog's spec carried the active package's id).
import { newConditionPackageId } from "./projectPackages.js";

/** The package a condition minted from `generic` (after conditionInput) is filed in, for a scope item `item` it adopts
 *  (a trade item with no input of its own takes the item's trade). */
export function mintPackageFor(capabilities, generic = null) {
  return (item) => newConditionPackageId(capabilities, generic || (item?.trade ? { trade: item.trade } : null));
}

/** The minted condition. `look`: { color, fill, hatch }; `flooringType`, `heightFt` and `wasteDefault` as the canvas
 *  works them out (mintFlooringType, conditionSurfaceHeight, wasteStamp); `si`: the scope item it adopts, or null. */
export function mintedCondition({ id, tag, capabilities, generic = null, si = null, look = {}, via = "", measure = "",
  kindLike = null, flooringType = "unknown", heightFt = null, wasteDefault = null } = {}) {
  return {
    id, finish_tag: tag,
    color: look.color,    // line color
    fill: look.fill,      // fill color (NO_FILL for outline-only)
    hatch: look.hatch,
    multiplier: 1,        // ×N for identical repeated units (measure one, multiply)
    // a Flooring condition created AS a count (thresholds, transition pieces) — lib/measurePolicy.js lets it count
    ...(!generic && measure === "count" ? { measure_kind: "count" } : {}),
    // where the tag came from, so its summary can say so truthfully (audit #18); absent = unknown, never guessed
    ...(via ? { created_via: via } : {}),
    flooring_type: generic || si?.trade ? "unknown" : flooringType,
    // like another condition's kind (a system's runs: lib/measurePolicy runConditionLike)
    ...(kindLike && !generic && !si?.trade ? kindLike : {}),
    ...(generic || (si?.trade ? { trade: si.trade, measure_kind: si.measure_kind || "area", params: si.measure?.params || {} } : {})),
    ...(generic?.params?.height_ft != null ? { height_ft: heightFt ?? 0 } : {}),
    substrate: "",              // subfloor under this condition → Measure.substrate on commit
    ...(si ? { scope_item_id: si.id } : {}),
    // The waste ladder (lib/waste.js): the default this condition was minted under — mine, else the company's
    ...(wasteDefault ? { waste_default: wasteDefault } : {}),
    // last, so nothing spread above (the input's own work_package_id: the dialog sent the active package's) overrides it
    work_package_id: mintPackageFor(capabilities, generic)(si),
  };
}
