// The plan set's revision state (revisions plan 1.3, audit B06): each current sheet says which issue it is, and the
// earlier issues an addendum replaced fold under "Superseded (n)" instead of standing beside the current sheet as
// identical cards. Rows are /plan-index?sheets=true rows; the server merges the addendum page lineage into them
// (plan_index._page_lineage: rev, addendum_label, addendum_date, revises, superseded_by, superseded_in, current).
// Pure, no DOM (scripts/test_revision_intake.mjs).
import { tx } from "../i18n/index.js";
import { labelRecord, recordLabel } from "./revisionText.js";

const shortDate = (iso) => {
  const m = String(iso || "").match(/^(\d{4})-(\d{2})-(\d{2})/);
  return m ? `${Number(m[2])}/${Number(m[3])}` : "";
};

/** "Addendum 1, 11/16" on a current sheet an addendum re-issued (the record that issued it, as the gallery's "Add 1"
 *  chip); "New in Addendum 2" on a sheet it added; null on a sheet no addendum touched. The chain count stays in the
 *  tooltip ("issue 2 of this sheet"): it counts the bid set as 1, so a chip "Rev 2 · Addendum 1" or "Rev 3 · Revision 2"
 *  contradicted the sheet's own revision table (verify-a, H01-05 replay). */
export function revChip(sheet) {
  if (!sheet || sheet.superseded_by) return null;
  const rev = Number(sheet.rev) || 1;
  if (rev < 2 && !sheet.addendum_label) return null;
  const when = shortDate(sheet.addendum_date);
  const name = sheet.addendum_label ? recordLabel(labelRecord(sheet.addendum_label)) : "";
  const label = name ? `${name}${when ? `, ${when}` : ""}` : "";
  // a page whose pairing is still to confirm (a sheet-number suggestion, an unread page) is not "new" yet (verify-c H09)
  const open = ["suggested", "ambiguous", "unread"].includes(sheet.addendum_status);
  const text = rev >= 2 ? (label || tx("Issue {{rev}}", { rev }))
    : open ? tx("In {{label}} · pairing to confirm", { label }) : tx("New in {{label}}", { label });
  const title = rev >= 2
    ? (sheet.revises ? tx("Issue {{rev}} of this sheet: replaces an earlier issue ({{revises}})", { rev, revises: sheet.revises }) : tx("Issue {{rev}} of this sheet", { rev }))
    : text;
  return { text, title, rev };
}

/** The earlier issues (superseded rows), in sheet-number order, each once. */
export function supersededRows(sheets) {
  const seen = new Set();
  return (sheets || []).filter((s) => s && s.superseded_by && !seen.has(s.sheet_id) && seen.add(s.sheet_id))
    .sort((a, b) => String(a.sheet_no || "~").localeCompare(String(b.sheet_no || "~"), undefined, { numeric: true }) || String(a.sheet_id).localeCompare(String(b.sheet_id)));
}

/** The current tip of a superseded page's chain in a page-lineage map ({key: {superseded_by}}): B49 "Open the new sheet"
 * from bid A2.1 opens Revision 2's A2.1, not Addendum 2's (which is superseded too). */
export function chainTip(lineage, key) {
  const lin = lineage || {};
  const one = (k) => String(k || "").replace(/#1$/, "");
  const node = (k) => lin[k] || lin[one(k)] || lin[`${one(k)}#1`];
  let cur = node(key)?.superseded_by || null;
  const seen = new Set();
  while (cur && node(cur)?.superseded_by && !seen.has(cur)) { seen.add(cur); cur = node(cur).superseded_by; }
  return cur;
}
