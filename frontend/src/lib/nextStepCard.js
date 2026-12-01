// When the canvas shows its plan-reading next-step card (components/NextStepCard.jsx). Pure, so the rule is testable.
//
// The card floats bottom-centre, the same place the open More tools tray opens upward from: it drew over the tray and
// covered tiles (e2e ui-canvas-actions: "Some pages could not be read" over Approve). While the tray is open the card
// steps aside; it comes back when the tray closes, nothing dismissed.
export function showNextStepCard({ view, isVisitor = false, tool, sweepResult = null, traceProposal = null, sheets = 0, indexStatus = null,
  dismissed = false, booted = false, shapes = 0, readySeen = false, trayOpen = false, reviewOpen = false } = {}) {
  if (view !== "canvas" || isVisitor || tool !== "select" || sweepResult || traceProposal || !sheets || !indexStatus || dismissed || !booted) return false;
  if (trayOpen || reviewOpen) return false;   // never over the tray or an open double-count / QA review
  return !!(indexStatus.busy || !indexStatus.ready || (!shapes && !readySeen));
}

// The locked card (no Plan Indexer) said the same thing on every canvas open once closed (decision f, flooring trade
// check 2026-11-21): a closed one stays closed for this project and these files, in this browser. Storage can be
// missing or throw (a private window, blocked site data): then it only stays closed for this visit, as before.
const LOCKED_KEY = (projectId) => `otp:locked-index-card:${projectId}`;
// Closed once, it stays closed on every project in this browser (test 2026-11-21: the same "Add Plan Indexer" card came
// back on each new project for a free user who only measures). The add-on stays one click away wherever an action needs it.
const LOCKED_ANY = "otp:locked-index-card:any";
export function lockedCardClosed(projectId, sourceKey, store = globalThis.localStorage) {
  try { return !!projectId && (store?.getItem(LOCKED_ANY) === "1" || store?.getItem(LOCKED_KEY(projectId)) === String(sourceKey)); } catch { return false; }
}
export function closeLockedCard(projectId, sourceKey, store = globalThis.localStorage) {
  try { if (projectId) store?.setItem(LOCKED_KEY(projectId), String(sourceKey)); } catch { /* this visit only */ }
}
/** The person closed the card themselves (its × or Close): remembered for every project in this browser. */
export function dismissLockedCardEverywhere(store = globalThis.localStorage) {
  try { store?.setItem(LOCKED_ANY, "1"); } catch { /* this visit only */ }
}
