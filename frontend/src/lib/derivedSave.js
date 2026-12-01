// Figured plans in the saved document: only what this canvas could actually figure.
//
// roll_plans / roll_seams (lib/rollgoods.js), membrane_plans (lib/membranes.js) and tile_plans (lib/tile/tileJob.js)
// are figured from every shape's ring in feet, which needs each sheet's page size. A canvas that has not looked up a
// sheet's page size yet figures short plans (or none), and omitting a key from the save deletes it — so every open
// canvas overwrote the plans with its own partial figure every few seconds (three-person run, 2026-11-01: deleted by
// one canvas, recreated by the next, updated by the third). While this canvas is still waiting on a page size the
// stored plans ride along unchanged (with none stored, its flagged partial figure); once it can figure them, its
// figure (deterministic: same shapes, specs and page sizes give the same plan on every canvas) is what a send writes,
// and an empty figure clears them. Autosave never writes them at all (lib/canvasOps.js): only a send does.
export const DERIVED_SETTINGS = ["roll_plans", "roll_seams", "membrane_plans", "tile_plans"];
const FAMILY = { roll_plans: "roll", roll_seams: "roll", membrane_plans: "membrane", tile_plans: "tile" };

/** The derived keys to save: `local` holds what this canvas figured (undefined = nothing), `server` the stored
 *  document, `ready` per family ({ roll, membrane, tile }) whether this canvas could figure it completely. */
export function carryDerived(local, server, ready) {
  const out = {};
  for (const key of DERIVED_SETTINGS) {
    // not figured completely here: the stored plan stands; with none stored, this canvas's partial figure (flagged
    // incomplete / pending, as before) is still better than nothing for a send
    const value = ready?.[FAMILY[key]] ? local?.[key] : server?.[key] ?? local?.[key];
    if (value !== undefined && value !== null) out[key] = value;
  }
  return out;
}
