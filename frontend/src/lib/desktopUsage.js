// "Help improve OpenTakeoff" (Settings > What OpenTakeoff sends): send an anonymous install ID with the desktop app's daily update check (backend
// desktop_usage_api.py), and the same choice covers the app's anonymous product events (backend app_events.py). Only the desktop app has this setting; a browser or hosted install reports it as not
// available and nothing is sent. The page never sees the ID, only the choice.
//
// Product analytics tied to a signed-in Kentucky AI account (the Kentucky AI build only; lib/track.js) follow the account's terms, not this
// switch: GET /api/analytics/config says how ("always": part of the Kentucky AI account terms; "ask": the EU/EEA, UK and Switzerland,
// where this switch is the person's consent; null: none, e.g. signed out or the open-source app). useAnalyticsCapture() reads it for the copy.
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { tx } from "../i18n/index.js";

export const USAGE_LABEL = tx("Help improve OpenTakeoff: send an anonymous install ID with the update check");
export const USAGE_DETAIL = tx("A random ID (not tied to you, your company or any project), the app version, your system and the update channel, once a day; and which steps of the app were used (first launch, sign-in, project created, plans indexed, first takeoff, estimate exported, assistant used), by name and day only. Nothing from your plans or projects is ever sent. Updates work the same either way.");
/** Signed in, outside the EU/EEA, UK and Switzerland: analytics are part of the account's terms (the switch does not change them). */
export const ANALYTICS_ALWAYS = tx("Product analytics: while you are signed in, OpenTakeoff sends usage analytics tied to your Kentucky AI account (which screens and tools you use, where something goes wrong) and session replays of how you use the app, to improve it and fix problems. Replays include the plan drawings and sheets on screen, so we can see how the takeoff tools are used. Everything you type is hidden and card and password fields are never recorded; customer details such as project names, clients, addresses and amounts are masked. Your files and prompts are never sent. Recordings are kept for 30 days. This is part of the Kentucky AI account terms, so the install ID switch does not turn it off. Signed out, none of it is sent.");
/** Signed in, in the EU/EEA, UK or Switzerland: the switch above is the person's consent. */
export const ANALYTICS_ASK = tx("Product analytics: in the EU/EEA, UK and Switzerland we ask first. While you are signed in and the switch above is on, OpenTakeoff also sends usage analytics tied to your Kentucky AI account (which screens and tools you use, where something goes wrong) and session replays of how you use the app, to improve it and fix problems. Replays include the plan drawings and sheets on screen, so we can see how the takeoff tools are used. Everything you type is hidden and card and password fields are never recorded; customer details are masked. Your files and prompts are never sent. Recordings are kept for 30 days. Turn the switch off and none of it is sent.");

const NOT_HERE = { loaded: false, available: false, send_install_id: false, notice_seen: false };

export function useDesktopUsage() {
  const [state, setState] = useState(NOT_HERE);
  useEffect(() => {
    let alive = true;
    api.desktopUsage().then((v) => { if (alive) setState({ ...NOT_HERE, ...v, loaded: true }); },
      () => { if (alive) setState({ ...NOT_HERE, loaded: true }); });
    return () => { alive = false; };
  }, []);
  const change = useCallback(async (body) => {
    const v = await api.setDesktopUsage(body);
    setState({ ...NOT_HERE, ...v, loaded: true });
    // product analytics ask the server again (it decides from this choice and the account's terms; lib/track.js)
    try { window.dispatchEvent(new Event("otp:usage-choice")); } catch { /* no window */ }
    return v;
  }, []);
  return [state, change];
}

/** How product analytics apply to the signed-in account: "always" | "ask" | null (none here; see the top of this file). */
export function useAnalyticsCapture() {
  const [capture, setCapture] = useState(null);
  useEffect(() => {
    let alive = true;
    const read = () => api.analyticsConfig().then((v) => { if (alive) setCapture((v?.capture === "always" || v.capture === "ask") ? v.capture : null); },
      () => { if (alive) setCapture(null); });
    read();
    window.addEventListener("otp:account", read);
    return () => { alive = false; window.removeEventListener("otp:account", read); };
  }, []);
  return capture;
}
