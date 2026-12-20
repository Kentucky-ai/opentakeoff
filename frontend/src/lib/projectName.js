// A project name suggested from a single dropped file ("A-101 Finish Plan.pdf" → "A-101 Finish
// Plan"; "sample-finish-plan.pdf" → "Sample finish plan").
export const nameFromFile = (f) => {
  const base = (f?.name || "").replace(/\.(pdf|zip|dxf|png|jpg|jpeg)$/i, "");
  const spaced = (/\s/.test(base) ? base.replace(/_+/g, " ") : base.replace(/[_-]+/g, " ")).replace(/\s+/g, " ").trim();
  return keepAcronyms(spaced.charAt(0).toUpperCase() + spaced.slice(1)).slice(0, 80);
};

// Building-trade abbreviations a file name often carries in any case ("porterville-adu-prototypes", "Porterville Adu
// Prototypes"): a project name keeps them upper-case (retest G19: "Porterville Adu Prototypes" should read "ADU"). Only
// words that are never ordinary English words.
const ACRONYMS = new Set(["ADU", "ADA", "MEP", "HVAC", "TI", "RFI", "RFP", "RFQ", "ASI", "IFC", "IFB", "GMP", "CD", "CDS", "DD",
  "SD", "HOA", "FFE", "FF&E", "OSHPD", "HCAI", "DSA", "LEED", "PV", "EV", "EVSE", "MPE", "MDF", "IDF", "QSR", "SFR", "MFR",
  "VA", "USPS", "YMCA", "YWCA", "K12"]);
/** The name with each known abbreviation upper-case ("Adu" → "ADU", "Cds" → "CDs"); other words are left as they are. */
export function keepAcronyms(name) {
  return String(name || "").replace(/[A-Za-z][A-Za-z0-9&]*/g, (w) => {
    const up = w.toUpperCase();
    if (up === "CDS") return "CDs";
    return ACRONYMS.has(up) ? up : w;
  });
}

// A project started from the sidebar's New project opens straight onto its blank canvas under this name, and takes the
// name of the first plan set dropped on it (pages/ProjectStart.jsx, TakeoffCanvas uploadFirstPlans). Stored on the
// project as `auto_named` by name only: a person who renames it keeps their name.
export const STARTER_NAME = "New project";

// Tell every open view (the shell's title, the project page's header and panel) that a project's name changed.
export const announceRename = (id, name) => {
  try { window.dispatchEvent(new CustomEvent("otp-project-renamed", { detail: { id, name } })); } catch { /* no window */ }
};

// Tell every open view that a project was archived or restored (the canvas's top bar shows "Archived": retest G7).
export const PROJECT_ARCHIVED = "otp-project-archived";
export const announceArchived = (id, archived) => {
  try { window.dispatchEvent(new CustomEvent(PROJECT_ARCHIVED, { detail: { id, archived: !!archived } })); } catch { /* no window */ }
};
