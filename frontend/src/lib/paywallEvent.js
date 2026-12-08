// Funnel event paywall_shown {feature}: a paid-feature lock or upsell card was shown. Reported once per feature per session
// (page load); the app's own event path (backend/app_events.py) sends it to the platform, desktop only and only while the
// person leaves "What OpenTakeoff sends" on. Never throws: counting must not get in the way of the screen.
import { useEffect } from "react";
import { api } from "../api.js";

const FEATURE_OF = { plan_indexer: "indexer", indexer: "indexer", hosted_models: "model", models: "model", assistant: "assistant" };
const reported = new Set();

export function reportPaywallShown(key) {
  const feature = FEATURE_OF[key];
  if (!feature || reported.has(feature)) return;
  reported.add(feature);
  try { Promise.resolve(api.appEventPaywallShown(feature)).catch(() => {}); } catch { /* counting only */ }
}

/** Call from a lock / upsell card: it reports when `on` (the card is really on screen). */
export function usePaywallShown(key, on = true) {
  useEffect(() => { if (on) reportPaywallShown(key); }, [key, on]);
}
