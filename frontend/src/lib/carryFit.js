// Carried takeoff after a revision (plan 2.5 / 2.6): the fit state the slip-sheet gave each carried suggestion
// (backend/revision_refit.py, origin.refit) in words, and the "Keep 416 SF (was 320)" line. Pure, node-testable
// (scripts/test_carry_fit.mjs).
import { tx, appLocale } from "../i18n/index.js";

/** One state → a short label. Unknown states read as "check it". */
export function fitLabel(state) {
  switch (state) {
    case "refit": return tx("re-fitted to the new walls");
    case "moved": return tx("on its linework, unchanged");
    case "uncertain": return tx("re-fit uncertain: check it");
    case "lost": return tx("old outline: redraw it");
    case "removed": return tx("symbol gone from the new sheet");
    case "new": return tx("new room split off");
    case "remeasure": return tx("needs re-measure");
    default: return tx("check after revision");
  }
}

/** The tone a state is shown in: ok (re-fitted / unchanged), warn (look at it), new. */
export function fitTone(state) {
  return state === "refit" || state === "moved" ? "ok" : state === "new" ? "new" : "warn";
}

/** A shape's measured quantity {qty, unit} from its computed values, or {qty: null}. */
export function shapeQty(s) {
  const c = s?.computed || {};
  if (s?.measure_role === "count") return { qty: Number(c.count) > 0 ? Number(c.count) : 1, unit: "EA" };
  if (s?.measure_role !== "linear" && Number(c.area_sf) > 0) return { qty: Number(c.area_sf), unit: "SF" };
  const lf = Number(c.length_lf || c.perimeter_lf);
  if (lf > 0) return { qty: lf, unit: "LF" };
  return { qty: null, unit: "" };
}

const n0 = (v) => Math.round(Number(v)).toLocaleString(appLocale());
// a volume reads to the hundredth (11.85 CY, not 12); areas, lengths and counts to the unit
const nq = (v, unit) => (String(unit).toUpperCase() === "CY"
  ? Number(v).toLocaleString(appLocale(), { maximumFractionDigits: 2 }) : n0(v));

/**
 * The quantity line of a carried suggestion: "416 SF (was 320)" when it was re-fitted, "320 SF (old outline) → ?
 * (re-measure)" when it kept the earlier outline, never "320 → 320" (B04, B40). "" for anything else. The proposal is
 * read in the unit its condition is priced in (origin.refit.after from the server: wall SF for a run with a height, CY
 * for a slab), and "was" is said only beside a "before" in the same unit — never "16 LF (was 144)" (verify-b, H05).
 */
export function fitQuantity(s) {
  const o = s?.origin || {};
  const fit = o.refit || null;
  const bu = fit?.before?.unit || o.carried?.before?.unit || "";
  const geo = shapeQty(s);
  // the proposal in its condition's priced unit, as the server measured it (fit.after: wall SF, CY; verify-b H05) — the
  // ledger's unit; without it, the shape's drawn SF / LF
  const now = fit?.after?.qty != null ? { qty: Number(fit.after.qty), unit: fit.after.unit || geo.unit } : geo;
  let before = fit?.before?.qty ?? o.carried?.before?.qty ?? null;
  // "before" is priced (a wall run's SF) while the drawn quantity is LF: compare like with like (never "16 LF (was 144)")
  // with the drawn quantity the carry kept (before_measure, verify-a H01), else say the earlier unit
  let wasUnit = "";
  if (before != null && now.unit && bu && bu !== now.unit) {
    const measure = fit?.before_measure || o.carried?.before_measure;
    if (measure?.unit === now.unit && measure.qty != null) before = Number(measure.qty);
    else wasUnit = bu;
  }
  if (!fit && before == null) return "";
  const state = fit?.state || "";
  const unit = now.unit || bu;
  if (state === "new") return now.qty != null ? tx("{{qty}} {{unit}} new", { qty: nq(now.qty, unit), unit }) : "";
  if (state === "removed") return before != null ? tx("{{qty}} {{unit}} → 0 (symbol gone)", { qty: nq(before, bu || unit), unit: bu || unit }) : "";
  if (state === "lost" || state === "remeasure" || now.qty == null) {
    const ou = wasUnit || bu || unit;
    return before != null ? tx("{{qty}} {{unit}} (old outline) → ? (re-measure)", { qty: nq(before, ou), unit: ou }) : tx("? (re-measure)");
  }
  if (wasUnit) return tx("{{qty}} {{unit}} (was {{before}} {{wasUnit}})", { qty: nq(now.qty, unit), unit, before: nq(before, wasUnit), wasUnit });
  if (before == null || Math.abs(before - now.qty) < (unit === "CY" ? 0.005 : 0.5)) return tx("{{qty}} {{unit}}", { qty: nq(now.qty, unit), unit });
  return tx("{{qty}} {{unit}} (was {{before}})", { qty: nq(now.qty, unit), unit, before: nq(before, unit) });
}

/** "Keep 416 SF (was 320)" — the keep button's words for a carried suggestion; "" when it has no quantity line. */
export function keepLabel(s) {
  const q = fitQuantity(s);
  return q ? tx("Keep {{q}}", { q }) : "";
}

/** A carry's result in one line: "4 moved · 2 re-fitted · 1 new room · 1 to check" (counts > 0 only). */
export function carrySummary(res) {
  if (!res) return "";
  const fit = res.fit || {};
  const parts = [];
  if (res.moved) parts.push(tx("{{n}} moved unchanged", { n: res.moved }));
  if (fit.refit) parts.push(tx("{{n}} re-fitted", { n: fit.refit }));
  if (fit.new) parts.push(fit.new === 1 ? tx("1 new room") : tx("{{n}} new rooms", { n: fit.new }));
  const check = (fit.uncertain || 0) + (fit.lost || 0) + (fit.remeasure || 0) + (fit.removed || 0) + (fit.moved || 0);
  if (check) parts.push(tx("{{n}} to check", { n: check }));
  if (res.possible_new) parts.push(tx("{{n}} possible new items", { n: res.possible_new }));
  if (res.rebased) parts.push(tx("{{n}} waiting suggestions moved to the newest sheet", { n: res.rebased }));
  return parts.join(" · ");
}

/** A sheet label without its leading sheet number ("A2.1 addendum_01 p.2" → "addendum_01 p.2"), so a row that shows the
 *  number apart does not say it twice ("A2.1 A2.1 addendum_01 p.2"; verify-a H01 replay). */
export function withoutNumber(label, no) {
  const l = String(label || ""), n = String(no || "").trim();
  if (!n) return l;
  for (const sep of [" · ", " "]) if (l.startsWith(n + sep)) return l.slice(n.length + sep.length);
  return l;
}

/** "A2.1 addendum_01 p.2": the number once, then the file and page. */
export function numbered(label, no) {
  const rest = withoutNumber(label, no);
  return no ? `${no} ${rest}` : rest;
}

/**
 * A server note in the reader's words: sheet keys it names ("clinic_bid_set.pdf#3") read as the sheets' labels
 * ("A2.1 clinic_bid_set p.3"). `name(key)` gives the label; keys are replaced longest first, and a page-1 key
 * ("set.pdf") never eats the start of "set.pdf#3".
 */
export function nameSheetsIn(text, keys, name) {
  let out = String(text || "");
  const list = [...new Set((keys || []).filter(Boolean))].sort((a, b) => b.length - a.length);
  for (const k of list) {
    const esc = k.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    out = out.replace(new RegExp(`${esc}(?!#?\\d)('s)?`, "g"), (_, poss) => `${name(k)}${poss || ""}`);
  }
  return out;
}

/**
 * True when every sheet whose calibration just changed took its scale from a carry (Slip-sheet: scale origin method
 * "slip_sheet"): the carry's own summary says "scale carried from …", so the canvas adds no "Scale changed" warning
 * (H01-11, H03-B05). `changed` is a Set (or array) of sheet keys; `next` maps a key to the JSON of [scale, origin, calib]
 * the canvas keys its calibration signature on. Confirming a carried scale stamps another method, so it still reports.
 */
export function carriedScaleOnly(changed, prev, next) {
  const keys = [...(changed || [])];
  if (!keys.length) return false;
  return keys.every((k) => {
    try { return JSON.parse(next?.[k] ?? "null")?.[1]?.method === "slip_sheet"; } catch { return false; }
  });
}

/**
 * The first sheet whose scale a carry brought and nobody has confirmed yet, while a measured takeoff (not a count, not a
 * suggestion) counts on it: the estimate refuses that send (422) until the scale is confirmed, so the canvas holds its
 * automatic send and says why instead of failing it on every edit (verify-a, H03 replay). "" when none.
 */
export function carriedScaleWaiting(shapes, origins) {
  const waiting = new Set(Object.entries(origins || {})
    .filter(([, o]) => o && o.method === "slip_sheet" && o.confirmed === false).map(([k]) => String(k).replace(/#1$/, "")));
  if (!waiting.size) return "";
  const s = (shapes || []).find((x) => x && x.measure_role !== "count" && x.origin?.reviewed !== false
    && waiting.has(String(x.sheet_id || "").replace(/#1$/, "")));
  return s ? String(s.sheet_id).replace(/#1$/, "") : "";
}
