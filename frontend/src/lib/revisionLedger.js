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
  return unit === "SF" ? areaUnit(units) : unit === "LF" ? lenUnit(units) : unit === "EA" ? "EA" : unit === "CY" ? (units === "metric" ? "m³" : "CY") : unit || "";
}

/** "6 possible new items (FIX-A 4, FIX-B 2)" for an entry or a ledger's possible_new list; "" with none (B15). */
export function possibleNewText(list) {
  const rows = (Array.isArray(list) ? list : []).filter((x) => x && x.n > 0);
  if (!rows.length) return "";
  const n = rows.reduce((a, x) => a + x.n, 0);
  const by = rows.map((x) => `${x.condition || x.condition_id} ${x.n}`).join(", ");
  return n === 1 ? tx("1 possible new item ({{by}}) — not counted yet", { by }) : tx("{{n}} possible new items ({{by}}) — not counted yet", { n, by });
}

/** One reconciliation row's check mark: ✓ adds up, ⚠ does not, or possible new items are not counted (B15). */
export function reconMark(r) {
  if (r?.possible_new > 0) return { mark: "⚠", why: tx("{{n}} possible new items on the new sheet are not counted", { n: r.possible_new }) };
  return r?.reconciles ? { mark: "✓", why: tx("change = from changes + elsewhere") } : { mark: "⚠", why: tx("does not add up — check the takeoffs on this sheet") };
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
  possible_new: tx("possible new items"),
});

export const REASON_LABEL = () => ({
  count: tx("count mark on changed ink"), linear: tx("run crosses changed ink"), area: tx("area touches changed ink"),
  cloud: tx("inside a revision cloud"), text: tx("text changed"), scale: tx("the sheets' scales differ"),
  no_takeoff: tx("no takeoff touched"), unattributed: tx("quantity changed where the drawing did not"),
});

const DIRS = () => ({
  east: tx("east"), west: tx("west"), north: tx("north"), south: tx("south"),
  northeast: tx("northeast"), northwest: tx("northwest"), southeast: tx("southeast"), southwest: tx("southwest"),
});

/**
 * One phrase of what changed (the compare's `words`, backend/revision_explain.py region_words) in the reader's language.
 * Unknown kinds give "" (a newer server's phrase is skipped, the region's English `summary` still carries it).
 */
export function phraseText(p) {
  if (!p || typeof p !== "object") return "";
  const dir = DIRS()[p.direction] || p.direction || "";
  const q = (v) => `“${v ?? ""}”`;
  switch (p.kind) {
    case "moved": {
      const what = p.what === "wall" ? tx("wall") : p.what === "box" && p.size ? tx("{{size}} box", { size: p.size })
        : p.what === "objects" ? tx("{{n}} objects", { n: p.count || 2 }) : tx("linework");
      return tx("{{what}} moved {{distance}} {{direction}}", { what, distance: p.distance, direction: dir }).trim();
    }
    case "redrawn": return tx("linework redrawn ({{removed}} removed, {{added}} added)", { removed: p.removed, added: p.added });
    case "added": return tx("{{length}} of linework added", { length: p.length });
    case "removed": return tx("{{length}} of linework removed", { length: p.length });
    case "flipped": return p.door ? tx("door swing reversed") : tx("linework flipped ({{axis}})", { axis: p.axis === "up-down" ? tx("up–down") : tx("left–right") });
    case "doors": return p.type === "removed"
      ? (p.count > 1 ? tx("{{n}} doors removed", { n: p.count }) : tx("door removed"))
      : (p.count > 1 ? tx("{{n}} doors added", { n: p.count }) : tx("door added"));
    case "walls": return p.type === "removed" ? tx("wall removed ({{length}})", { length: p.length }) : tx("wall added ({{length}})", { length: p.length });
    case "objects": {
      const n = p.count || 1;
      const what = n === 1 ? (p.size ? tx("1 object ({{size}})", { size: p.size }) : tx("1 object"))
        : (p.size ? tx("{{n}} objects ({{size}})", { n, size: p.size }) : tx("{{n}} objects", { n }));
      return p.type === "removed" ? tx("{{what}} removed", { what }) : tx("{{what}} added", { what });
    }
    case "resized": return tx("object resized {{before}} → {{after}}", { before: p.before, after: p.after });
    case "dimension":
      if (!p.before) return tx("dimension {{after}} added", { after: p.after });
      if (!p.after) return tx("dimension {{before}} removed", { before: p.before });
      return tx("dimension {{before}} → {{after}}", { before: p.before, after: p.after });
    case "schedule_cell": return tx("{{key}} {{column}} {{before}} → {{after}}", { key: p.key, column: p.column, before: p.before || "—", after: p.after || "—" });
    case "schedule_row": return p.type === "removed" ? tx("row {{key}} removed", { key: p.key }) : tx("row {{key}} added", { key: p.key });
    case "schedule_column": return p.type === "removed" ? tx("column {{column}} removed", { column: p.column }) : tx("column {{column}} added", { column: p.column });
    case "text": {
      const txt = p.type === "added" ? p.after : p.type === "removed" ? p.before : p.text;
      const tag = !!txt && String(txt).length <= 5 && !/\s/.test(String(txt));
      if (p.type === "moved") return tx("tag {{text}} moved {{distance}} {{direction}}", { text: q(p.text), distance: p.distance, direction: dir }).trim();
      if (p.type === "modified") return tx("“{{before}}” → “{{after}}”", { before: p.before, after: p.after });
      if (p.type === "added") return tag ? tx("tag {{text}} added", { text: q(txt) }) : tx("text added: “{{after}}”", { after: txt });
      return tag ? tx("tag {{text}} removed", { text: q(txt) }) : tx("text removed: “{{before}}”", { before: txt });
    }
    case "in_cloud": return p.rev ? tx("inside cloud Δ{{rev}}", { rev: p.rev }) : tx("inside a revision cloud");
    case "outside_cloud": return tx("outside any cloud");
    case "pixels": return tx("{{n}} changed pixels", { n: (p.n || 0).toLocaleString() });
    case "ink": return tx("Text or shading changed");
    default: return "";
  }
}

/** A region's words → one line: the changes (at most `max`), then "inside cloud Δ1" / "outside any cloud". */
export function regionWords(r, { max = 4 } = {}) {
  const words = Array.isArray(r?.words) ? r.words : [];
  if (!words.length) return "";
  const where = words.filter((p) => p.kind === "in_cloud" || p.kind === "outside_cloud");
  const main = words.filter((p) => p.kind !== "in_cloud" && p.kind !== "outside_cloud").map(phraseText).filter(Boolean);
  let s = main.slice(0, max).join("; ");
  if (main.length > max) s += " " + tx("(+{{n}} more)", { n: main.length - max });
  const w = where.map(phraseText).filter(Boolean)[0];
  return w ? (s ? `${s} · ${w}` : w) : s;
}

/** One line of what an entry's change is, for the list and the CSV. */
export function entrySummary(entry) {
  if (entry?.kind !== "unattributed" && Array.isArray(entry?.words) && entry.words.length) {
    const w = regionWords(entry);
    if (w) return w;
  }
  if (entry?.method === "raster" && entry?.kind !== "unattributed" && !entry?.text_changes?.length) {
    return tx("{{n}} changed pixels", { n: (entry?.segment_count || 0).toLocaleString() });
  }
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
  out.push("", row([tx("Condition"), tx("Unit"), tx("Before"), tx("After"), tx("Delta"), tx("Attributed"), tx("Unattributed"), tx("Reconciles"), tx("At risk"), tx("Possible new items")]));
  for (const r of ledger.reconciliation || []) {
    const q = (v) => ledgerQty(v, r.unit, units).value ?? "";
    out.push(row([r.condition || "", displayUnit(r.unit, units), q(r.before), q(r.after), q(r.delta), q(r.attributed), q(r.unattributed),
      r.reconciles && !(r.possible_new > 0) ? tx("yes") : tx("no"), q(r.exposure), r.possible_new || ""]));
  }
  return out.join("\n") + "\n";
}
