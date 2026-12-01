// Pure helpers for the ◎ source-trace mechanism (a capture jumps back to the
// sheet+region it was taken from). No DOM, no React, no Date — the risky part
// (the pendingSourceRef staleness guard) lives here so it is node-testable:
// every function is total (never throws) and degrades safely on bad input.
// Port of OpenTakeoff #346 (Kevin Murphy).
import { tx } from "../i18n/index.js";

// Midpoint of a normalized rect [[nx0,ny0],[nx1,ny1]], order-independent. A
// malformed shape degrades to null — a caller must treat null as "don't arm
// anything for this trace" (a malformed rect would otherwise burn the whole
// attempt budget on a trace that can never complete).
export function rectMidpoint(rect) {
  if (!Array.isArray(rect) || rect.length !== 2) return null;
  const [c0, c1] = rect;
  if (!Array.isArray(c0) || !Array.isArray(c1) || c0.length !== 2 || c1.length !== 2) return null;
  const nums = [c0[0], c0[1], c1[0], c1[1]];
  if (!nums.every((n) => typeof n === "number" && Number.isFinite(n))) return null;
  return [(c0[0] + c1[0]) / 2, (c0[1] + c1[1]) / 2];
}

// Backstop attempt cap for a pending trace whose source sheet is still opening.
// Deliberately NOT the primary guard — those are status==="error" and the
// source sheet no longer resolving to a real sheet (both computed by the caller
// from live state). This cap only matters when something keeps nudging the
// effect's deps without the target sheet's render ever finishing — a ref with
// no markup id to validate against, sitting armed forever, ready to fire a
// stale center+flash the next time its sheet renders for an unrelated reason.
export const MAX_SOURCE_TRACE_ATTEMPTS = 30;

// The single decision point for the pending-trace effect. Given the ref and a
// snapshot of the three facts that matter, decide what the effect does this
// tick; the effect owns the actual centering/flashing/ref mutation.
export function pendingSourceOutcome(ref, ctx) {
  if (!ref) return null;
  if (ctx.status === "error") return { action: "give-up" };
  if (!ctx.sheetIsLive) return { action: "give-up" };
  if (ctx.status === "ready" && ctx.panelReady) return { action: "complete" };
  const attempts = ref.attempts + 1;
  if (attempts >= MAX_SOURCE_TRACE_ATTEMPTS) return { action: "give-up" };
  return { action: "wait", attempts };
}

// Captures only, and only once the origin is known: uploads have no
// src_sheet_id (source==="upload"), so BOTH halves of the check matter.
export function isTraceable(m) {
  return !!m && m.source === "capture" && !!m.src_sheet_id;
}

// The ◎ button's label: "◎ from A" once the capture has moved off the sheet it
// was captured on, else the terse "◎ Source". Call only once isTraceable(m).
export function traceLabel(srcSheetId, currentSheetId, srcBaseLabel) {
  return srcSheetId !== currentSheetId ? tx("◎ from {{srcBaseLabel}}", { srcBaseLabel }) : "◎ Source";
}
