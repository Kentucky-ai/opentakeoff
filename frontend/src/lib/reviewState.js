// One review vocabulary for the assistant's cards and the Schedules workspace (styles/ui.css .ot-state). The label
// is always shown as text; colour only reinforces it. Bands are never percentages: a band says how much of the
// evidence was checked, not a model score (owner rule: guesses are never presented as verified facts).
import { tx } from "../i18n/index.js";
export const REVIEW_STATES = {
  supported: { label: tx("Supported"), hint: tx("Every value traces to a cited source region") },
  review: { label: tx("Needs review"), hint: tx("Evidence is partial or ambiguous — check the source") },
  // saved (a version, a record) but nothing names the source region it came from: never "Supported" (audit #64)
  unchecked: { label: tx("Saved — not checked against the drawing"), hint: tx("Saved, but no cited source region backs it — check it against the drawing") },
  unresolved: { label: tx("Unresolved"), hint: tx("A conflict or missing source blocks acceptance") },
  verified: { label: tx("Verified"), hint: tx("A person checked this against the source") },
  edited: { label: tx("Edited"), hint: tx("A person changed the extracted value") },
  excluded: { label: tx("Excluded"), hint: tx("Left out of quantities on purpose") },
  matched: { label: tx("Matched"), hint: tx("Schedule, plan tags and takeoff agree") },
  conflict: { label: tx("Conflict"), hint: tx("Sources disagree") },
};

export function reviewState(key) {
  return REVIEW_STATES[key] ? { key, ...REVIEW_STATES[key] } : { key: "review", ...REVIEW_STATES.review };
}

// The band an item earns from what the server reported about it. `item` fields are optional: confidence is a server
// band string when present; otherwise blocking issues/conflicts → unresolved, missing citations → review.
export function evidenceBand(item = {}) {
  const band = String(item.confidence || item.band || "").toLowerCase();
  if (item.accepted || item.verified) return "verified";
  if (item.excluded) return "excluded";
  if ((item.blocking && item.blocking.length) || item.conflict || band === "low" || band === "unresolved") return "unresolved";
  if (band === "high" || band === "supported") return (item.citations || []).length || item.cited ? "supported" : "review";
  return "review";
}
