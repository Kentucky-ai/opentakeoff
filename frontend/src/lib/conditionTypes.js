// The finish-type list a condition's Type picker offers, by suite. With the Flooring suite on the
// picker is exactly the flooring list (suites/flooring/lib/laborClasses.js FLOORING_TYPES); with it
// off a company that is not a flooring contractor sees only the trade-neutral choices. The values
// are the backend FlooringType enum's own generic members, so a pick always saves: whether a
// condition measures area, linear or count is its own field, not a finish type.
export const GENERIC_CONDITION_TYPES = ["unknown", "other"];

// `full` is the flooring list a picker already had. `current` keeps a condition that was typed while
// the suite was on showing its real type instead of a misleading "unknown".
export function conditionTypeList(flooringOn, full, current) {
  if (flooringOn) return full;
  return current && !GENERIC_CONDITION_TYPES.includes(current) ? [...GENERIC_CONDITION_TYPES, current] : GENERIC_CONDITION_TYPES;
}
