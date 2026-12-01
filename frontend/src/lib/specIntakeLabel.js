// The word for a specification source's intake state (Specifications tab). "locked": the account has no Plan Indexer, which
// reads spec books; the source stays uploaded and nothing is read.
import { tx } from "../i18n/index.js";
export function specIntakeLabel(state) {
  return state === "ready" ? tx("Ready for cited lookup")
    : state === "partial" ? tx("Some pages need another read")
    : state === "error" ? tx("Indexing stopped")
    : state === "locked" ? tx("Needs the Plan Indexer")
    : state === "running" ? tx("Indexing locally")
    : tx("Queued for local indexing");
}
