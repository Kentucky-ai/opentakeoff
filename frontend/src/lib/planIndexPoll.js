// One poll of the plan-set index. While the index is working, or when nothing is known yet, it asks for
// the full summary (the per-sheet list is what the gallery labels cards with). Once the set is settled it
// asks only for the small summary, and fetches the full one again only when that changed (a new upload,
// a finished re-read), so an open canvas does not re-download a 300-sheet list every few seconds.
// A settled set backs off 10 s -> 20 s -> 40 s -> 60 s while nothing changes; any change resets it.
const BUSY = ["indexing", "stale"];
const SETTLED_MS = 10000, SETTLED_MAX_MS = 60000;
const signature = (index) => { const { sheets: _sheets, ...rest } = index; return JSON.stringify(rest); };
const settledDelay = (quiet) => Math.min(SETTLED_MAX_MS, SETTLED_MS * 2 ** quiet);
// read, with its search index still being built (backend plan_index.summary "search"): asked again soon, so "Search is
// still finishing" goes as soon as it has
const finishing = (index) => index?.search === "indexing";

// the free open-source readers are still reading the set (backend plan_index.summary free_reading, a full summary only):
// its sheets come in page by page, each with its printed scale, so it is asked for in full and often until they are all in
// (time-to-value 2026-12-15: a set read free stayed on the settled back-off, and its scales showed a minute late)
const freeReading = (index) => index?.free_reading?.state === "reading";
export const readingBusy = (index) => BUSY.includes(index?.state) || freeReading(index);

/** Whether a Plan Indexer read ended between two answers about the set (`prev`, then `index`): it was reading and is not
 *  any more, or it is settled with more pages read than before (a second read that started and ended between two polls of
 *  the settled back-off, which never showed "indexing": retest G4, the free-pages chip said 457 until a reload, then 417). */
export function readEnded(prev, index) {
  if (!prev || !index) return false;
  const busyNow = BUSY.includes(index.state);
  if (BUSY.includes(prev.state) && !busyNow) return true;
  return !busyNow && Number(index.pages_indexed) > Number(prev.pages_indexed);
}

export async function pollPlanIndex(api, projectId, sheets, memo = null) {
  if (memo && !memo.busy) {
    const light = await api.planIndex(projectId, false);
    if (signature(light) === memo.signature && !BUSY.includes(light.state)) {
      const quiet = (memo.quiet || 0) + 1;
      return { index: null, memo: { ...memo, quiet }, delay: finishing(light) ? 2500 : settledDelay(quiet) };
    }
    if (!sheets) {
      const busy = BUSY.includes(light.state);
      return { index: light, memo: { signature: signature(light), busy, quiet: 0 }, delay: busy ? 2500 : SETTLED_MS };
    }
  }
  const index = await api.planIndex(projectId, sheets);
  const busy = readingBusy(index);
  return { index, memo: { signature: signature(index), busy, quiet: 0 }, delay: busy || finishing(index) ? 2500 : SETTLED_MS };
}

// Where the read of the set stands, in one string that changes each time it moves on: the sheets stored (the Plan
// Indexer's early result), the search index and record after them, a file read. The canvas asks again for what it
// shows from the read (the Schedules tab's "Add N to conditions?" pills) each time this changes.
export function scheduleScopeSig(index) {
  if (!index) return "";
  return [index.state || "", index.search || "", index.indexer?.state || "", index.files_indexed || 0, index.pages_indexed || 0].join("|");
}

// A plan-scale answer that says the sheet is not read by anyone yet (no suggestion, not indexed, and not the free
// readers' own answer, which is final for the page) while the set is still being read: the canvas asks again
// (SCALE_UNREAD_ASKS times, 5 s apart) instead of showing no scale until the whole set is read.
export const SCALE_UNREAD_ASKS = 24;
export function scaleUnread(answer, index) {
  return !!answer && !answer.suggestion && answer.indexed === false && !answer.source && readingBusy(index);
}
