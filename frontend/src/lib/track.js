// Product analytics, as the app's components see it: the only module they import for it.
//
// The analytics code itself (lib/analytics.js, lib/analyticsBoot.js) is part of the Kentucky AI build only and is not in the
// open-source app. This file reaches it the way Shell.jsx reaches Foreman: an optional glob, empty in the open-source build,
// where every function below is a harmless no-op (track sends nothing, the "once" helpers report false, flags are off).
// The glob is eager, so in the Kentucky AI build the module is loaded with the app and no call is ever made before it is
// there; the module queues what it receives until it knows whether it may send (its own consent and key rules). Outside Vite
// (the Node test scripts) import.meta.glob does not exist: the shim is then the open-source no-op, not a crash.
const MODULE = (() => { try { return Object.values(import.meta.glob("./analytics.js", { eager: true }))[0] || null; } catch { return null; } })();   // public-build: optional

const forward = (name, fallback) => (...args) => {
  try {
    const fn = MODULE?.[name];
    return typeof fn === "function" ? fn(...args) : fallback;
  } catch { return fallback; }   // analytics never breaks the app
};

/** Whether the analytics module is in this build (false in the open-source app). */
export const analyticsAvailable = !!MODULE;

/** Record one allowlisted event (ids, counts, kinds, booleans; never names or text). */
export const track = forward("track");
/** track() at most once per key per app run. Returns whether it fired. */
export const trackOnce = forward("trackOnce", false);
/** Like trackOnce, remembered across launches. */
export const trackOncePersistent = forward("trackOncePersistent", false);
/** Error tracking (an error and a few safe properties). */
export const captureException = forward("captureException");
/** The signed-in company's facts (company_id, role, card_on_file). */
export const setAccountProperties = forward("setAccountProperties");
/** What is open now (is_practice_project); null clears it. */
export const setContext = forward("setContext");
/** The page learned whether a project's plan set is indexed (a local fact; ids are never sent). */
export const noteIndexed = forward("noteIndexed");
/** Whether a project's plan set is indexed, as noted above. */
export const isIndexed = forward("isIndexed", false);
/** Experiments: false when analytics are off or absent. */
export const isFeatureEnabled = forward("isFeatureEnabled", false);
/** Run cb when feature flags load; returns an unsubscribe. */
export const onFeatureFlags = forward("onFeatureFlags", () => {});

/** A count as a coarse bucket ("1", "2-5", "6-10", "11-25", "26+"); only ever a property of track(). */
export const bucket = forward("bucket", "0");
/** A route as a template (ids replaced by :id, no query or hash); only ever a property of captureException(). */
export const cleanPath = forward("cleanPath", "");
