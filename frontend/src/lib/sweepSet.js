import { alreadyCounted, commitRows, markCounted, symbolRadius } from "./sweepReview.js";

// Source review decisions survive the move to a plan set. Re-evaluate only
// duplicates when the destination changes. The same plan drives preview and save.
export function planSweepSet(batch, seed, shapes, conditionId) {
  const points = new Map();
  for (const shape of shapes || []) {
    if (!conditionId || shape.measure_role !== "count" || shape.condition_id !== conditionId) continue;
    if (!points.has(shape.sheet_id)) points.set(shape.sheet_id, []);
    for (const point of shape.verts_norm || []) points.get(shape.sheet_id).push(point);
  }
  const radius = symbolRadius(seed.seedRect);
  let count = 0,
    skipped = 0,
    open = 0,
    selected = 0;
  const rows = batch.rows.map((row) => {
    const { key, dims } = row;
    const raw = row.source ? seed : row;
    const local = (points.get(key) || []).map(([x, y]) => [x * dims?.w, y * dims?.h]);
    const review = { ...markCounted(raw, local, radius), recount: !!(row.source && seed.recount) };
    const keep = commitRows(review);
    const n = Number(keep.seed) + keep.matches.length + keep.accepted.length;
    const answered = new Set([
      ...(review.accepted || []),
      ...(review.dismissed || []),
      ...(review.recount ? [] : review.counted.withheld),
    ]);
    const pending = review.withheld.filter((_, i) => !answered.has(i)).length;
    const duplicates = review.recount ? 0 : alreadyCounted(review);
    const eligible = !!(dims?.w && dims?.h && !row.error && !(row.source && batch.legend));
    const checked = !!(eligible && row.checked);
    if (checked) {
      selected++;
      count += n;
      skipped += duplicates;
      open += pending;
    }
    return { ...row, review, keep, n, pending, duplicates, eligible, checked };
  });
  return { rows, count, skipped, open, selected };
}
