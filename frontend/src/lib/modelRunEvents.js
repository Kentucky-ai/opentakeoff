// The app's one set of model runs (lib/modelRuns.js) on lib/track.js: every surface that starts, observes or ends a model run
// reports here, so each run sends model_run_started once and ends in exactly one model_run_finished / model_run_failed.
import { track } from "./track.js";
import { createModelRuns, reasonOf } from "./modelRuns.js";

export const modelRuns = createModelRuns({ track });
export { reasonOf };

try {
  // the app closing with a run open: it ends now as app_closed (the server may still finish it; no run stays open)
  window.addEventListener("pagehide", () => modelRuns.closeAll("app_closed"));
} catch { /* no window (tests) */ }

/** A model added in the Marketplace: model_added once per model per app run. */
export const noteModelAdded = (model) => modelRuns.added(model);
