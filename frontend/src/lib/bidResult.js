// Recording a bid's result, the same on the bid board (pages/Bids.jsx) and the project (pages/ProjectDetail.jsx).
// QA 2026-11-30: the award was read with parseFloat(raw.replace(/[^0-9.-]/g, "")), so "4O,500.25" saved 4500.25 and
// "abc" recorded a win with no amount. The award now reads as one number (a decimal comma too) or the dialog says why.
import { parseDecimalInput } from "./numericInput.js";
import { tx } from "../i18n/index.js";

// i18n: translate values
const AWARD_MSG = { invalid: "Enter the awarded total as an amount, like 48,250.00, or leave it blank." };

/** The awarded total typed: { value } (null for a blank box: the win is recorded and the amount added later) or
 *  { error } for anything that is not one amount of 0 or more. */
export function parseAward(raw) {
  const text = String(raw ?? "").trim();
  if (!text) return { value: null, error: "" };
  const r = parseDecimalInput(text, { grouping: true });
  if (r.error || r.value == null) return { value: null, error: AWARD_MSG.invalid };
  return { value: r.value, error: "" };
}

/** promptDialog's validate for the award field: "" when it reads, else the sentence to show. */
export const awardProblem = (raw) => (parseAward(raw).error ? tx(parseAward(raw).error) : "");

/** The lost reason must say something: the board shows why bids are lost. */
export const lostReasonProblem = (raw) => (String(raw ?? "").trim() ? "" : tx("Say why it was lost (price, scope, schedule…)."));
