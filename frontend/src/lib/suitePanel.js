// When a model suite's panel (components/CvSuite.jsx: "Doors on A3-101", walls, windows) opens, and when its reads start.
//
// The suite turns on with the trade: picking the Doors trade, or picking a door condition in the Conditions column (the
// canvas follows the armed condition's trade). It used to open its panel over the right column at that moment and start
// the door reads ("Finding doors… step 1 of 2"), so selecting a door row ran the paid door reads by itself (QA re-check
// 2026-12-15). The suite now turns on closed: its panel opens only on a deliberate click (Run models › Doors, a takeoff's
// result, Reopen, a find on the plan), and the door reads start only once it has been opened. Pure.

/** The state a suite starts in, and returns to whenever it is turned on or off (project, kind or trade changed). */
export const SUITE_CLOSED = Object.freeze({ panel: false, opened: false });

/** The next state for `panel` (true: a deliberate open; false: closed). Closing keeps `opened`: what was read stays. */
export function suitePanelNext(state, panel) {
  const was = state || SUITE_CLOSED;
  if (panel) return was.panel && was.opened ? was : { panel: true, opened: true };
  return was.panel ? { ...was, panel: false } : was;
}

/** True when the suite may read the plans: it is on AND someone opened its panel since it was turned on. */
export function suiteReadsWanted(on, state) {
  return !!on && !!(state || SUITE_CLOSED).opened;
}
