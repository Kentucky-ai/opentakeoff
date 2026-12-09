// Quantity QA: the words and the small decisions behind the double-count guard (backend overlap_api / overlap_guard)
// and the QA review queue (backend collab/qa_api). Pure — node-testable (scripts/test_quantity_qa.mjs).
import { tx } from "../i18n/index.js";

const n0 = (v) => Math.round(Number(v) || 0).toLocaleString("en-US");
const n1 = (v) => {
  const x = Number(v) || 0;
  return Math.abs(x) >= 100 ? n0(x) : (Math.round(x * 10) / 10).toLocaleString("en-US");
};

/** "312 SF", "14.5 LF", "2 EA" — a quantity as the takeoff reads it. */
export function qtyText(quantity, unit) {
  return `${n1(quantity)} ${unit || ""}`.trim();
}

/** Whose measurement a pair side is, as the person reading it would say it: "your", "Dana's", "the AI draft's". */
export function whose(ref, me) {
  if (!ref) return "another";
  if (ref.author_id && me && ref.author_id === me) return "your";
  if (ref.author_id === "agent" || (!ref.author_name && ref.ai)) return tx("the AI draft's");
  const first = String(ref.author_name || "").trim().split(/\s+/)[0];
  if (!first) return tx("an earlier");
  return first.endsWith("s") ? `${first}'` : `${first}'s`;
}

const WHERE = {
  same_sheet: "",
  repeated_sheet: " (the same sheet number, another page)",
  superseded_revision: " (an earlier revision of the sheet)",
};

/** The warning at the moment of drawing: "Overlaps 312 SF of Dana's CPT-1 on A-201". */
export function overlapSentence(pair, me) {
  if (!pair) return "";
  const other = pair.older || {};
  const verb = pair.kind === "count" ? "Sits on" : pair.kind === "area" ? "Overlaps" : "Runs along";
  const what = pair.kind === "count" ? `${pair.quantity === 1 ? "" : `${n0(pair.quantity)} of `}${whose(other, me)} ${other.tag || "marks"}`
    : `${qtyText(pair.quantity, pair.unit)} of ${whose(other, me)} ${other.tag || "takeoff"}`;
  return `${verb} ${what} on ${other.sheet_label || tx("this sheet")}${WHERE[pair.where] || ""}`;
}

/** Why the pair is the same work, in one short clause — built from the condition's own measure kind, tag and trade
 *  (the backend's trade catalog label), the same words for every trade. */
export function overlapReason(pair) {
  if (!pair) return "";
  const tag = pair.newer?.tag || pair.older?.tag || "this condition";
  const trade = pair.newer?.trade || pair.older?.trade || "";
  if (pair.reason === "same_condition") {
    // a warning, not a sure double count (backend overlap_guard TAG_RADIUS_PAGE / same schedule tag)
    if (pair.kind === "count" && pair.possible === "same_tag") return `Possible double count: two ${tag} counts at tag ${pair.tag || ""}`.trim();
    if (pair.kind === "count" && pair.possible) return tx("Possible double count: two {{tag}} counts a tag's width apart (or a pair's two leaves?)", { tag });
    return pair.kind === "count" ? tx("Two counts of {{tag}} at the same spot", { tag })
      : pair.kind === "area" ? tx("{{tag}} measured twice over the same area", { tag })
      : pair.kind === "wall" ? tx("Two wall runs of {{tag}} coincide", { tag }) : tx("Two runs of {{tag}} coincide", { tag });
  }
  if (pair.reason === "same_item") {
    const a = pair.older?.tag, b = pair.newer?.tag;
    return a && b && a !== b ? tx("One item under two conditions ({{a}} and {{b}})", { a, b }) : tx("{{tag}} under two conditions", { tag });
  }
  const of = trade ? `${trade.toLowerCase()} ` : "same-trade ";
  return pair.kind === "area" ? tx("Two {{of}}area takeoffs overlap", { of }) : tx("Two {{of}}runs of the same kind coincide", { of });
}

/** A takeoff the slip-sheet carried across a revision: "Carried from A2.1 · check after revision" (never "AI draft"). */
export function carriedLabel(ref) {
  const from = String(ref?.carried_from || "").replace(/\.pdf(#\d+)?$/i, (m, p) => p || "");
  return tx("Carried from {{from}} · check after revision", { from: from || tx("the earlier sheet") });
}

/** One line for a list row: "CPT-1 · 312 SF · A-201 · Dana and Sam". */
export function overlapRow(pair, me) {
  const a = pair.older || {}, b = pair.newer || {};
  const people = [...new Set([b, a].map((r) => (whose(r, me) === "your" ? "You" : r.author_name || (r.ai ? tx("AI draft")
    : r.revision_check ? carriedLabel(r) : ""))).filter(Boolean))];
  return {
    title: b.tag === a.tag ? b.tag || tx("Takeoff") : `${b.tag || "Takeoff"} over ${a.tag || "takeoff"}`,
    qty: qtyText(pair.quantity, pair.unit),
    sheet: b.sheet_label === a.sheet_label || !a.sheet_label ? b.sheet_label || "" : `${b.sheet_label} and ${a.sheet_label}`,
    people: people.join(" and "),
  };
}

/** "3 possible double counts · 412 SF, 18 LF · about $1,830 at cost" — money via the caller's formatter. */
export function overlapSummary(summary, money = (v) => `$${n0(v)}`) {
  if (!summary || !summary.open) return "";
  const units = Object.entries(summary.by_unit || {}).filter(([, v]) => v > 0).sort(([a], [b]) => a.localeCompare(b))
    .map(([u, v]) => qtyText(v, u)).join(", ");
  const usd = summary.usd_at_risk > 0 ? `about ${money(summary.usd_at_risk)} at cost` : "";
  return [`${summary.open} possible double count${summary.open === 1 ? "" : "s"}`, units, usd].filter(Boolean).join(" · ");
}

/** The pair a just-drawn shape should warn about first: the biggest open one. */
export function warningFor(pairs, shapeIds) {
  const ids = new Set(shapeIds || []);
  return (pairs || []).filter((p) => p.status !== "intentional" && p.status !== "pending" && ids.has(p.newer?.shape_id))
    .sort((a, b) => (b.quantity * (b.unit === "EA" ? 10 : 1)) - (a.quantity * (a.unit === "EA" ? 10 : 1)))[0] || null;
}

/** The fields the check needs from a canvas shape (no vectors or text spans riding along). */
export function checkShape(s) {
  if (!s || !s.id || !s.sheet_id || !s.condition_id || !Array.isArray(s.verts_norm)) return null;
  const out = { id: s.id, sheet_id: s.sheet_id, condition_id: s.condition_id, measure_role: s.measure_role || "floor_area", verts_norm: s.verts_norm };
  if (s.verts_norm_holes?.length) out.verts_norm_holes = s.verts_norm_holes;
  if (s.computed) out.computed = s.computed;
  if (s.cuts_shape_id) out.cuts_shape_id = s.cuts_shape_id;
  return out;
}

/** Roles the guard measures; a deduct or a markup is never checked. */
export const CHECKED_ROLES = new Set(["floor_area", "linear", "surface_area", "count"]);

// ── geometry for the overlay ────────────────────────────────────────────────────────────────────────────────────
/** A page-fraction point to screen px for one panel ({xOffset, img:{w,h}}) under the canvas transform {x,y,scale}. */
export function toScreen([x, y], panel, tf) {
  return [tf.x + (panel.xOffset + x * panel.img.w) * tf.scale, tf.y + y * panel.img.h * tf.scale];
}

/** The focus walk the canvas already understands (lib/decisionFocus.js spots): one spot per pair, on the newer side. */
export function focusFor(pairs, i = 0, title = "Possible double counts") {
  const spots = (pairs || []).filter((p) => p.region?.box && p.region?.sheet_id).map((p) => ({
    sheet_id: p.region.sheet_id, label: p.newer?.sheet_label || "", title: `${p.newer?.tag || ""} · ${qtyText(p.quantity, p.unit)}`,
    box: p.region.box, hl: [p.region.box],
  }));
  if (!spots.length) return null;
  return { q: "double-counts", n: spots.length, title, spots, i: Math.max(0, Math.min(i, spots.length - 1)), kind: "Review" };
}

// ── the QA queue ─────────────────────────────────────────────────────────────────────────────────────────────────
const SEV = { high: 0, medium: 1, low: 2 };

/** Waiting on me first, then overdue, then severity, then the soonest due; closed last. */
export function qaSort(items, me) {
  const live = (i) => i.status === "open" || i.status === "resolved";
  const myMove = (i) => (i.status === "open" && i.assignee === me) || (i.status === "resolved" && i.can?.approve && !i.approve_note);
  return [...(items || [])].sort((a, b) => (live(b) - live(a)) || (myMove(b) - myMove(a)) || ((b.overdue ? 1 : 0) - (a.overdue ? 1 : 0))
    || ((SEV[a.severity] ?? 3) - (SEV[b.severity] ?? 3)) || String(a.due_at || "9").localeCompare(String(b.due_at || "9"))
    || String(b.created_at || "").localeCompare(String(a.created_at || "")));
}

/** What the flag is waiting for, in words. */
export function qaStatus(item) {
  if (!item) return "";
  if (item.status === "open") return item.overdue ? "Overdue" : "Open";
  if (item.status === "resolved") return item.needs_independent ? tx("Needs an independent approval") : tx("Waiting for approval");
  if (item.status === "approved") return "Approved";
  return "Withdrawn";
}

/** "Due today 5:00 PM", "Due Tue 9:00 AM", "Overdue by 3 h", "No due time". */
export function dueText(due, now = new Date()) {
  if (!due) return tx("No due time");
  const d = new Date(due);
  if (Number.isNaN(d.getTime())) return tx("No due time");
  const diff = d.getTime() - now.getTime();
  const time = d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
  if (diff < 0) {
    const h = Math.round(-diff / 3600000);
    return h < 1 ? "Overdue" : h < 48 ? tx("Overdue by {{h}} h", { h }) : tx("Overdue by {{v12}} days", { v12: Math.round(h / 24) });
  }
  const sameDay = d.toDateString() === now.toDateString();
  const tomorrow = new Date(now.getTime() + 86400000).toDateString() === d.toDateString();
  if (sameDay) return tx("Due today {{time}}", { time });
  if (tomorrow) return tx("Due tomorrow {{time}}", { time });
  if (diff < 6 * 86400000) return tx("Due {{localeDateString}} {{time}}", { localeDateString: d.toLocaleDateString("en-US", { weekday: "short" }), time });
  return tx("Due {{localeDateString}}", { localeDateString: d.toLocaleDateString("en-US", { month: "short", day: "numeric" }) });
}

/** The default due time a new flag offers: 5 PM on the next working day, local time. */
export function defaultDue(now = new Date()) {
  const d = new Date(now.getTime());
  d.setDate(d.getDate() + 1);
  while (d.getDay() === 0 || d.getDay() === 6) d.setDate(d.getDate() + 1);
  d.setHours(17, 0, 0, 0);
  return d;
}

/** A datetime-local input value for a Date ("2026-11-02T17:00"). */
export function localInput(d) {
  const p = (v) => String(v).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
}

/** The first `limit` rows and how many more there are — the Overview never grows without bound. */
export function bounded(items, limit = 5) {
  const list = items || [];
  return { shown: list.slice(0, limit), more: Math.max(0, list.length - limit) };
}

/** Pins for the panels on screen: an open or waiting flag whose shape is on one of them, at the shape's centre. */
export function qaPins(items, panels) {
  const keys = new Set((panels || []).map((p) => p.key));
  return (items || []).filter((i) => (i.status === "open" || i.status === "resolved") && i.target?.kind === "shape"
    && !i.target.gone && Array.isArray(i.target.at) && keys.has(i.target.sheet_id));
}

/** Where the double-count card goes (drywall trade test, coordinator 4): docked bottom-right with the scale cards (the
 *  canvas's float zone), never beside the overlap, where it sat over the next click while tracing quickly. The overlap
 *  itself stays highlighted on the sheet. Without the dock (a layer used outside the canvas) the same corner. */
export function warnCardPlacement(hasDock) {
  return hasDock ? { dock: true, style: null } : { dock: false, style: { right: 16, bottom: 76 } };
}
