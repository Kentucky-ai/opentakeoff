// The practice set, asked for from anywhere (Foreman's "Use the practice set", on the home page or any other): it loads
// on a blank canvas, exactly as that canvas's own "Try the practice set" button loads it (components/CanvasState.jsx
// BlankCanvas). Foreman's button used to only open /projects/start and leave the set unloaded; on /projects/start itself
// (where a brand-new account lands) that was a navigation to the same page, so the button did nothing (P1, first run).
// Now the request travels in the router's location state: the blank canvas that receives it loads the set once.

export const PRACTICE_STATE = "otpPracticeSet";

/** Where Foreman's practice button goes: this blank canvas (a project's own, or /projects/start), else /projects/start. */
export function practiceTarget({ pathname = "", search = "", onBlankCanvas = false } = {}) {
  if (onBlankCanvas || pathname === "/projects/start") return `${pathname}${search || ""}`;
  return "/projects/start";
}

/** Navigate to the blank canvas carrying the request. A fresh state object, so a repeat on the same page still lands. */
export function goPractice(nav, where) {
  nav(practiceTarget(where), { state: { [PRACTICE_STATE]: Date.now() } });
}

/** The request this location carries, or "" (a token: the same token is acted on once). */
export function practiceAsked(state) {
  const v = state && typeof state === "object" ? state[PRACTICE_STATE] : null;
  return v ? String(v) : "";
}
