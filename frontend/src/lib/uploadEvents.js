// plans_uploaded, once per upload BATCH (friction fix 2026-12: it was sent once per file, and always said 1 file and 1 page,
// because the New project page uploads a set file by file and the count was the files the server added, not pages).
// Pure (scripts/test_friction_analytics.mjs): the props of one batch, bucketed: {file_count_bucket, page_count_bucket}.
export const FILE_BUCKETS = Object.freeze(["0", "1", "2-5", "6-10", "11-25", "26+"]);
export const PAGE_BUCKETS = Object.freeze(["0", "1", "2-5", "6-10", "11-25", "26-50", "51-100", "101-250", "251+"]);

export function fileBucket(n) {
  const v = Math.floor(Number(n));
  if (!Number.isFinite(v) || v < 1) return "0";
  return v === 1 ? "1" : v <= 5 ? "2-5" : v <= 10 ? "6-10" : v <= 25 ? "11-25" : "26+";
}
export function pageBucket(n) {
  const v = Math.floor(Number(n));
  if (!Number.isFinite(v) || v < 1) return "0";
  return v === 1 ? "1" : v <= 5 ? "2-5" : v <= 10 ? "6-10" : v <= 25 ? "11-25" : v <= 50 ? "26-50" : v <= 100 ? "51-100" : v <= 250 ? "101-250" : "251+";
}

/** One batch's event props from what the server stored: `files` stored, `pages` they hold (0 when not known). */
export const batchProps = ({ files = 0, pages = 0 } = {}) => ({ file_count_bucket: fileBucket(files), page_count_bucket: pageBucket(pages) });

/** One batch, summed from each upload's answer ({added, pages_added}). */
export function createUploadBatch() {
  let files = 0, pages = 0;
  return {
    add(result) { files += Number(result?.added) || 0; pages += Number(result?.pages_added) || 0; },
    props: () => batchProps({ files, pages }),
    count: () => files,
    /** What the whole call stored, for a caller that sums several calls into one batch: {added, pages_added}. */
    sums: () => ({ added: files, pages_added: pages }),
  };
}
