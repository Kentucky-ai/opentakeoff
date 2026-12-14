// The whole-addendum compare report's tiles in words (plan 2.8; components/AddendumCompareReport.jsx). Pure,
// node-testable (scripts/test_carry_fit.mjs).
import { tx } from "../i18n/index.js";

/** "3 changes · 1 outside any cloud · 2 takeoffs touched · 6 possible new items" / "no change found". */
export function tileHeadline(t) {
  if (!t) return "";
  if (!t.changes) return tx("no change found");
  const parts = [t.changes === 1 ? tx("1 change") : tx("{{n}} changes", { n: t.changes })];
  if (t.outside_cloud) parts.push(tx("{{n}} outside any cloud", { n: t.outside_cloud }));
  if (t.takeoffs) parts.push(t.takeoffs === 1 ? tx("1 takeoff touched") : tx("{{n}} takeoffs touched", { n: t.takeoffs }));
  if (t.possible_new) parts.push(tx("{{n}} possible new items", { n: t.possible_new }));
  return parts.join(" · ");
}

const fmt = (v) => (v == null ? "—" : Math.abs(v) >= 100 ? Math.round(v).toLocaleString() : String(Math.round(v * 100) / 100));
const signed = (v) => (v > 0 ? `+${fmt(v)}` : v < 0 ? `−${fmt(-v)}` : "0");

/** "FLR-1 +96 SF · ROOF-1 −20 SF": the conditions whose quantity changed on this sheet. */
export function tileQuantities(t) {
  const q = (t?.quantities || []).filter((x) => x && x.delta);
  return q.map((x) => `${x.condition || ""} ${signed(Number(x.delta))} ${x.unit || ""}`.trim()).join(" · ");
}

/** "3 of 3 sheets changed · 17 changes, 5 outside any cloud · 1 takeoff touched · 1 new sheet" (plurals per count). */
export function reportSummary(sm) {
  if (!sm) return "";
  const parts = [tx("{{c}} of {{n}} sheets changed", { c: sm.changed_sheets, n: sm.compared }),
    (sm.changes === 1 ? tx("1 change") : tx("{{n}} changes", { n: sm.changes })) + (sm.outside_cloud ? ", " + tx("{{n}} outside any cloud", { n: sm.outside_cloud }) : ""),
    sm.takeoffs_touched === 1 ? tx("1 takeoff touched") : tx("{{n}} takeoffs touched", { n: sm.takeoffs_touched || 0 })];
  if (sm.new_sheets) parts.push(sm.new_sheets === 1 ? tx("1 new sheet") : tx("{{n}} new sheets", { n: sm.new_sheets }));
  if (sm.possible_new) parts.push(tx("{{n}} possible new items", { n: sm.possible_new }));
  return parts.join(" · ");
}
