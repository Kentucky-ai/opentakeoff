// One poll of the plan-set index. While the index is working, or when nothing is known yet, it asks for
// the full summary (the per-sheet list is what the gallery labels cards with). Once the set is settled it
// asks only for the small summary, and fetches the full one again only when that changed (a new upload,
// a finished re-read), so an open canvas does not re-download a 300-sheet list every few seconds.
// A settled set backs off 10 s -> 20 s -> 40 s -> 60 s while nothing changes; any change resets it.
const BUSY = ["indexing", "stale"];
const SETTLED_MS = 10000, SETTLED_MAX_MS = 60000;
const signature = (index) => { const { sheets: _sheets, ...rest } = index; return JSON.stringify(rest); };
const settledDelay = (quiet) => Math.min(SETTLED_MAX_MS, SETTLED_MS * 2 ** quiet);

export async function pollPlanIndex(api, projectId, sheets, memo = null) {
  if (memo && !memo.busy) {
    const light = await api.planIndex(projectId, false);
    if (signature(light) === memo.signature && !BUSY.includes(light.state)) {
      const quiet = (memo.quiet || 0) + 1;
      return { index: null, memo: { ...memo, quiet }, delay: settledDelay(quiet) };
    }
    if (!sheets) {
      const busy = BUSY.includes(light.state);
      return { index: light, memo: { signature: signature(light), busy, quiet: 0 }, delay: busy ? 2500 : SETTLED_MS };
    }
  }
  const index = await api.planIndex(projectId, sheets);
  const busy = BUSY.includes(index.state);
  return { index, memo: { signature: signature(index), busy, quiet: 0 }, delay: busy ? 2500 : SETTLED_MS };
}
