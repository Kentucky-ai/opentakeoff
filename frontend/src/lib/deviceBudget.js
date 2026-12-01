// Memory budgets for the sheet canvas, sized to the device. Phones and tablets (and any device that
// reports 4GB of memory or less) get the small set: iOS Safari refuses a canvas over 16.7 million
// pixels and kills a tab that holds a few hundred MB of canvas and bitmap memory (live 2026-10-21, the
// public demo on an iPhone: "A problem repeatedly occurred" while stepping through the guided start,
// with a 5184x3456 = 17.9MP sheet base). Desktop keeps the desktop budgets unchanged.
function constrained() {
  try {
    const ua = navigator.userAgent || "";
    const ios = /iPhone|iPad|iPod/.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
    const lowMemory = typeof navigator.deviceMemory === "number" && navigator.deviceMemory <= 4;
    return ios || /Android|Mobi/.test(ua) || lowMemory;
  } catch {
    return false;
  }
}

export const CONSTRAINED = typeof navigator !== "undefined" && constrained();
