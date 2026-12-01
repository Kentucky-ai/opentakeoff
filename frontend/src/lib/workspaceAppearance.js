// Browser-only chrome preferences. Never included in project or takeoff data.
//
// The look is mirrored onto <html data-workspace-look / data-theme> so everything outside
// the shell's own subtree — the sign-in page, portaled dialogs, the tour — resolves the
// same tokens (styles/premiumWorkspace.css keys the looks off :root as well as the shell).
// public/theme-init.js does the same before first paint. With nothing stored the look
// follows the OS; picking one pins it, and "system" (setAppearance("system")) unpins it.
import { useSyncExternalStore } from "react";
export const APPEARANCES = ["graphite", "light", "hud"];
const KEY = "spline.workspace-look.v1";
const EVENT = "spline:workspace-appearance";
let sessionValue;
// No matchMedia (a non-browser runtime) keeps the long-standing default, graphite.
const osDark = () => { try { return matchMedia("(prefers-color-scheme: dark)").matches; } catch { return true; } };
const systemLook = () => (osDark() ? "graphite" : "light");
export function normalizeAppearance(value) { return APPEARANCES.includes(value) ? value : systemLook(); }
function stored() { try { return localStorage.getItem(KEY); } catch { return null; } }
// True when the user has not pinned a look (the OS decides).
export function followsSystem() { return !sessionValue && !APPEARANCES.includes(stored()); }
export function getAppearance() {
  if (sessionValue) return sessionValue;
  return normalizeAppearance(stored());
}
function applyToRoot() {
  if (typeof document === "undefined") return;
  const look = getAppearance();
  const root = document.documentElement;
  root.setAttribute("data-workspace-look", look);
  if (look !== "classic") {
    const t = look === "light" ? "light" : "dark";
    root.setAttribute("data-theme", t);
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", t === "dark" ? "#0c0e0f" : "#f2f4f3");
  }
}
export function setAppearance(value) {
  if (value === "system") {
    sessionValue = undefined;
    try { localStorage.removeItem(KEY); } catch { /* session-only */ }
  } else {
    sessionValue = normalizeAppearance(value);
    try { localStorage.setItem(KEY, sessionValue); } catch { /* session-only */ }
  }
  applyToRoot();
  window.dispatchEvent(new Event(EVENT));
}
function subscribe(fn) {
  const storage = (e) => { if (e.key === KEY || e.key === null) { sessionValue = undefined; applyToRoot(); fn(); } };
  let mq = null;
  const os = () => { if (followsSystem()) { applyToRoot(); fn(); } };
  try { mq = matchMedia("(prefers-color-scheme: dark)"); mq.addEventListener?.("change", os); } catch { /* no matchMedia */ }
  window.addEventListener(EVENT, fn);
  window.addEventListener("storage", storage);
  return () => { window.removeEventListener(EVENT, fn); window.removeEventListener("storage", storage); mq?.removeEventListener?.("change", os); };
}
export function useAppearance() { return [useSyncExternalStore(subscribe, getAppearance, () => "light"), setAppearance]; }
