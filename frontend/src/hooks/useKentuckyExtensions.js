// The Kentucky AI account this app is signed in with (GET /api/ka/account) and the paid features it has added. One
// request per page load, shared by every caller; refreshKentuckyExtensions() asks again (after "Check again", a
// sign-out, or a 402 that says a feature is locked). Until the answer arrives every paid feature reads as off.
//
// The view: { loaded, signed_in, account: {email,name,company,company_id,can_add_features,owner_name,source}|null,
// features: {plan_indexer, hosted_models, mail_ingestion, teams}, error, can_add_features (the platform's
// company.can_add_paid), sign_in_url
// ("/marketplace"), add_urls: {feature: platform url} }. Signing in itself is the account's (lib/account.js startSignIn).
// plus each feature flag at the top level (view.plan_indexer, view.teams, ...) for the callers that only ask "is it on".
import { useEffect, useState } from "react";
import { api, PAID_FEATURES } from "../api.js";
import { canAddFeatures } from "../lib/kaAccess.js";
import { setPlanContentAllowed, setPlanContentLoader } from "../lib/planContentGate.js";
import { noteModelAdded } from "../lib/modelRunEvents.js";
import { DRAWING_MODELS } from "../lib/takeoffPrice.js";

const OFF_FEATURES = Object.fromEntries(PAID_FEATURES.map((f) => [f, false]));
const OFF = { loaded: false, signed_in: false, account: null, features: OFF_FEATURES, error: null, can_add_features: false, sign_in_url: "/marketplace", add_urls: {}, ...OFF_FEATURES };
let current = OFF;
let pending = null;
const listeners = new Set();

function publish(next) {
  const view = next && typeof next === "object" ? next : {};
  const features = { ...OFF_FEATURES };
  for (const f of PAID_FEATURES) features[f] = !!view.features?.[f];
  current = {
    ...OFF, ...view, loaded: true, signed_in: !!view.signed_in, account: view.account || null,
    features, can_add_features: !!view.signed_in && canAddFeatures(view),
    add_urls: view.add_urls && typeof view.add_urls === "object" ? view.add_urls : {},
    sign_in_url: typeof view.sign_in_url === "string" && view.sign_in_url.startsWith("/") && !view.sign_in_url.startsWith("//") ? view.sign_in_url : OFF.sign_in_url,
    ...features,
  };
  setPlanContentAllowed(features.plan_indexer);   // the browser-side content reads follow the same answer
  for (const l of listeners) l(current);
  return current;
}

setPlanContentLoader(() => { if (!pending) refreshKentuckyExtensions(); });

export function refreshKentuckyExtensions() {
  if (addedPending) refreshAddedModels();   // a sign-in change can change what is added
  pending = api.kaAccount().then(publish, () => publish({ error: "unreachable" }));
  return pending;
}

// A view the caller already has (POST /api/ka/sign-out answers the same shape as /api/ka/account).
export function setKentuckyExtensions(view) { return publish(view || {}); }

export function useKentuckyExtensions() {
  const [view, setView] = useState(current);
  useEffect(() => {
    listeners.add(setView);
    if (!pending) refreshKentuckyExtensions();
    else setView(current);
    return () => { listeners.delete(setView); };
  }, []);
  return view;
}

// The same shared view under the name the paid-feature UI reads it by.
export const usePaidFeatures = useKentuckyExtensions;
export const refreshPaidFeatures = refreshKentuckyExtensions;

// Which drawing models the company has ADDED in the Marketplace (GET /api/ka/added-models): {loaded, doors, walls,
// windows, floors, hvac}. Run models, the model suites and AI takeoff offer only these; a model not added is not offered at all
// (owner 2026-12-05). One request per page load (and after a sign-in change), shared; nothing added until it answers.
// `error`: the question itself failed (HTTP 500, no network) — not the same as "nothing added": the Run models menu says
// it could not check and offers a retry instead of sending the person to add models they may already have.
const NONE_ADDED = { loaded: false, error: false, catalogue_error: false, doors: false, walls: false, windows: false, floors: false, hvac: false, sprinklers: false, prices: {} };
let addedNow = NONE_ADDED;
let addedPending = null;
let addedLastRefreshMs = 0;
const addedListeners = new Set();
export function refreshAddedModels() {
  addedLastRefreshMs = Date.now();
  addedPending = api.kaAddedModels().then((r) => ({ added: r?.added || {}, prices: r?.prices || {}, catalogue_error: !!r?.catalogue_error }), () => null).then((got) => {
    if (!got) {
      // a failed check keeps what an earlier answer said (a model added a minute ago stays offered); never an answer: the error
      addedNow = addedNow.loaded && !addedNow.error ? { ...addedNow, error: true } : { ...NONE_ADDED, loaded: true, error: true };
      for (const l of addedListeners) l(addedNow);
      return addedNow;
    }
    const { added: a, prices, catalogue_error } = got;
    const prevGood = addedNow.loaded && !addedNow.error;
    // On a transient catalogue blip, preserve any model/price already confirmed earlier in this session instead of dropping Walls/Doors/Windows
    const mergedPrices = catalogue_error && prevGood
      ? { ...(addedNow.prices || {}), ...(prices && typeof prices === "object" ? prices : {}) }
      : (prices && typeof prices === "object" ? prices : {});
    const pick = (id) => (catalogue_error && prevGood ? (!!a[id] || !!addedNow[id]) : !!a[id]);
    // prices: {kind: dollars per sheet} for the models that list one (the Run models menu says it before the click)
    // analytics: a model that was not added at the previous answer and is now (never the first answer: that is only what was already there)
    if (prevGood) for (const id of DRAWING_MODELS) if (!addedNow[id] && pick(id)) noteModelAdded(id);
    addedNow = {
      loaded: true,
      error: false,
      catalogue_error,
      doors: pick("doors"),
      walls: pick("walls"),
      windows: pick("windows"),
      floors: pick("floors"),
      hvac: pick("hvac"),
      sprinklers: pick("sprinklers"),
      prices: mergedPrices,
    };
    for (const l of addedListeners) l(addedNow);
    return addedNow;
  });
  return addedPending;
}
/** Re-check /api/ka/added-models when opening the AI takeoff menu if an earlier startup call missed the catalogue or prices. */
export function ensureAddedModelsFresh() {
  const anyModel = DRAWING_MODELS.some((id) => addedNow[id]);
  const missingCatalogue = !addedNow.doors && !addedNow.walls && !addedNow.windows;
  const missingPrices = anyModel && Object.keys(addedNow.prices || {}).length === 0;
  const stale = !addedNow.loaded || addedNow.error || addedNow.catalogue_error || (anyModel && (missingCatalogue || missingPrices));
  if (stale && Date.now() - addedLastRefreshMs > 4000) return refreshAddedModels();
  return addedPending;
}
export function useAddedModels() {
  const [view, setView] = useState(addedNow);
  useEffect(() => {
    addedListeners.add(setView);
    if (!addedPending) refreshAddedModels(); else setView(addedNow);
    return () => { addedListeners.delete(setView); };
  }, []);
  return view;
}
