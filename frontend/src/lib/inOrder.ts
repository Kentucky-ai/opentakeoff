// Ported from Kentucky AI research opentakeoff/web/src/lib/inOrder.ts @ e019c60 (Apache-2.0, (c) Kentucky AI). Provenance: untagged.
/**
 * Read items several at a time and take each result in the items' order.
 *
 * `read` runs on at most `limit` items at once. `take` gets each item's result
 * as soon as it and every result before it are in, so it sees the results in
 * exactly the order a one-at-a-time loop would, whatever order the reads
 * finish in (#337: the pipeline reads a set's schedule sheets on several
 * sidecar processes and adopts their tables in sheet order). If `take` or a
 * `read` throws, no item is started or taken after it, and the error is
 * thrown once the reads already running have settled.
 */
export async function readInOrder<T, R>(
  items: readonly T[],
  limit: number,
  read: (item: T, index: number) => Promise<R>,
  take: (item: T, result: R, index: number) => void,
): Promise<void> {
  const results: (R | undefined)[] = new Array(items.length);
  const ready: boolean[] = new Array(items.length).fill(false);
  let started = 0, taken = 0;
  let failure: { error: unknown } | null = null;
  const flush = () => {
    while (!failure && taken < items.length && ready[taken]) {
      const index = taken++;
      const result = results[index] as R;
      results[index] = undefined;
      try {
        take(items[index], result, index);
      } catch (error) {
        failure = { error };
      }
    }
  };
  const worker = async () => {
    while (!failure && started < items.length) {
      const index = started++;
      try {
        results[index] = await read(items[index], index);
      } catch (error) {
        failure ??= { error };
        return;
      }
      ready[index] = true;
      flush();
    }
  };
  const width = Math.max(1, Math.min(Math.floor(limit) || 1, items.length));
  await Promise.all(Array.from({ length: width }, worker));
  if (failure) throw (failure as { error: unknown }).error;
}
