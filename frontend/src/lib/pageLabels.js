// Title-block sheet numbers ("A1-101") read off each page, keyed by FILE, then page number.
//
// The canvas used to keep one { page: label } map for whichever file was active and cleared it
// when the file changed, keeping the "lead page's" entry on the assumption that it had already
// been re-read for the new file. The read is async, so the entry it kept was the OLD file's
// page 1: switching from AF101 to A1-101 (whose title block yields no number) left the new
// file's tab and the 3D header reading "AF101". A late read from the file being left could land
// on the new one the same way. Keyed by file, a label can only ever be read back for the file it
// was read from. Pure; scripts/test_pagelabels.mjs.

const NONE = Object.freeze({});

/** The { page: label } map of one file (a stable empty object when none is known). */
export function labelsOf(byFile, file) {
  return (file && byFile && byFile[file]) || NONE;
}

/** One page's label, read off the page just rendered — replaces what the file had for it. */
export function withPageLabel(byFile, file, page, label) {
  if (!file || !label) return byFile;
  const cur = labelsOf(byFile, file);
  if (cur[page] === label) return byFile;
  return { ...byFile, [file]: { ...cur, [page]: label } };
}

/** The labels a whole-file scan found — a page already known (the rendered page, read first)
 *  keeps its label. */
export function withScannedLabels(byFile, file, found) {
  if (!file || !found || !Object.keys(found).length) return byFile;
  const cur = labelsOf(byFile, file);
  const next = { ...found, ...cur };
  if (Object.keys(next).length === Object.keys(cur).length) return byFile;
  return { ...byFile, [file]: next };
}
