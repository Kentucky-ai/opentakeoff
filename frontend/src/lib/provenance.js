// Line provenance (backend estimate_record_api.py) as inspector rows. Pure, so scripts/test_provenance.mjs pins it.
// Nothing is guessed: a missing author is "unknown (before tracking)", never a plausible name.
import { formatDay } from "./displayFormat.js";
import { tx } from "../i18n/index.js";

export const UNKNOWN = "unknown (before tracking)";
const KIND = {
  human: "Measured by hand", ai_accepted: "AI-drawn, accepted", ai_draft: "AI draft", mixed: "Hand + AI drafts",
  imported: "Read from the documents", typed: "Typed in the estimate", allowance: "Allowance / plug", plug: "Typed quantity",
  unknown: "Measured earlier",
};

export function kindLabel(source) {
  return KIND[source] || "Unknown";
}

/** [{key, label, kind: "people"|"pill"|"text", ...}] for one line's provenance record. */
export function provenanceRows(record, line = {}) {
  if (!record) return [];
  const rows = [{ key: "kind", label: tx("Kind"), kind: "pill", source: record.source, text: kindLabel(record.source) }];
  if (record.source === "typed" || record.source === "allowance") {
    rows.push(record.added_by
      ? { key: "added", label: tx("Added by"), kind: "people", people: [{ ...record.added_by }] }
      : { key: "added", label: tx("Added by"), kind: "text", text: UNKNOWN, tone: "muted" });
  } else {
    const people = (record.measured_by || []).map((p) => ({ ...p }));
    if (record.unknown) people.push({ name: UNKNOWN, count: record.unknown, unknown: true });
    rows.push(people.length
      ? { key: "measured", label: record.source === "plug" ? tx("Drawn on the canvas by") : tx("Measured by"), kind: "people", people }
      : { key: "measured", label: tx("Measured by"), kind: "text", text: record.source === "imported" ? tx("No drawing behind it — read from the documents") : record.source === "plug" ? tx("No drawing behind it — a typed number") : tx("No areas on the canvas"), tone: "muted" });
    if ((record.accepted || []).length) {
      rows.push({ key: "accepted", label: tx("AI drafts accepted by"), kind: "people", people: record.accepted.map((a) => ({ ...a, name: a.unknown ? UNKNOWN : a.name })) });
    }
    if (record.ai_drafts) rows.push({ key: "drafts", label: tx("Still AI drafts"), kind: "text", text: tx("{{ai_drafts}} of {{shapes}} areas — accept them on the canvas", { ai_drafts: record.ai_drafts, shapes: record.shapes }), tone: "needs" });
  }
  const review = record.reviewed || line.review;
  rows.push(review
    ? { key: "reviewed", label: tx("Reviewed"), kind: "text", text: `${review.by || "Someone"}${review.at ? ` · ${formatDay(typeof review.at === "number" ? new Date(review.at * 1000).toISOString() : review.at)}` : ""}${review.current === false ? " " + tx("— changed since") : ""}`, tone: review.current === false ? "needs" : undefined }
    : { key: "reviewed", label: tx("Reviewed"), kind: "text", text: tx("Not reviewed yet"), tone: "muted" });
  const sheets = record.sheets || [];
  if (sheets.length) {
    rows.push({ key: "sheets", label: sheets.length > 1 ? tx("Source sheets") : tx("Source sheet"), kind: "text",
      text: sheets.map((s) => `${s.label}${s.revision ? ` · ${s.revision}` : ""}${s.superseded ? " " + tx("(superseded by an addendum)") : ""}`).join(", "),
      tone: sheets.some((s) => s.superseded) ? "needs" : undefined });
  }
  return rows;
}
