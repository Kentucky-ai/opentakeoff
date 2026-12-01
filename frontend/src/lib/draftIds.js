// Client ids for a draft that may be saved more than once (Library › Add item). The ids are minted once per draft and
// reused by every save attempt, so a retry after a lost response upserts the same rows instead of minting duplicates.
// Pure: the holder is a plain object (a React ref's .current in the inspector) and mint is injected.

/** The ids one save of `row` (null for a new item) writes: its saved ids, else the draft's held ones (minted once). */
export function draftIds(row, held, mint) {
  const primary = row?.primary?.id || held.primary || (held.primary = mint());
  const labor = row?.labor?.id || held.labor || (held.labor = mint());
  return { primary, labor };
}

/** A fresh holder for a new draft (when the inspector opens on another row or a new item). */
export const newDraftIds = () => ({ primary: "", labor: "" });
