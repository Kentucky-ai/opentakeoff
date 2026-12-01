// Inline finish-tag editing for the Import-from-schedule dialog. PURE and
// DOM-free on purpose (the sheets.js / oneclick.js / scheduleParse.js precedent)
// so the identity + dedup math is node-tested independently of the .jsx view.
//
// Why this exists: the scan/OCR ingest path will mis-read finish codes (O↔0,
// I↔1, CPT↔CRT). finish_tag is the identity the canvas dedups on and the code a
// plan callout is matched against, so the estimator has to be able to FIX a
// mangled tag before the condition is created — right in the approval dialog.
// The dialog keeps checkbox state on a STABLE per-row key (not the mutable tag),
// then asks these helpers what each edited tag resolves to.

import { normTag } from "./tags.js";

// Finish codes are conventionally all-caps with no interior runs of whitespace
// (CPT-1, PLAM-2, RES-W). Normalize an edited tag the same way the parser emits
// them — this is the STORED/DISPLAYED value, so it deliberately keeps separators:
// `LVT-1` must reach the condition as `LVT-1`, never `LVT1`.
//
// IDENTITY is a different question and uses lib/tags.js normTag (which also drops
// `-._`), so `LVT-1` and `LVT1` are correctly flagged as the same finish while
// still being stored exactly as typed. Display vs. identity — don't merge them.
export function normalizeTag(raw) {
  return (raw || "").trim().replace(/\s+/g, " ").toUpperCase();
}

// Why a row can't be created, or "ok" when it can.
//   empty     — edited to blank; nothing to create (row disabled)
//   in-use    — its (edited) tag already exists as a condition (the `existing` set)
//   duplicate — its (edited) tag collides with an EARLIER row's edited tag here
//   ok        — a unique, creatable tag

// Resolve every row's edited tag to a normalized value + a status, in row order.
// First-seen wins for in-dialog collisions (mirrors the parent create loop, which
// walks the selected rows in order and skips a tag it has already made), so a
// later row that now duplicates an earlier one is flagged rather than the other
// way round. Collisions are judged on tag IDENTITY (normTag), not the displayed
// string, so a row edited to `lvt1` is correctly flagged against an existing
// `LVT-1` instead of slipping through as a second condition for one finish —
// which is exactly what used to duplicate scope items downstream. `existing` must
// therefore be a set of normTag keys. The returned `tag` stays the display form,
// since that is what the dialog hands to onCreate and what gets stored.
export function evaluateTags(rows, existing = new Set()) {
  const seen = new Set();
  const out = new Map();
  for (const r of rows) {
    const tag = normalizeTag(r.tag);
    const key = normTag(tag);
    let status;
    if (!tag) status = "empty";
    else if (existing.has(key)) status = "in-use";
    else if (seen.has(key)) status = "duplicate";
    else { status = "ok"; seen.add(key); }
    out.set(r.key, { key: r.key, tag, status });
  }
  return out;
}

export const isCreatable = (s) => s?.status === "ok";
