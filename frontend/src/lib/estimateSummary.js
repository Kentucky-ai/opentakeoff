// The estimate headline a project list row shows (audit #44): the bid total and where the estimate stands, from the
// summary the backend records each time the estimate is priced (backend/estimate_summary.py). A project never priced
// shows "Not priced yet", never $0; a total still carrying $1 placeholder prices is not shown as a bid.
import { formatMoney } from "./displayFormat.js";
import { plural } from "./vocabulary.js";

export function estimateHeadline(summary) {
  if (!summary) return { total: "—", state: "Not priced yet", tone: "muted", value: null };
  const money = summary.bid_total == null ? "—" : formatMoney(summary.bid_total, summary.currency || "USD");
  if (summary.state === "empty") return { total: "—", state: "No estimate lines", tone: "muted", value: null };
  if (summary.state === "placeholder") return { total: "—", state: `Not priced · ${summary.placeholder_lines} at $1`, tone: "warn", value: null, draft: money };
  if (summary.state === "incomplete") return { total: money, state: `${plural(summary.unpriced_lines, "line")} need a price`, tone: "warn", value: summary.bid_total };
  return { total: money, state: summary.frozen ? "Submitted bid" : summary.unreviewed_lines ? `Priced · ${summary.unreviewed_lines} not reviewed` : "Priced", tone: "", value: summary.bid_total };
}
