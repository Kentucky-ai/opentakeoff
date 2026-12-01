// Keep on a sheet whose agent-set scale nobody confirmed (beta.2, 2026-11-21: the shapes turned solid, the save then
// answered 422 "needs human confirmation" and the header said "Not saved to the estimate · Retry", which failed the same
// way). Keep is stopped up front with "Confirm this sheet's scale first" and a Confirm that confirms, then keeps.
//   unconfirmedSheets(list, scales, origins) -> the sheet keys among the shapes' sheets that need the confirm
export const CONFIRM_SCALE_FIRST = "Confirm this sheet's scale first: the agent set it and nobody has checked it.";

export function unconfirmedSheets(list, scales = {}, origins = {}) {
  const out = [];
  for (const s of list || []) {
    const k = s?.sheet_id;
    if (!k || out.includes(k)) continue;
    if (scales[k] > 0 && origins[k] && origins[k].confirmed === false) out.push(k);
  }
  return out;
}
