// Submitted bid — estimate locked (save safety, 2026-09-27).
//
// Policy: snapshot and leave existing estimates as they are. Opening a submitted job's
// canvas used to auto-send its never-committed conditions and reprice the bid that went out:
// a $46.5k bid dropped to $13.0k on a local copy. So on a bid whose status
// is submitted / won / lost / awarded, or that carries a submitted_at date, the canvas and the
// Estimate tab never write the estimate on their own. Edits still save to the takeoff; the
// estimate waits for the estimator's confirmed ⋯ → Save to estimate…, which previews what will
// move (a dry run), and the server banks a snapshot of the takeoff AND the estimate first.
//
// ONE rule with the backend: pipeline.bid_is_locked (LOCKED_BID_STATUSES + submitted_at), the
// same detection #365's container_rounding_mode uses. The server enforces it on the commit
// (HTTP 423) — this copy only decides what the page offers. Pure; scripts/test_save_safety.mjs.
import { tx } from "../i18n/index.js";
import { formatMoney } from "./displayFormat.js";

export const LOCKED_BID_STATUSES = ["submitted", "won", "lost", "awarded"];

/** Is this project record a bid that has gone out? null/undefined (not loaded yet) → null,
 *  which every caller treats as locked: the auto-send must never beat the record fetch. */
export function isBidLocked(project) {
  if (!project) return null;
  return LOCKED_BID_STATUSES.includes(String(project.status || "").toLowerCase()) || !!project.submitted_at;
}

/** An HTTP error the commit raised because the bid is locked (423, detail.code bid_locked). */
export function isLockedError(e) {
  if (!e) return false;
  if ((e.detail || e.body?.detail)?.error === "sheet_locked") return false;   // a teammate's sheet lock, not the bid (collab/claims.py)
  if (e.status === 423) return true;
  const d = e.detail || e.body?.detail;
  return !!(d && typeof d === "object" && d.code === "bid_locked") || /\bbid_locked\b/.test(String(e.message || ""));
}

const money = (v) => formatMoney(Number(v || 0));   // in the app's language ("$1,250.00", de "1.250,00 $")
const signed = (v) => `${v >= 0 ? "+" : "−"}${money(Math.abs(v))}`;

/** The status-bar line on a locked bid. `owed` = conditions whose takeoff differs from what the
 *  estimate has (they stay that way on purpose until Save to estimate). */
export function lockedSaveStatus(owed = 0) {
  return {
    tone: "locked",
    text: owed > 0
      ? tx("Submitted bid — estimate locked · {{owed}} change{{v1}} not in it", { owed, v1: owed === 1 ? "" : "s" })
      : tx("Submitted bid — estimate locked"),
    action: null,
    detail: tx("Canvas edits save to the takeoff. Use ⋯ → Save to estimate… to update the working estimate after reviewing the change. A snapshot is taken first. The frozen bid keeps its saved total; use Reprice bid to save a new bid version."),
  };
}

/** The confirm text for Save to estimate on a locked bid, from the server's dry run
 *  (`change` = {bid_total_before, bid_total_after, finishes[], finishes_moved}). */
export function lockedSaveConfirm(change, owedTags = [], dateLabel = "") {
  const tags = (owedTags || []).filter(Boolean);
  const lines = ["This bid is SUBMITTED. Saving the canvas updates the working estimate. The frozen bid keeps its saved total; use Reprice bid to save a new bid version."];
  if (change) {
    const d = (change.bid_total_after || 0) - (change.bid_total_before || 0);
    lines.push("", `Working estimate total: ${money(change.bid_total_before)} → ${money(change.bid_total_after)} (${signed(d)})`);
    const fin = change.finishes || [];
    if (fin.length) {
      lines.push("", "Priced lines that move, by finish (at cost, before markup and tax):");
      for (const f of fin.slice(0, 8)) lines.push(`  ${f.finish}: ${money(f.before)} → ${money(f.after)}`);
      const more = (change.finishes_moved || fin.length) - Math.min(8, fin.length);
      if (more > 0) lines.push(`  …and ${more} more`);
    } else if (!d) {
      lines.push("", "No priced line moves.");
    }
  }
  if (tags.length) lines.push("", `Conditions not yet in the estimate: ${tags.slice(0, 6).join(", ")}${tags.length > 6 ? ` +${tags.length - 6} more` : ""}`);
  lines.push("", `A snapshot "Before save to estimate (submitted bid)${dateLabel ? ` — ${dateLabel}` : ""}" of the takeoff and the estimate is taken first (Revisions). Save to estimate?`);
  return lines.join("\n");
}

/** The receipt after a confirmed save on a locked bid. */
export function lockedSaveReceipt(change, snapshot) {
  const t = change ? ` · estimate ${money(change.bid_total_before)} → ${money(change.bid_total_after)}` : "";
  return tx("Saved to estimate (submitted bid){{t}}{{v1}}", { t, v1: snapshot?.name ? " " + tx("· snapshot \"{{name}}\" in Revisions", { name: snapshot.name }) : "" });
}
