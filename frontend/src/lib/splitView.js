// SPDX-License-Identifier: AGPL-3.0-only — includes code ported from OpenTakeoff (Kentucky AI and contributors); see THIRD-PARTY-NOTICES.md
// Split-screen reference pane — ported from OpenTakeoff web/src/lib/splitView.ts (phase 5).
export const MIN_RATIO = .2;
export const MAX_RATIO = .8;
// Cap on total live sheets across both panes (primary group members +
// reference members). Guards the tile-pool/LRU budget; enforced at every
// split-creation/reference-add site by wouldExceedSheetCap below (Task 8).
// The value itself is a starting estimate, not yet load-tested against two
// panes both rendering hi-res sheets on a mid-range machine — see Task 8's
// report for the open question of whether it should be lower.
export const SPLIT_MAX_TOTAL_SHEETS = 6;
export const clampRatio = (r) => Math.min(MAX_RATIO, Math.max(MIN_RATIO, r));
// Task 8: total-sheet render/memory budget. `primaryCount` is the primary
// group's member count with any stitch expanded to its member sheets (a
// stitch panel draws N sheets under one groupKeys slot); `refCount` is the
// reference set's member count. Called before minting a split or adding a
// sheet to an existing reference set — never after, so a refusal never has
// to undo a state change.
export const wouldExceedSheetCap = (primaryCount, refCount) => primaryCount + refCount > SPLIT_MAX_TOTAL_SHEETS;
// Task 8: viewport/memory disable. A too-narrow viewport can't usefully show
// two panes; a low-memory device (LOW_MEMORY_DEVICE, lib/deviceClass.ts)
// can't afford a second live tile-compositor entry. Either alone disables
// split CREATION; the caller decides separately whether an ALREADY-open
// split's reference pane still mounts (it may honor a user override) —
// this predicate only answers "does the device support it right now."
export const canSplit = (env) => !env.narrow && !env.lowMemory;
export const serializeSplitView = (sv) => sv ? {
  orientation: sv.orientation,
  ratio: sv.ratio,
  refKey: sv.refKey,
  // Backfill here too: an in-memory SplitView built before every
  // creation site set refSet must still persist a coherent reference
  // set, not an absent/malformed one.
  refSet: sv.refSet && sv.refSet.length ? sv.refSet : [sv.refKey]
} : null;
export const normalizeSplitView = (raw) => {
  if (!raw || typeof raw !== "object") return null;
  const r = raw;
  if (r.orientation !== "v" && r.orientation !== "h") return null;
  if (typeof r.refKey !== "string" || !r.refKey) return null;
  if (typeof r.ratio !== "number" || Number.isNaN(r.ratio)) return null;
  // refSet always contains refKey (the framed sheet is, definitionally, a
  // member of the reference pane's set) plus every other validated entry,
  // deduped, order preserved. A pre-Task-7 payload (no refSet field at all)
  // or one with non-string entries backfills to just [refKey] — same
  // "additive, omit/malformed-tolerant" contract the rest of this codec uses.
  const rawSet = Array.isArray(r.refSet) ? r.refSet.filter((k) => typeof k === "string" && !!k) : [];
  const refSet = [...new Set([r.refKey, ...rawSet])];
  return {
    orientation: r.orientation,
    ratio: clampRatio(r.ratio),
    refKey: r.refKey,
    refSet
  };
};
