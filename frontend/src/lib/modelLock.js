// Which refusals of a paid call are the paid-feature lock, and which of those mean "add a card". Pure (scripts/test_model_runs.mjs);
// components/PaidFeatureLocked.jsx renders them.
import { tx } from "../i18n/index.js";

const paidFeatureOf = (error) => (error && typeof error === "object" && error.paidFeature) || null;

// The platform's refusal codes that mean "no card on file" (kentucky_ai.PaidFeatureLocked.detail reason): the answer is "Add a
// card", straight to the card form, not "Add <feature>".
export const CARD_REASONS = new Set(["payment_required", "card_required", "no_card", "payment_method_required"]);
export const needsCardFor = (detail) => !!detail && (detail.code === "card_required" || CARD_REASONS.has(String(detail.reason || ""))
  || detail.action === "add_card" || detail.action === "update_card");

// Refusal codes a model run's 403 can carry that are about paying or the model not being on the account (not the project's
// own permissions, which stay an error).
const PAID_403 = new Set(["paid_feature_locked", "payment_required", "card_required", "no_card", "spend_limit", "model_not_added", "not_added", "not_entitled", "not_allowed"]);

/** The paid-feature lock a MODEL RUN's error stands for, or null: the server's 402 paid_feature_locked, else any other 402, a 403
 *  with a paid code, or a model not added (409 not_added) — every model, not only HVAC, the same as the other paid tools. */
export function modelLockOf(error) {
  const locked = paidFeatureOf(error);
  if (locked) return locked;
  if (!error || typeof error !== "object") return null;
  const d = error.detail && typeof error.detail === "object" ? error.detail : {};
  const codeOf = String(d.reason || d.code || d.status || "");
  const message = typeof d.message === "string" ? d.message : (typeof error.detail === "string" ? error.detail : "");
  const extra = {};
  for (const k of ["action", "action_url", "title", "owner_name"]) {
    if (typeof d[k] === "string" && d[k]) extra[k] = d[k];
  }
  const base = { code: "paid_feature_locked", feature: "hosted_models", signed_in: true, message, ...(codeOf ? { reason: codeOf } : {}), ...extra };
  if (error.status === 402) return base;
  if (error.status === 403 && PAID_403.has(codeOf)) return base;
  if (error.status === 409 && (codeOf === "not_added" || d.status === "not_added")) return { ...base, title: extra.title || tx("Add this model in the Marketplace") };
  // the floor model's 404 "not on this company's Kentucky AI account" (backend floor_model.NOT_ON_ACCOUNT): the model is not added,
  // not an outage (new-user walk 2026-12-18: it read "Could not reach the floor model")
  if (error.status === 404 && (codeOf === "not_on_account" || /not on this company's Kentucky AI account/i.test(message)))
    return { ...base, reason: "not_added", title: extra.title || tx("Add this model in the Marketplace") };
  return null;
}
