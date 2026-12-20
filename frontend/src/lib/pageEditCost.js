// What a page edit costs in Plan Indexer pages (retest G17): Rotate, Reorder, Delete, Merge and Insert save the file as a
// new revision, and the Plan Indexer reads that revision as a new file. A 43-sheet set rotated took 43 more free pages
// without a word. The canvas asks first, with this sentence; "" when nothing is read for it (the free open-source readers,
// a locked or absent Plan Indexer). Pure: the caller passes what billing knows (free pages left, the price in words).
import { tx } from "../i18n/index.js";

/**
 * @param {{index?: object, pages?: number, file?: string, freePages?: number, rate?: string}} p
 *   index: the plan-index summary; pages: the pages the new revision will have; freePages: billing's free Plan Indexer
 *   pages left (lib/billing.js freeLeft); rate: the price in words (lib/stacks.js indexerRateWords)
 */
export function pageEditReadNote({ index = null, pages = 0, file = "", freePages = 0, rate = "" } = {}) {
  if (!index || !pages) return "";
  if (index.free_reading || index.locked || ["empty", "unavailable", "locked", "reconnecting"].includes(index.state)) return "";
  const head = tx("This saves {{file}} as a new revision, and the Plan Indexer reads its {{pages}} pages again", { file, pages });
  if (freePages >= pages) return `${head}: ${tx("{{pages}} of your {{free}} free pages.", { pages, free: freePages })}`;
  return rate ? `${head}: ${tx("billed at {{rate}}.", { rate })}` : `${head}.`;
}
