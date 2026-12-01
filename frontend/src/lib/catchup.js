// "Since you left" (backend collab/catchup.py): the pure parts — how a catch-up reads as rows, the dollar and quantity
// wording, when a dismissed panel comes back, where a changed region sits on the screen, and the one visit per project
// open that every catch-up read waits for. No React here, so scripts/test_catchup.mjs covers all of it.
import { formatMoney } from "./displayFormat.js";
import { plural } from "./vocabulary.js";
import { tx } from "../i18n/index.js";

const MINUS = "−";

/** "+$1,240" / "−$310" / "±$0"; whole dollars (a catch-up is a glance, the estimate has the cents). */
export function signedMoney(n, currency = "USD") {
  if (n == null || !Number.isFinite(Number(n))) return "";
  const v = Math.round(Number(n));
  if (v === 0) return "±" + formatMoney(0, currency).replace(/\.00$/, "");
  const text = formatMoney(Math.abs(v), currency).replace(/\.00$/, "");
  return (v > 0 ? "+" : MINUS) + text;
}

const num = (v) => (v == null ? "" : Number(v).toLocaleString("en-US", { maximumFractionDigits: 2 }));

/** One changed quantity in words: "490 → 620 sf", "new · 620 sf", "removed (was 490 sf)". */
export function qtyChange(line) {
  const unit = line.unit ? ` ${line.unit}` : "";
  if (line.new || line.before_qty == null) return tx("new · {{num}}{{unit}}", { num: num(line.after_qty), unit });
  if (line.removed || line.after_qty == null) return tx("removed (was {{num}}{{unit}})", { num: num(line.before_qty), unit });
  return `${num(line.before_qty)} → ${num(line.after_qty)}${unit}`;
}

/** Who did it, short: "Pat Manager", "Pat Manager and Lee Lead", "Pat Manager and 2 others". */
export function byline(names = []) {
  const list = [...new Set(names.filter(Boolean))];
  if (!list.length) return "";
  if (list.length === 1) return list[0];
  if (list.length === 2) return `${list[0]} and ${list[1]}`;
  return tx("{{v1}} and {{v2}} others", { v1: list[0], v2: list.length - 1 });
}

/** What tells apart estimate lines that share a name (FINAL2: two catch-up rows both read "Duplex receptacle 20A" —
 * the material line and the labor line). Per line: "" when its name is unique, else whichever of category (Material /
 * Labor …), cost code and unit price differ within its namesakes, joined by " · " — and "line 2 of 3" when nothing does. */
export function lineDetails(lines = []) {
  const out = lines.map(() => "");
  const byName = new Map();
  lines.forEach((line, index) => { const name = String(line?.item ?? ""); byName.set(name, [...(byName.get(name) || []), index]); });
  const words = (value) => { const text = String(value || "").replace(/_/g, " ").trim(); return text ? text[0].toUpperCase() + text.slice(1) : ""; };
  const price = (line) => { const v = line?.after_unit_price ?? line?.frozen_unit_price ?? line?.unit_price; return Number.isFinite(Number(v)) && v != null ? `${formatMoney(Number(v))}/${line.unit || "ea"}` : ""; };
  const facets = [(line) => words(line?.category), (line) => (line?.cost_code ? `code ${line.cost_code}` : ""), price];
  for (const indexes of byName.values()) {
    if (indexes.length < 2) continue;
    const parts = indexes.map(() => []);
    for (const facet of facets) {
      const values = indexes.map((index) => facet(lines[index]));
      if (new Set(values).size > 1) values.forEach((value, k) => { if (value) parts[k].push(value); });
    }
    indexes.forEach((index, k) => { out[index] = parts[k].join(" · ") || `line ${k + 1} of ${indexes.length}`; });
  }
  return out;
}

/** Sections in reading order, each bounded to `limit` rows with how many more there are. Empty sections drop out. */
export function sections(data, limit = 3) {
  if (!data || data.empty) return [];
  const out = [];
  const cut = (items, total) => ({ items: items.slice(0, limit), more: Math.max(0, (total ?? items.length) - Math.min(limit, items.length)) });
  const q = data.quantities || {};
  if (q.lines_total) {
    const flat = (q.groups || []).flatMap((g) => g.lines.map((l) => ({ ...l, trade: g.trade })));
    const details = lineDetails(flat);
    const rows = flat.map((l, i) => (details[i] ? { ...l, detail: details[i] } : l));
    out.push({ id: "quantities", title: tx("Quantities"), note: (q.groups || []).length > 1 ? (q.groups || []).map((g) => `${g.trade} ${signedMoney(g.cost_delta, q.currency)}`).join(" · ") : "",
      ...cut(rows, q.lines_total) });
  }
  if (data.for_you?.total) out.push({ id: "for_you", title: tx("For you"), ...cut(data.for_you.items, data.for_you.total) });
  if (data.questions?.total) out.push({ id: "questions", title: tx("Questions"), ...cut(data.questions.items, data.questions.total) });
  if (data.review?.total) out.push({ id: "review", title: tx("Waiting for review"), ...cut(data.review.items, data.review.items.length) });
  if (data.addenda?.total) out.push({ id: "addenda", title: tx("Addenda"), ...cut(data.addenda.items, data.addenda.total) });
  if (data.people?.total) out.push({ id: "people", title: tx("Who worked on what"), ...cut(data.people.items, data.people.total) });
  return out;
}

/** The quantities section by trade (work-package names from the server, any trade), largest dollar move first,
 * each bounded to `limit` lines with the rest counted. */
export function tradeGroups(quantities, limit = 3) {
  return [...(quantities?.groups || [])]
    .sort((a, b) => Math.abs(b.cost_delta || 0) - Math.abs(a.cost_delta || 0))
    .map((g) => ({ trade: g.trade, cost_delta: g.cost_delta, total: g.total ?? g.lines.length,
      lines: ((details) => g.lines.slice(0, limit).map((l, i) => (details[i] ? { ...l, detail: details[i] } : l)))(lineDetails(g.lines)), more: Math.max(0, (g.total ?? g.lines.length) - Math.min(limit, g.lines.length)) }));
}

/** The few rows the closed panel shows: what is addressed to you first, then the biggest dollar moves, then answered
 * questions, review, addenda. Each row keeps its section id so the panel renders it the section's way. */
export function keyRows(data, n = 4) {
  const all = sections(data, 99);
  const take = { for_you: 1, quantities: 2, questions: 1, review: 1, addenda: 1 };
  const rows = [], spare = [];
  for (const id of Object.keys(take)) {
    const s = all.find((x) => x.id === id);
    if (!s) continue;
    // an answered question is news; a new one is shown only if nothing better takes the room
    const items = id === "questions" ? [...s.items].sort((a, b) => (b.state === "answered") - (a.state === "answered")) : s.items;
    items.forEach((item, i) => (i < take[id] ? rows : spare).push({ section: id, item }));
  }
  return [...rows, ...spare.filter((r) => r.section === "quantities"), ...spare.filter((r) => r.section !== "quantities")].slice(0, n);
}

/** The one-line canvas strip: the headline, plus what is tinted on this sheet. */
/** The changed areas a sheet shows: only while the project catch-up has something for this person (not empty, not
 *  read). A teammate who never left (FINAL3 run: Sam on A121) or who has caught up is shown no "Since you left" — the
 *  same away rule as the project catch-up, never a second idea of it. */
export function sheetRegionsShown(news, regions) {
  return news && !news.empty && Array.isArray(regions) ? regions : [];
}

export function stripText(data, regions = 0) {
  const head = data && !data.empty ? String(data.headline || "") : "";
  const here = regions ? `${plural(regions, "area")} changed on this sheet` : "";
  return [here, head.replace(/\.$/, "")].filter(Boolean).join(" · ");
}

// ── dismissal: hidden for what was read; anything newer brings it back ──────────────────────────────────────────
export const dismissKey = (pid) => `otp-catchup-dismissed:${pid}`;
export function isDismissed(stored, data) {
  const seq = Number(stored);
  return !!data && Number.isFinite(seq) && seq >= Number(data.seq);
}

// ── geometry: a changed region's box on the sheet → the screen ───────────────────────────────────────────────────
/** box = [x0,y0,x1,y1] in 0..1 sheet coordinates; panel = {xOffset, img:{w,h}}; transform = {x,y,scale}. */
export function tintRect(box, panel, transform, pad = 4) {
  if (!box || !panel?.img?.w || !panel?.img?.h || !transform) return null;
  const [x0, y0, x1, y1] = box;
  const left = transform.x + (panel.xOffset + x0 * panel.img.w) * transform.scale - pad;
  const top = transform.y + y0 * panel.img.h * transform.scale - pad;
  const width = (x1 - x0) * panel.img.w * transform.scale + pad * 2;
  const height = (y1 - y0) * panel.img.h * transform.scale + pad * 2;
  if (!(width > 0 && height > 0)) return null;
  const r = (v) => Math.round(v * 100) / 100;   // whole hundredths of a pixel: steady under float noise
  return { left: r(left), top: r(top), width: r(width), height: r(height) };
}

/** Count tinted regions by kind of change, for the strip's tooltip: {added, changed, removed}. */
export function regionCounts(regions = []) {
  const out = { added: 0, changed: 0, removed: 0 };
  for (const r of regions) if (out[r.change] != null) out[r.change] += 1;
  return out;
}

// ── visits: one per project open; every catch-up read waits for it ───────────────────────────────────────────────
const visits = new Map();
/** Record the visit once per project per page load (the heartbeat keeps it alive). post() returns a promise. */
export function visitOnce(pid, post) {
  if (!visits.has(pid)) {
    const p = Promise.resolve().then(post).catch((e) => { visits.delete(pid); throw e; });
    visits.set(pid, p);
  }
  return visits.get(pid);
}
export function forgetVisit(pid) { visits.delete(pid); }

/** Heartbeat while the page is visible. Returns stop(). timer/visible are injectable for tests. */
export function heartbeat(fn, { interval = 120000, visible = () => typeof document === "undefined" || !document.hidden,
  every = (f, ms) => setInterval(f, ms), stop = (t) => clearInterval(t) } = {}) {
  const t = every(() => { if (visible()) fn(); }, interval);
  return () => stop(t);
}
