// Who may add a Kentucky AI paid feature (GET /api/ka/account). Every team member uses the features the company already
// has; only people Kentucky AI allows may ADD one. So only the "Add …" actions grey out — never the use of a feature.
// Pure: no React, no fetch, so scripts/test_ka_access.mjs runs it under Node.

export const ASK_OWNER = "Ask your company owner to add this";
// feature (GET /api/ka/account) -> its Marketplace item (pages/Marketplace.jsx ?want=)
export const MARKETPLACE_ITEM = { plan_indexer: "plan-indexer", hosted_models: "models", mail_ingestion: "mail-ingestion",
  teams: "teams", cloud_backup: "cloud-backup" };
/** The in-app Marketplace, opened at the item that turns `feature` on (it adds it on the platform, signed in). */
export function marketplacePath(feature) {
  const want = MARKETPLACE_ITEM[feature];
  return `/marketplace${want ? `?${new URLSearchParams({ want, feature })}` : ""}`;
}

/** Whether this person may add paid features. Signed out → true (the action there is "Sign in", not "Add"). */
export function canAddFeatures(view) {
  if (!view || !view.signed_in) return true;
  if (typeof view.can_add_features === "boolean") return view.can_add_features;
  if (typeof view.account?.can_add_features === "boolean") return view.account.can_add_features;
  return true;
}

/** The action that adds `feature`: sign in first (Kentucky AI's sign-in, lib/account.js startSignIn), the Marketplace at
 *  that item when allowed, or a greyed-out "ask your owner". */
export function addFeatureAction(view, feature) {
  if (!view || !view.signed_in) return { kind: "sign_in", disabled: false, href: "", title: "" };
  if (!canAddFeatures(view)) return { kind: "add", disabled: true, href: "", title: ASK_OWNER };
  return { kind: "add", disabled: false, href: marketplacePath(feature), title: "" };
}

/** In-app AI (assistant, AI reviews, AI reads) runs on Kentucky AI models only. */
export const hostedModelsReady = (view) => !!view?.features?.hosted_models;
