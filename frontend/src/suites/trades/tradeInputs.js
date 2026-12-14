// The trade card's typed inputs (bays x rows, sightline, pitch ...), one set per condition for the page. The card shows
// in the Conditions panel and in the Takeoffs panel at once: with its own state each, glazing read 4 x 2 bays and
// 220.08 SF of glass in one and 1 x 1 and 228.78 SF in the other for the same frame. Pure: no React.
const store = new Map();       // condition id -> inputs
const listeners = new Set();
const EMPTY = Object.freeze({});

export const tradeInputs = (condId) => store.get(condId) || EMPTY;
export function setTradeInput(condId, key, value) {
  store.set(condId, { ...tradeInputs(condId), [key]: value });
  for (const fn of listeners) fn();
}
export function subscribeTradeInputs(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}
/** Replace a condition's typed inputs with what the condition keeps (an undo / redo restored an earlier set). */
export function replaceTradeInputs(condId, inputs) {
  store.set(condId, { ...(inputs || {}) });
  for (const fn of listeners) fn();
}
