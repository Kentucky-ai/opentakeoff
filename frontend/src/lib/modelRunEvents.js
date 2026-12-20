// The app's one set of model runs (lib/modelRuns.js) on lib/track.js: every surface that starts, observes or ends a model run
// reports here, so each run sends model_run_started once and ends in exactly one model_run_finished / model_run_failed.
import { track } from "./track.js";
import { createModelRuns, reasonOf } from "./modelRuns.js";

// a run that ends (floors, HVAC, walls, windows, doors) asks the platform again (fresh) for what is left of the free AI takeoffs:
// the Run models pill and menu read billing.starter.model_sheets (QA 2026-12-15: "2 left" after the server said 1 left).
// An event lib/billing.js listens for (MODEL_RUN_ENDED), not an import: billing -> account -> extensions -> here is a cycle.
export const MODEL_RUN_ENDED = "otp:model-run-ended";
const announceEnd = (model, outcome) => {
  try { window.dispatchEvent(new CustomEvent(MODEL_RUN_ENDED, { detail: { model, outcome } })); } catch { /* no window (tests) */ }
};
export const modelRuns = createModelRuns({ track, onEnd: announceEnd });
export { reasonOf };

try {
  // the app closing with a run open: it ends now as app_closed (the server may still finish it; the funnel must not hang)
  window.addEventListener("pagehide", () => modelRuns.closeAll("app_closed"));
} catch { /* no window (tests) */ }

/** A model added in the Marketplace: model_added once per model per app run. */
export const noteModelAdded = (model) => modelRuns.added(model);
