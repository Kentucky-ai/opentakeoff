// A submitted/won/lost bid answers 423 { code: "bid_locked" } to an estimate edit. Ask the
// estimator once and, on yes, repeat the same call with locked_ok so the change is deliberate.
import { tx } from "../i18n/index.js";
export const LOCKED_PROMPT = tx("This bid is frozen. Change the working estimate? The saved bid keeps its current total until you choose Reprice.");

export async function withLockedConfirm(call, confirmFn) {
  try {
    return await call(false);
  } catch (e) {
    if (e?.status !== 423 || e?.detail?.code !== "bid_locked") throw e;
    if (!confirmFn(LOCKED_PROMPT)) return null;   // declined: nothing changed
    return call(true);
  }
}
