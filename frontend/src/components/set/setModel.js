// The set — pure helpers behind components/set/* (no React, no DOM): status marks, checklist progress, the
// revision-cloud outline, delta wording, stamp tones and the roving-focus arithmetic the keyboard handlers share.
// Kept pure so scripts/test_set_components.mjs can pin them in node.
import { tx } from "../../i18n/index.js";

/** Stage status as a drawing index marks it. Order is the order a stage moves through. */
export const STATUSES = Object.freeze(["none", "progress", "done", "needs"]);

// i18n: translate values
const STATUS_META = Object.freeze({
  none: { glyph: "○", word: "Not started", tone: "muted" },
  progress: { glyph: "◐", word: "In progress", tone: "ink" },
  done: { glyph: "●", word: "Done", tone: "accent" },
  needs: { glyph: "△", word: "Needs you", tone: "needs" },
});

// Words people and older callers use for the same four states.
const STATUS_ALIASES = Object.freeze({
  "": "none", todo: "none", "not-started": "none", not_started: "none", empty: "none", pending: "none",
  started: "progress", "in-progress": "progress", in_progress: "progress", partial: "progress", draft: "progress",
  complete: "done", completed: "done", ready: "done", reviewed: "done", ok: "done",
  attention: "needs", warn: "needs", warning: "needs", blocked: "needs", review: "needs", "needs-review": "needs",
});

/** Any status word → one of STATUSES (unknown → "none", never throws). */
export function normalizeStatus(status) {
  const key = String(status ?? "").trim().toLowerCase();
  if (STATUS_META[key]) return key;
  return STATUS_ALIASES[key] || "none";
}

/** Count shown beside a mark: a positive whole number, else null. */
export function markCount(count) {
  const n = Number(count);
  return Number.isFinite(n) && n > 0 ? Math.round(n) : null;
}

/**
 * Everything a status mark needs: its glyph, tone and the words a screen reader hears.
 * statusMeta("needs", 3) → { status: "needs", glyph: "△", tone: "needs", count: 3, label: "Needs you: 3" }
 */
export function statusMeta(status, count) {
  const s = normalizeStatus(status);
  const meta = STATUS_META[s];
  const n = markCount(count);
  const word = tx(meta.word);
  const label = n != null && s === "needs" ? `${word}: ${n}` : word;
  return { status: s, glyph: meta.glyph, tone: meta.tone, count: n, word: meta.word, label };
}

/** Sheet numbers read 00, 01, … 10 like a drawing index; strings pass through untouched. */
export function sheetNumber(n) {
  if (typeof n === "string") return n;
  const v = Math.max(0, Math.floor(Number(n) || 0));
  return v < 10 ? `0${v}` : String(v);
}

/**
 * Setup checklist progress. An item counts only when `done` is strictly true (a count still to do keeps it open).
 * → { done, total, remaining, fraction (0..1), percent (0..100, whole), next (first open item or null), complete }
 */
export function checklistProgress(items) {
  const list = Array.isArray(items) ? items.filter(Boolean) : [];
  const total = list.length;
  const done = list.filter((it) => it.done === true).length;
  const fraction = total ? done / total : 0;
  const next = list.find((it) => it.done !== true) || null;
  return { done, total, remaining: total - done, fraction, percent: Math.round(fraction * 100), next, complete: total > 0 && done === total };
}

/** "3 of 8 done" / "All 8 done" / "Nothing to set up". */
export function checklistSummary(items) {
  const p = checklistProgress(items);
  if (!p.total) return tx("Nothing to set up");
  if (p.complete) return p.total === 1 ? "Done" : tx("All {{total}} done", { total: p.total });
  return tx("{{done}} of {{total}} done", { done: p.done, total: p.total });
}

/**
 * The words behind a delta triangle. `changes` is a string or a list of short phrases.
 * deltaLabel(2, ["takeoff moved 412 → 447 SF", "price changed"]) →
 *   "Changed since reviewed: takeoff moved 412 → 447 SF; price changed"
 */
export function deltaLabel(count, changes, since = "reviewed") {
  const list = (Array.isArray(changes) ? changes : changes ? [changes] : []).map((c) => String(c).trim()).filter(Boolean);
  const head = since && since !== "reviewed" ? tx("Changed since {{since}}", { since }) : tx("Changed since reviewed");
  if (list.length) return `${head}: ${list.join("; ")}`;
  const n = markCount(count);
  return n ? `${head}: ${n} ${n === 1 ? tx("change") : tx("changes")}` : head;
}

/** Decisive states and the tone their stamp is inked in. Teal for a decision in our favour, ink otherwise. */
const STAMP_TONES = Object.freeze({ reviewed: "accent", approved: "accent", won: "accent", sent: "ink", lost: "muted", void: "muted" });
export function stampTone(kind, tone) {
  if (tone) return tone;
  return STAMP_TONES[String(kind ?? "").trim().toLowerCase()] || "ink";
}

const r2 = (v) => Math.round(v * 100) / 100;

/**
 * A revision cloud: scalloped arcs walking clockwise round a rectangle, every arc bulging outward.
 * The rectangle is (pad, pad) → (pad + width, pad + height) so the scallops stay inside a box
 * (width + 2·pad) × (height + 2·pad). `scallop` is the target chord length; each edge gets a whole
 * number of equal arcs so the corners always land on an arc end.
 */
export function cloudPath(width, height, { pad = 8, scallop = 18, bulge = 0.62 } = {}) {
  const w = Number(width), h = Number(height);
  if (!(w > 0) || !(h > 0)) return "";
  const target = Math.max(6, Number(scallop) || 18);
  const x0 = pad, y0 = pad, x1 = pad + w, y1 = pad + h;
  const corners = [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]];
  let d = `M${r2(x0)} ${r2(y0)}`;
  for (let i = 0; i < 4; i++) {
    const [ax, ay] = corners[i], [bx, by] = corners[i + 1];
    const len = Math.hypot(bx - ax, by - ay);
    const n = Math.max(1, Math.round(len / target));
    const chord = len / n;
    const radius = r2(chord * bulge);
    for (let k = 1; k <= n; k++) {
      const x = ax + ((bx - ax) * k) / n, y = ay + ((by - ay) * k) / n;
      d += ` A${radius} ${radius} 0 0 1 ${r2(x)} ${r2(y)}`;
    }
  }
  return `${d} Z`;
}

/** How far an arc of chord c (radius c·bulge) stands off its edge — what `pad` must cover. */
export function cloudBulge(scallop = 18, bulge = 0.62) {
  const c = Number(scallop) || 18, r = c * bulge;
  return r - Math.sqrt(Math.max(0, r * r - (c / 2) ** 2));
}

/**
 * Roving focus: the index a key moves to in a list of `length` items, or null for keys it ignores.
 * Vertical lists use Arrow Up/Down; horizontal (tabs) use Arrow Left/Right. Both wrap; Home/End jump.
 */
export function rovingIndex(current, key, length, orientation = "vertical") {
  if (!(length > 0)) return null;
  const prev = orientation === "horizontal" ? "ArrowLeft" : "ArrowUp";
  const next = orientation === "horizontal" ? "ArrowRight" : "ArrowDown";
  const i = Number.isInteger(current) && current >= 0 && current < length ? current : -1;
  if (key === next) return i < 0 ? 0 : (i + 1) % length;
  if (key === prev) return i < 0 ? length - 1 : (i - 1 + length) % length;
  if (key === "Home") return 0;
  if (key === "End") return length - 1;
  return null;
}

/** Title-block tone for a readiness count: everything ready → accent, anything open → needs. */
export function readinessTone(done, total) {
  const d = Number(done) || 0, t = Number(total) || 0;
  if (!t) return "muted";
  return d >= t ? "accent" : "needs";
}

/** Days until a due date (whole days, local midnight to midnight); negative once past. Null for bad input. */
export function daysUntil(due, now = new Date()) {
  const d = due instanceof Date ? due : new Date(due);
  if (Number.isNaN(d.getTime())) return null;
  const a = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
  const b = Date.UTC(d.getFullYear(), d.getMonth(), d.getDate());
  return Math.round((b - a) / 86400000);
}

/** "today" · "tomorrow" · "in 14 days" · "2 days late". */
export function countdownWords(days) {
  if (days == null || !Number.isFinite(days)) return "";
  if (days === 0) return "today";
  if (days === 1) return "tomorrow";
  if (days === -1) return tx("1 day late");
  return days > 0 ? tx("in {{days}} days", { days }) : tx("{{v1}} days late", { v1: -days });
}
