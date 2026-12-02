// Revision delta ledger helpers (OpenTakeoff #677) — pure, no DOM, node-testable (scripts/test_revision_ledger.mjs).
// The ledger itself is built on the server (backend/revision_compare.py build_ledger) with every compare: which drawing
// change moved which takeoff quantity, before → after, per sheet delta = attributed + unattributed. This file holds what
// the overlay does with it: quantities in the project's units, the estimator's approval of an entry (an approval seal
// on the new sheet at the change, lib/approvals.js, so it rides the canvas's undo/redo), and the CSV export.
import { tx } from "../i18n/index.js";
import { csvEsc } from "./csv.js";
import { areaVal, areaUnit, lenVal, lenUnit } from "./units.js";

/** A ledger quantity in the project's units: SF → m², LF → m in a metric project; EA as is. null stays null. */
export function ledgerQty(v, unit, units = "imperial") {
  if (v == null || !Number.isFinite(Number(v))) return { value: null, unit: displayUnit(unit, units) };
  const n = Number(v);
  const value = unit === "SF" ? areaVal(n, units) : unit === "LF" ? lenVal(n, units) : n;
  return { value: Math.round(value * 100) / 100 + 0, unit: displayUnit(unit, units) };
}

export function displayUnit(unit, units = "imperial") {
  return unit === "SF" ? areaUnit(units) : unit === "LF" ? lenUnit(units) : unit === "EA" ? "EA" : unit || "";
}

/** "+12.34" / "−5.12" / "0" for a delta; "" for none. */
export function signed(v, locale) {
  if (v == null || !Number.isFinite(v)) return "";
  const s = Math.abs(v).toLocaleString(locale, { maximumFractionDigits: 2 });
  return v > 0.004 ? `+${s}` : v < -0.004 ? `−${s}` : "0";
}

const sameKey = (a, b) => String(a || "").replace(/#1$/, "") === String(b || "").replace(/#1$/, "");

/** The estimator's approval seal for one ledger entry of this pair, or null. */
export function entryApproval(approvals, { base, incoming }, entry) {
  if (!entry) return null;
  return (Array.isArray(approvals) ? approvals : []).find((a) => a && a.actor === "estimator" && a.revision_change
    && a.revision_change.key === entry.key && sameKey(a.revision_change.base, base) && sameKey(a.revision_change.incoming, incoming)) || null;
}

/**
 * The approval seal that records the estimator approving one entry: placed on the NEW sheet at the change (an entry
 * with no place — quantities that moved where the drawing did not — goes in the sheet's top-left margin). Unknown
 * fields ride the approvals payload unchanged (sanitizeApprovals), so the entry it approves is named on the seal.
 */
export function approvalForEntry(entry, { base, incoming }) {
  if (!entry || !entry.key || !incoming) throw new Error("an approval names its ledger entry and the new sheet");
  const at = Array.isArray(entry.at_incoming) && entry.at_incoming.length === 2 && entry.at_incoming.every(Number.isFinite)
    ? entry.at_incoming : [0.04, 0.04];
  return { actor: "estimator", sheet_id: incoming, at,
    revision_change: { base, incoming, key: entry.key, entry_id: entry.id, kind: entry.kind, status: entry.status } };
}

export const STATUS_LABEL = () => ({
  exposure: tx("at risk"), review: tx("waiting for your review"), changed: tx("changed"),
  unchanged: tx("no quantity change"), no_takeoff: tx("no takeoff"), unattributed: tx("moved where the drawing did not"),
});

export const REASON_LABEL = () => ({
  count: tx("count mark on changed ink"), linear: tx("run crosses changed ink"), area: tx("area touches changed ink"),
  cloud: tx("inside a revision cloud"), text: tx("text changed"), scale: tx("the sheets' scales differ"),
  no_takeoff: tx("no takeoff touched"), unattributed: tx("quantity changed where the drawing did not"),
});

/** One line of what an entry's change is, for the list and the CSV. */
export function entrySummary(entry) {
  const t = entry?.text_changes || [];
  const first = t[0];
  const more = t.length > 1 ? " " + tx("(+{{n}} more)", { n: t.length - 1 }) : "";
  const text = !first ? "" : first.type === "modified" ? tx("“{{before}}” → “{{after}}”", { before: first.before, after: first.after }) + more
    : first.type === "added" ? tx("text added: “{{after}}”", { after: first.after }) + more
      : tx("text removed: “{{before}}”", { before: first.before }) + more;
  if (entry?.kind === "unattributed") return tx("Quantities that moved where the drawing did not");
  if (entry?.kind === "text") return text;
  if (entry?.kind === "cloud") return tx("Revision cloud");
  if (entry?.kind === "ink") return text || tx("Text or shading changed");
  const lines = tx("{{n}} changed lines", { n: entry?.segment_count || 0 });
  return text ? `${lines} · ${text}` : lines;
}

/** The ledger as CSV: one row per takeoff an entry touches (or one per entry with none), then the reconciliation. */
export function ledgerCsv(ledger, { labelOf = (k) => k, approvals = [], units = "imperial" } = {}) {
  if (!ledger) return "";
  const pair = { base: ledger.base, incoming: ledger.incoming };
  const row = (cells) => cells.map(csvEsc).join(",");
  const out = [row([tx("Earlier sheet"), labelOf(ledger.base), tx("New sheet"), labelOf(ledger.incoming)]), ""];
  out.push(row([tx("Change"), tx("Kind"), tx("Status"), tx("Summary"), tx("Takeoff"), tx("Unit"), tx("Before"), tx("After"),
    tx("Delta"), tx("Reasons"), tx("Approved by"), tx("Approved at")]));
  const st = STATUS_LABEL(), rs = REASON_LABEL();
  ledger.entries.forEach((e, i) => {
    const ap = entryApproval(approvals, pair, e);
    const common = [e.kind === "unattributed" ? "—" : String(i + 1), e.kind, st[e.status] || e.status, entrySummary(e)];
    const tail = [(e.reasons || []).map((r) => rs[r] || r).join("; "), ap ? (ap.by || tx("estimator")) : "", ap ? ap.ts || "" : ""];
    if (!e.lines?.length) { out.push(row([...common, "", "", "", "", "", ...tail])); return; }
    for (const l of e.lines) {
      const b = ledgerQty(l.before, l.unit, units), a = ledgerQty(l.after, l.unit, units), d = ledgerQty(l.delta, l.unit, units);
      out.push(row([...common, [l.condition, l.label].filter(Boolean).join(" · ") || l.shape_id, b.unit,
        b.value ?? "", a.value ?? "", d.value ?? "", ...tail]));
    }
  });
  out.push("", row([tx("Unit"), tx("Before"), tx("After"), tx("Delta"), tx("Attributed"), tx("Unattributed"), tx("Reconciles"), tx("At risk")]));
  for (const r of ledger.reconciliation || []) {
    const q = (v) => ledgerQty(v, r.unit, units).value ?? "";
    out.push(row([displayUnit(r.unit, units), q(r.before), q(r.after), q(r.delta), q(r.attributed), q(r.unattributed),
      r.reconciles ? tx("yes") : tx("no"), q(r.exposure)]));
  }
  return out.join("\n") + "\n";
}
