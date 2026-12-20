// A click guard for a control that can arrive under a resting pointer: the Schedules pane's "Add N to conditions?" pill.
// After Yes the pane scrolls the next schedule up and its pill appears where the last Yes was, so a quick second click
// (live test 2026-12-15) added a schedule the estimator never read. A pointer click on a control that appeared or moved
// within SETTLE_MS is ignored; a keyboard activation (event.detail === 0) always goes through — focus is deliberate.
export const SETTLE_MS = 400;

export function settleGuard(now = () => Date.now(), settleMs = SETTLE_MS) {
  let movedAt = now();
  return {
    // the control appeared, or something scrolled it (call on mount and on every scroll that can move it)
    moved() { movedAt = now(); },
    // true when this click is one the person aimed at the control where it now is
    allows(event) {
      if (event && event.detail === 0) return true;
      return now() - movedAt >= settleMs;
    },
  };
}
