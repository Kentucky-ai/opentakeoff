// Finish-tag IDENTITY — the single normalizer the whole app dedups on.
//
// Why this exists: a finish tag is typed in four places (the canvas condition
// prompt, the schedule-import dialog, the room binder, the parser) and every
// one of them used to normalize differently — the backend commit not at all.
// So `wt-1` drawn on the canvas and `WT-1` off the finish schedule read as two
// different finishes and Send to Scope minted a SECOND scope item for a finish
// that was already there. Same finish, different label, duplicated quantities.
//
// One rule, shared with backend `norm_tag()` (modules/estimator_guide/
// extract_merge.py) — they must agree exactly or the two ends disagree about
// what is a duplicate. Uppercase and drop every separator, so:
//
//   WT-1 == wt-1 == WT 1 == wt.1 == WT_1 == WT1
//
// This is an IDENTITY KEY, never a stored value. The tag the estimator typed is
// what gets persisted and displayed — `LVT-1` must never be written back as
// `LVT1`. Use normTag() to COMPARE; keep the original to SHOW.
export function normTag(raw) {
  return String(raw == null ? "" : raw).toUpperCase().replace(/[\s\-._]+/g, "");
}

// Do two tags name the same finish? (Blank never matches blank — an untagged
// condition is not "the same finish" as another untagged one.)
export function sameTag(a, b) {
  const k = normTag(a);
  return !!k && k === normTag(b);
}

// Index a list by tag identity, first-wins. `get` is the tag accessor.
// Used to answer "does a scope item for this condition already exist?".
export function byTag(items, get = (x) => x.finish_tag) {
  const m = new Map();
  for (const it of items || []) {
    const k = normTag(get(it));
    if (k && !m.has(k)) m.set(k, it);
  }
  return m;
}

// The condition a rename to `tag` would collide with: another condition in the same work package and trade whose tag
// is the same finish (the Add condition dialog refuses the same; trade check 2026-11-21: renaming BC-WL-EP to
// BC-WL-EG made two BC-WL-EG conditions without a word). null when the tag is free.
export function renameTaken(conditions, condition, tag) {
  const trade = (c) => String(c?.trade || "").trim().toLowerCase();
  return (conditions || []).find((c) => c && c.id !== condition?.id && (c.work_package_id || "") === (condition?.work_package_id || "")
    && trade(c) === trade(condition) && sameTag(c.finish_tag, tag)) || null;
}
