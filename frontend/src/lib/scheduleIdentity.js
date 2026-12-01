// Ported from Kentucky AI research opentakeoff/web/src/lib/scheduleIdentity.js @ e019c60 (Apache-2.0, (c) Kentucky AI). Provenance: untagged.
// The column heads that print a schedule row's identity, its mark (MARK, SYMBOL, DESIGNATION, …), for every reader of
// a row's mark: the reconcile and the takeoff's plan check (schedulePlanReconcile.mjs rowIdentityTag) and BAS
// Equipment setup (basEquipmentEvidence.ts). Two lists drifted apart: Equipment setup knew MARK, TAG, ID and the
// like, never SYMBOL or DESIGNATION, so 062_ID's 95 schedule rows (all headed SYMBOL) were each "A schedule with no
// tag column found" there while the takeoff read every one.
// SHOULD THIS BE ON THE SHARED PATH? Yes: it is the vocabulary of what a row's mark is.

/** A head naming the row's mark: bare TAG is not one (often a grille's type code on a mixed sheet), nor TYPE or ITEM
 * (a fixture's type, a hardware item). TAG NAME, PLAN MARK, PLAN CODE and TYPE MARK head the marks of 42 of the
 * open sets' 237 equipment tables that had none (040_IL's fan and unit heater schedules, 008_MO's fans, louvers and
 * unit heaters, 066_MT's humidifiers and air devices, 12_MT's plumbing fixtures). EQUIPMENT # is not: 011_IL's
 * heat pump schedule prints it beside its MARK, an asset number, and two heads leave a table with no one mark. */
export const IDENTITY_HEADER_RE = /^(MARK|SYMBOL|UNIT MARK|EQUIP|DESIGNATION|UNIT NO|EQUIP NO|UNIT TAG|EQUIP\.?\s*TAG|ITEM NO|TAG\s+NAME|PLAN\s+(?:MARK|CODE)|TYPE\s+MARK)$/i;

/** A control-valve schedule's own mark, which beats the unit mark it serves (NAVFAC HHW/CHW). */
export const VALVE_MARK_HEADER_RE = /^VALVE\s*MARK$/i;
