// A drawing model's status check that failed while only looking (the Floors & Rooms or HVAC card opening, not a run): the
// sheet reads as not run yet, with why its last run could not be looked up and that the run still works. Live test
// 2026-12-14: the Floors & Rooms card opened on a red "Could not check the sheet". Pure, for scripts/test_model_check.mjs.
import { tx } from "../i18n/index.js";

export function checkFailed(e, fallback) {
  const why = String(e?.detail?.message || (typeof e?.detail === "string" ? e.detail : "") || e?.message || "").trim();
  return { state: "not_started", check_failed: true, message: `${why || fallback} ${tx("You can still run it on this sheet.")}` };
}
