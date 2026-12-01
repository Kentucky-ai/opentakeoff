// The activity feed reloads its newest page on every live change. Replacing the list with that
// page threw away every older page the estimator had already paged in ("Show older" had to start
// over after each edit by anyone). Merge instead: the fresh head, then the already-loaded entries
// older than it. Pinned by scripts/test_activity_pages.mjs.

const entryKey = (entry) => (entry.group_id == null ? `seq:${entry.seq_to}` : `group:${entry.group_id}`);

/** { entries, next } after a newest-page `response` lands on a feed holding `entries`/`next`. */
export function mergeActivityHead(entries, next, response) {
  const head = response.entries || [];
  const floor = response.next_before_seq;
  if (floor == null) return { entries: head, next: null };   // the head is the whole history
  const fresh = new Set(head.map(entryKey));
  const older = entries.filter((entry) => !fresh.has(entryKey(entry)) && entry.seq_to < floor);
  return { entries: [...head, ...older], next: older.length ? next : floor };
}
