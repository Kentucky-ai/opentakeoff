// Customer-facing status words + badge tone for each project stage — one table, shared by
// the projects list and the project page so a stage never reads two different ways.
import { tx } from "../i18n/index.js";
export const STATUS = {
  intake: [tx("New"), ""],
  generating: [tx("Reading plans"), "is-info is-live"],
  parsed: [tx("Ready"), "is-positive"],
  in_review: [tx("In review"), "is-warning"],
  exported: [tx("Exported"), ""],
  submitted: [tx("Submitted"), "is-info"],
  won: [tx("Won"), "is-positive"],
  lost: [tx("Lost"), ""],
  error: [tx("Needs attention"), "is-danger"],
};
// The stages an estimator sets by hand (generating / error are the server's own).
export const SETTABLE_STATUSES = ["intake", "parsed", "in_review", "exported", "submitted", "won", "lost"];
export const statusOf = (s) => STATUS[s] || [String(s || "—").replace(/_/g, " "), ""];
