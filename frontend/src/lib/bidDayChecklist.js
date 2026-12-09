// The bid-day checklist on the Proposal (revisions plan 1.6, research §3.2 / §3.10) — pure, node-testable
// (scripts/test_revision_ui.mjs). From GET /addenda: every addendum number recorded (no gap, nothing logged from mail
// left unrecorded), each one read, priced (Mark priced, or no cost impact), subs notified, and acknowledged on the bid
// form; and how close to the bid each arrived. Acknowledgement and numbering are what the send gate blocks on
// (addenda_unacknowledged / addenda_numbering): the checklist says the same before the gate does.
import { tx } from "../i18n/index.js";
import { recordLabel } from "./revisionText.js";

const DAY = 86400000;
const day = (s) => { const t = Date.parse(String(s || "").slice(0, 10) + "T00:00:00Z"); return Number.isFinite(t) ? t : null; };

/** Bidding-phase records only (an ASI or a sketch after award needs no acknowledgement on a bid). */
export const biddingRecords = (records) => (records || []).filter((r) => r && r.ack !== "not_required" && (r.phase || "bidding") === "bidding");

function stepDone(r, step) {
  const s = (r.progress || []).find((p) => p.step === step);
  if (s) return !!s.done;
  if (step === "acknowledged") return r.ack === "acknowledged";
  if (step === "priced") return !!r.priced?.snapshot_id || r.money_state === "no_cost_impact";
  return false;
}

const names = (rs) => rs.map((r) => recordLabel(r)).join(", ");

/** [{key, label, ok, detail, blocking}] — null when no addendum is recorded and none is missing. */
export function bidDayChecklist(payload, { bidDue = "" } = {}) {
  const recs = biddingRecords(payload?.addenda);
  const gaps = payload?.numbering || {};
  const missing = (gaps.missing || []).flatMap((m) => (m.missing || []).map((n) => `${m.word || tx("Addendum")} ${n}`));
  const mailOnly = (gaps.mail_only || []).map((m) => (typeof m === "string" ? m : m?.label)).filter(Boolean);
  if (!recs.length && !missing.length && !mailOnly.length) return null;
  const rows = [];
  rows.push({ key: "numbering", label: tx("Every addendum recorded"), ok: !missing.length && !mailOnly.length, blocking: false,
    detail: missing.length ? tx("missing: {{list}}", { list: missing.join(", ") })
      : mailOnly.length ? tx("logged from mail, not recorded: {{list}}", { list: mailOnly.join(", ") })
      : recs.length === 1 ? tx("1 recorded") : tx("{{n}} recorded", { n: recs.length }) });
  for (const [step, label, blocking] of [["read", tx("Read"), false], ["priced", tx("Priced (or no cost impact)"), false],
    ["subs_notified", tx("Subs and suppliers notified"), false], ["acknowledged", tx("Acknowledged on the bid form"), true]]) {
    const open = recs.filter((r) => !stepDone(r, step));
    rows.push({ key: step, label, ok: !open.length, blocking, detail: open.length ? tx("not yet: {{list}}", { list: names(open) }) : tx("all") });
  }
  const due = day(bidDue);
  if (due != null) {
    const late = recs.map((r) => ({ r, d: day(r.received || r.date) })).filter((x) => x.d != null && x.d <= due && due - x.d < 4 * DAY);
    if (late.length) {
      rows.push({ key: "late", label: tx("Arrived close to the bid"), ok: true, blocking: false,
        detail: late.map(({ r, d }) => { const n = Math.round((due - d) / DAY); return n === 0 ? tx("{{label}} on bid day", { label: recordLabel(r) })
          : n === 1 ? tx("{{label}} 1 day before the bid", { label: recordLabel(r) }) : tx("{{label}} {{n}} days before the bid", { label: recordLabel(r), n }); }).join(" · ") });
    }
  }
  return rows;
}

/** A change document's money state, said ("pricing requested", "directed, unpriced", …). */
export function moneyStateText(state) {
  switch (state) {
    case "pricing_requested": return tx("pricing requested");
    case "directed_unpriced": return tx("directed, not yet priced");
    case "agreed": return tx("agreed");
    case "no_cost_impact": return tx("no cost impact");
    default: return "";
  }
}
