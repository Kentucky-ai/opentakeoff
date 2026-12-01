// Import from schedule through the open-source schedule reader (POST canvas/schedule-import, backend os_reading.py over
// frontend/src/lib/os scheduleRead.ts, which carries OpenTakeoff #529: a header glued over two columns, key cells with a
// qualifier and surface suffix, codes kept apart under the collision rule). The reply's rows are the open-source
// ScheduleRow; this maps them onto the dialog's rows and builds the plan set its "on the plans?" line reads (#527,
// lib/os/codeUse.ts). Pure: no React, no fetch, so the Node suites can import it.

// The dialog's groups (ImportSchedulePanel GROUPS); the open-source reader adds two categories of its own
const KNOWN = new Set(["floor", "base", "wall", "transition", "ceiling", "other"]);

/** An open-source ScheduleRow → the dialog's row: its category one the dialog groups (wall protection and an
 *  unassigned row go under Other, with their printed section kept), every other field as read. */
export function dialogRow(row) {
  const category = KNOWN.has(row?.category) ? row.category : "other";
  return { ...row, category, ...(category !== row?.category ? { os_category: row?.category } : {}) };
}

/** The reply's plan_set → codeUse.ts CodeUseSet: indexes keyed by sheet key. Null when the reply has none. */
export function codeUseSet(planSet) {
  if (!planSet || !Array.isArray(planSet.keys) || !Array.isArray(planSet.indexes)) return null;
  return {
    indexes: new Map(planSet.indexes.filter((ix) => ix && ix.key).map((ix) => [ix.key, ix])),
    keys: planSet.keys,
    sourceKey: planSet.sourceKey,
    ...(planSet.boxTerms ? { boxTerms: planSet.boxTerms } : {}),
  };
}

/** What the canvas does with a schedule-import reply: open the dialog with rows (and skipped codes), say a message, or
 *  go on to its own readers (a room finish schedule, a box the open-source reader found no table in, a scan). */
export function importStep(reply) {
  const route = reply?.route;
  if (route?.kind === "rows" && ((route.rows || []).length || (route.skipped || []).length)) {
    return { kind: "rows", rows: route.rows.map(dialogRow), skipped: route.skipped || [], planSet: codeUseSet(reply.plan_set) };
  }
  if (route?.kind === "message") return { kind: "fallback", message: route.text || "" };
  return { kind: "fallback", message: "" };
}
