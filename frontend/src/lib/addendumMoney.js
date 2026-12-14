// The "Change since" / price-impact view of one addendum, as text (research plan 0.6 and 3.1; B21-B23).
// Pure: AddendumMoney.jsx renders what these return; scripts/test_addendum_money.mjs pins them.
//   * quantities to the hundredth with their unit ("100.8 SF", "+162 SF", "−105.6 SF") — never "100.80000000000001"
//   * money with its sign and currency ("+$327.60", "−$644.16")
//   * the headline counts the rows listed; measures are counted on their own
import { labelText } from "./revisionText.js";
import { tx } from "../i18n/index.js";
import { appLocale } from "../i18n/index.js";
import { formatMoney, MINUS } from "./displayFormat.js";

export const ROW_LIMIT = 50;
const UNIT = { sf: "SF", lf: "LF", sy: "SY", cy: "CY", ea: "EA", hr: "HR", hrs: "HR", ls: "LS", gal: "GAL", lb: "LB", ton: "TON" };

export const unitLabel = (unit) => UNIT[String(unit || "").toLowerCase()] || String(unit || "");

/** 2341.158896 → "2,341.16"; 96 → "96"; null → "—". */
export function formatQty(value) {
  if (value == null || value === "" || !Number.isFinite(Number(value))) return "—";
  const n = Math.round(Number(value) * 100) / 100;
  const text = Math.abs(n).toLocaleString(appLocale(), { maximumFractionDigits: 2 });
  return (n < 0 ? MINUS : "") + text;
}

/** "100.8 SF" */
export function qtyText(value, unit) {
  const q = formatQty(value);
  return q === "—" ? q : `${q} ${unitLabel(unit)}`.trim();
}

/** "+162 SF" / "−105.6 SF" / "0 SF" */
export function signedQty(value, unit) {
  if (value == null || !Number.isFinite(Number(value))) return "—";
  const n = Math.round(Number(value) * 100) / 100;
  return `${n > 0 ? "+" : ""}${qtyText(n, unit)}`;
}

/** "+$327.60" / "−$644.16" / "$0.00" */
export function signedMoney(value, currency = "USD") {
  if (value == null || !Number.isFinite(Number(value))) return "—";
  const n = Number(value);
  return `${n > 0.004 ? "+" : ""}${formatMoney(Math.abs(n) < 0.005 ? 0 : n, currency)}`;
}

/** Material / Labor / Equipment / Subcontract / Other — the role a row prices, so two "VCT-1" rows read apart. */
export function categoryLabel(row = {}) {
  const c = String(row.category || "").toLowerCase();
  if (c === "labor") return tx("Labor");
  if (c === "material") return tx("Material");
  if (c === "equipment") return tx("Equipment");
  if (c === "sub") return tx("Subcontract");
  return tx("Other");
}

/** The headline's parts: "+$4,812.40 sell (+$3,960.00 direct: labor +$2,110.00, material +$1,850.00) · 7 lines". */
export function headlineParts(view) {
  const t = view?.totals || {};
  const mine = t.this_addendum || {};
  const cur = view?.currency || "USD";
  const cats = Object.entries(mine.by_category || {}).filter(([, v]) => Math.abs(Number(v) || 0) >= 0.005)
    .map(([k, v]) => `${categoryLabel({ category: k }).toLowerCase()} ${signedMoney(v, cur)}`);
  return {
    sell: signedMoney(mine.delta_sell, cur),
    direct: signedMoney(mine.delta_direct, cur),
    categories: cats.join(", "),
    lines: Number(view?.counts?.this_addendum) || 0,
    allLines: Number(view?.counts?.lines) || 0,
    measures: Number(view?.counts?.measures) || 0,
    unattributed: Number(view?.counts?.unattributed) || 0,
  };
}

/** Rows split into this addendum's and the other changes since it was recorded, each capped at `limit` unless all. */
export function buckets(view, { limit = ROW_LIMIT, all = false } = {}) {
  const rows = view?.lines || [];
  const mine = rows.filter((r) => r.attributed === "this_addendum");
  const other = rows.filter((r) => r.attributed !== "this_addendum");
  const cap = (list) => (all ? list : list.slice(0, limit));
  return { mine: cap(mine), other: cap(other), mineTotal: mine.length, otherTotal: other.length,
    hidden: all ? 0 : Math.max(0, mine.length - limit) + Math.max(0, other.length - limit) };
}

/** What the view warns about, as sentences (codes from backend/addenda_money.py _warnings). */
export function warningText(w = {}, view = {}) {
  const n = Number(w.count) || 0;
  switch (w.code) {
    case "pending_suggestions":
      return n === 1 ? tx("1 suggestion is pending on the canvas: keep or dismiss it before pricing this addendum.")
        : tx("{{n}} suggestions are pending on the canvas: keep or dismiss them before pricing this addendum.", { n });
    case "takeoff_on_replaced":
      return n === 1 ? tx("1 takeoff still counts on a sheet this addendum replaced.")
        : tx("{{n}} takeoffs still count on sheets this addendum replaced.", { n });
    case "unsent_canvas": {
      const tags = (w.tags || []).join(", ");
      if (w.locked) {
        return n === 1 ? tx("Submitted bid: 1 canvas change is not in the estimate yet ({{tags}}). Use ⋯ › Save to estimate… on the canvas before repricing.", { tags })
          : tx("Submitted bid: {{n}} canvas changes are not in the estimate yet ({{tags}}). Use ⋯ › Save to estimate… on the canvas before repricing.", { n, tags });
      }
      return n === 1 ? tx("1 canvas change is not in the estimate yet ({{tags}}).", { tags }) : tx("{{n}} canvas changes are not in the estimate yet ({{tags}}).", { n, tags });
    }
    case "overlaps_previous":
      return tx("{{label}} is not marked priced, so its window is still open and overlaps this one.", { label: labelText(w.label || "") });
    case "unattributed":
      return n === 1 ? tx("1 change since recording is not on this addendum's sheets: listed under Other changes.")
        : tx("{{n}} changes since recording are not on this addendum's sheets: listed under Other changes.", { n });
    case "asi_notify":
      return tx("This document changes quantities after award: notify the Architect before proceeding (A201 §7.4).");
    case "baseline_missing":
      return tx("The estimate banked when this was recorded was deleted from Revisions, so the change cannot be shown.");
    default:
      return "";
  }
}

/** Reprice and Create change order wait while the quantities are not all in the estimate. */
export function blockingWarnings(view) {
  return (view?.warnings || []).filter((w) => ["pending_suggestions", "unsent_canvas"].includes(w.code));
}

/** The sheets of a row: "A2.1 (rev 2), A5.1". */
export function sheetsText(row = {}) {
  return (row.sheets || []).map((s) => `${s.label || s.sheet_number || ""}${(s.rev || 1) > 1 ? ` (${tx("rev")} ${s.rev})` : ""}`).join(", ");
}

/** The reconciliation sentence parts: baseline + addenda + unattributed + since = current. */
export function reconciliationParts(recon, currency = "USD") {
  if (!recon) return null;
  const m = (v) => formatMoney(v, currency);
  const sum = Number(recon.baseline) + Number(recon.addenda) + Number(recon.unattributed) + Number(recon.since_last_window);
  return { baseline: m(recon.baseline), addenda: signedMoney(recon.addenda, currency), unattributed: signedMoney(recon.unattributed, currency),
    since: signedMoney(recon.since_last_window, currency), current: m(recon.current),
    balances: Math.abs(sum - Number(recon.current)) < 0.005, chained: !!recon.chained };
}
