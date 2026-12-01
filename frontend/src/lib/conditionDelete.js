// Deleting a condition removes its takeoffs with it, and undo puts back exactly what the delete removed.
//
// The confirm dialog is open for as long as the person reads it, and a teammate keeps drawing meanwhile. The canvas
// used to plan the delete from the render that OPENED the dialog: a shape a teammate drew on the condition while it
// was open was not in the plan, the stale shape list written back dropped it anyway, and undo restored only the shapes
// the plan had seen (FINAL3 run: Dana's delete removed Sam's two boxes, her undo brought back one). The plan is taken
// after the confirm, from the state as it is then.
import { tx } from "../i18n/index.js";

/** What deleting the conditions in `del` (a Set of ids) removes, from one consistent state. Pure. */
export function planConditionDelete({ conditions = [], shapes = [], markups = [], palette = [], activeCond = "" } = {}, del) {
  const doomed = new Set(shapes.filter((s) => del.has(s.condition_id)).map((s) => s.id));
  return {
    doomed,
    survivors: conditions.filter((c) => !del.has(c.id)),
    tags: conditions.filter((c) => del.has(c.id)).map((c) => c.finish_tag),
    before: { conditions, palette, active: activeCond, links: markups.filter((m) => del.has(m.condition_id)).map((m) => [m.id, m.condition_id]) },
  };
}

/**
 * Ask, then act on the state as it is AFTER the answer. `ask(state)` resolves true to go ahead (it is shown what is
 * there when it opens); `current()` reads the live state; `remove(state)` performs the delete. Resolves whether it ran.
 */
export async function deleteAfterConfirm({ ask, current, remove }) {
  if (ask && !(await ask(current()))) return false;
  remove(current());
  return true;
}

/** The condition that was in hand and has just left the list (deleted elsewhere), or null. `prev` is the list before
 *  this change; null (the first render, a load) never counts. The person's own delete moves the active condition in
 *  the same step, so it never reads as lost. Pure. */
export function activeConditionLost(prev, conditions, activeCond) {
  if (!activeCond || !Array.isArray(prev) || (conditions || []).some((c) => c.id === activeCond)) return null;
  return prev.find((c) => c.id === activeCond) || null;
}

/** The notice a lost condition left up, once that condition is back (a teammate undid the delete). `lost`: what the
 *  lost-condition effect remembered ({ id, text }); `shown`: the notice text on screen now. Returns the replacement
 *  sentence when the remembered notice is still the one showing, "" when the condition is back but the notice has
 *  already gone or changed (nothing to clear), and null while the condition is still missing. Pure. */
export function conditionBackNotice(lost, conditions, shown, by = "") {
  if (!lost?.id || !(conditions || []).some((c) => c.id === lost.id)) return null;
  if (shown !== lost.text) return "";
  const what = lost.what || "The condition";
  return by ? tx("{{by}} brought {{what}} back. Pick it again to keep drawing.", { by, what }) : tx("{{what}} is back. Pick it again to keep drawing.", { what });
}
