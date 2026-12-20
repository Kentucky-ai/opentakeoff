// A sheet that will not open on the canvas: what kind of failure it was (a fixed code, never the message itself) and how
// many times in a row the same sheet has failed in this app session. The count lives in this module, not in the canvas,
// so leaving the canvas and coming back to the same sheet keeps counting; a successful open of that sheet resets it.
// Pure: no React, no DOM (scripts/test_canvas_first_measure.mjs).

export const REASON_CODES = Object.freeze(["too_large", "damaged", "password", "network", "timeout", "other"]);

/** The failure's kind from its message: too_large | damaged | password | network | timeout | other. */
export function sheetFailureReason(err) {
  const t = String(err?.message ?? err ?? "").toLowerCase();
  if (!t.trim()) return "other";
  if (/password|encrypt/.test(t)) return "password";
  if (/timeout|timed out|time-out/.test(t)) return "timeout";
  if (/network|failed to fetch|fetch failed|offline|connection|err_internet|load failed/.test(t)) return "network";
  if (/too large|too big|out of memory|memory|allocation|\b413\b|exceeds|maximum size|canvas area/.test(t)) return "too_large";
  if (/invalid pdf|corrupt|damaged|unexpected|bad xref|xref|malformed|missing pdf|format error/.test(t)) return "damaged";
  return "other";
}

/** Consecutive failures per sheet, kept for the app session. */
export function createSheetFailures() {
  const counts = new Map();
  return {
    /** One more failure of this sheet; returns the new count. */
    fail(key) { const n = (counts.get(key) || 0) + 1; counts.set(key, n); return n; },
    /** The sheet opened: its count starts again. */
    opened(key) { counts.delete(key); },
    count(key) { return counts.get(key) || 0; },
  };
}

export const sheetFailures = createSheetFailures();

/** After this many failures in a row the canvas offers a way out (another sheet, replacing the file). */
export const REPEAT_FAILURES = 2;

/** The properties of the sheet_open_failed event: a reason code, the attempt number and the page count when known. */
export function sheetOpenFailedProps(err, attempt, pages) {
  const out = { reason_code: sheetFailureReason(err), attempt: Math.max(1, Math.floor(Number(attempt) || 1)) };
  const p = Math.floor(Number(pages));
  if (Number.isFinite(p) && p > 0) out.pages = p;
  return out;
}
