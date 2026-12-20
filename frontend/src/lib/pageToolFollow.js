// Where an open sheet goes after a page edit (rotate, reorder, delete, merge, insert: backend/page_tools_api.py). The edit
// makes a new revision of the file and the old one is superseded; the server's reply maps each old page's key to its new
// key (`moved`, page 1 under its bare file name). A sheet of another file stays; a page the edit removed goes to the new
// revision's first page. Retest G17: after Rotate the canvas stayed on, or jumped to, a superseded page.
import { parseSheetKey } from "./sheets.js";

/** (old key) -> the key it is now. `reply`: { file, new_file, moved, source_files? }. */
export function pageToolFollow(reply) {
  const moved = reply?.moved || {};
  const gone = new Set([reply?.file, ...((reply?.source_files || []).filter((s) => s?.name === reply?.new_file).flatMap((s) => s?.merged_from || []))].filter(Boolean));
  return (key) => {
    if (!key || typeof key !== "string") return key;
    if (moved[key]) return moved[key];
    const t = parseSheetKey(key);
    if (!gone.has(t.file)) return key;
    if (moved[`${t.file}#1`] && t.page === 1) return moved[`${t.file}#1`];
    return reply.new_file;   // removed by the edit (a deleted page): the revision's first page
  };
}
