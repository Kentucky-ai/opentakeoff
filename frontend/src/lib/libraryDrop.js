// The Library drop box's pure parts (docs/library-import/design.md §1): which dropped files are taken, the one-line
// headline, the "Need a look" fixes as the changes the server's /rows endpoint takes, rows grouped by trade, and what a
// learned group holds. No React, no fetches: scripts/test_library_drop.mjs pins it.
import { parseAmountText } from "./numericInput.js";
import { tradeLabelText } from "./tradeWords.js";
import { formatMoney, formatUnitMoney } from "./displayFormat.js";
import { tx, appLocale } from "../i18n/index.js";

export const DROP_EXTENSIONS = [".xlsx", ".xls", ".xlsm", ".ods", ".csv", ".tsv", ".txt", ".iif", ".pdf", ".docx", ".png", ".jpg", ".jpeg", ".heic", ".webp", ".tif", ".tiff", ".otprices", ".json"];
export const DROP_ACCEPT = DROP_EXTENSIONS.join(",");

const extOf = (name) => { const m = /\.[^.\\/]+$/.exec(String(name || "").toLowerCase()); return m ? m[0] : ""; };

export const MAX_DROPPED = 300;   // files taken from one drop (a folder of folders is easily thousands)
const JUNK_NAMES = new Set([".ds_store", "thumbs.db", "desktop.ini", "ehthumbs.db"]);
/** Hidden and system files: dot files, Office lock files (~$…), Thumbs.db, and anything inside a hidden or __MACOSX folder. */
export function isJunkPath(path) {
  const parts = String(path || "").split("/").filter(Boolean);
  if (!parts.length) return true;
  const name = parts.at(-1).toLowerCase();
  return JUNK_NAMES.has(name) || name.startsWith(".") || name.startsWith("~$") || parts.slice(0, -1).some((d) => d.startsWith(".") || d === "__MACOSX");
}

/** A dropped or picked file as { file, path }: the path is the folder-relative one ("Old Bids/scan0017.pdf") when it has one. */
export const toEntry = (x) => (x && x.file ? x : { file: x, path: (x && (x.webkitRelativePath || x.name)) || "" });

/** Split dropped or picked files (Files or { file, path } entries) into those the box reads, the names it cannot read,
 *  and how many were hidden or system files (left out silently). At most MAX_DROPPED are taken; `over` counts the rest. */
export function splitDropped(files) {
  const ok = [], skipped = [];
  let junk = 0;
  for (const raw of Array.from(files || [])) {
    const e = raw && toEntry(raw);
    if (!e || !e.file || !e.file.name) { if (raw) skipped.push(e || raw); continue; }
    if (isJunkPath(e.path || e.file.name)) { junk++; continue; }
    (DROP_EXTENSIONS.includes(extOf(e.file.name)) ? ok : skipped).push(e);
  }
  return { ok: ok.slice(0, MAX_DROPPED), skipped, junk, over: Math.max(0, ok.length - MAX_DROPPED) };
}

/** Everything in a drop, folders included, as [{ file, path }] (browser DataTransfer: webkitGetAsEntry). Hidden folders and
 *  files are not entered. Stops reading once more than `cap` files are found. The entries are taken before the first await
 *  (the browser empties the drop's items after the event). */
export async function readDropped(dt, cap = MAX_DROPPED) {
  const items = Array.from(dt?.items || []);
  const roots = items.map((it) => (it.kind === "file" && typeof it.webkitGetAsEntry === "function" ? it.webkitGetAsEntry() : null));
  if (!roots.some(Boolean)) return Array.from(dt?.files || []).map(toEntry);
  const out = [];
  const fileOf = (entry) => new Promise((resolve) => entry.file(resolve, () => resolve(null)));
  const list = (reader) => new Promise((resolve) => reader.readEntries(resolve, () => resolve([])));
  async function walk(entry, prefix) {
    if (!entry || out.length > cap) return;
    const path = prefix + entry.name;
    if (entry.isFile) {
      if (isJunkPath(path)) return;
      const file = await fileOf(entry);
      if (file) out.push({ file, path });
    } else if (entry.isDirectory) {
      if (entry.name.startsWith(".") || entry.name === "__MACOSX") return;
      const reader = entry.createReader();
      for (let batch = await list(reader); batch.length && out.length <= cap; batch = await list(reader)) {
        for (const child of batch) await walk(child, `${path}/`);
      }
    }
  }
  for (const root of roots) await walk(root, "");
  return out;
}

export const plural = (n) => (Number(n) === 1 ? "" : "s");

/** The headline numbers: "Found 412 items across 6 trades. 9 need a look." */
export function headlineOf(drop) {
  const t = drop?.totals || {};
  const items = Number(t.items ?? (drop?.rows || []).length) || 0;
  const trades = Number(t.trades ?? (t.by_trade || []).length) || 0;
  const needLook = Number(t.need_look ?? (drop?.rows || []).filter((r) => (r.look || []).length).length) || 0;
  return { items, trades, needLook, files: Number(t.files ?? (drop?.files || []).length) || 0 };
}

/** What a drop found beside its items: labor rates (not left out) and paid prices. `nothing` when it found none of
 *  the three, so "nothing reads as a price list" is said only then (a labor-rates file found 0 items and 4 rates). */
export function foundOf(drop) {
  const items = headlineOf(drop).items;
  const labor = (drop?.labor || []).filter((l) => l && l.state !== "skip").length;
  const paid = (drop?.paid || []).length;
  return { items, labor, paid, nothing: items + labor + paid === 0 };
}

/** A row waits for a look when it carries a `look`, has not been looked at and is not already left out. */
export const needsLook = (row) => !!row && (row.look || []).length > 0 && !row.looked && row.state !== "skip";

/** Rows that need a look, in file order. Rows already looked at (or left out) are not in the list. */
export const lookRows = (drop) => (drop?.rows || []).filter(needsLook);

/** A fix from the server is an action word ("use", "new", "keep", "skip", "cost") or an object { action, label?, item_id?, ... }. */
export function normalizeFix(fix) {
  if (typeof fix === "string") return { action: fix };
  if (fix && typeof fix === "object" && fix.action) return { ...fix };
  return null;
}

/** The buttons of a row: the actions of its looks' `fixes`, each once, in the order given. "cost" carries the look's pct;
 *  "use" carries the matched Library item's id. */
export function lookFixes(row) {
  const out = [];
  for (const look of row?.look || []) {
    for (const raw of look.fixes || []) {
      const f = normalizeFix(raw);
      if (!f || out.some((x) => x.action === f.action)) continue;
      if (f.action === "cost" && f.pct == null && Number.isFinite(Number(look.pct))) f.pct = Number(look.pct);
      if (f.action === "use" && !f.item_id && row.match?.item_id) f.item_id = row.match.item_id;
      out.push(f);
    }
  }
  return out;
}

/** The change one fix button sends for a row: { key, action, item_id? } (label and pct are the button's, not the server's). */
export function fixChange(row, fix) {
  const f = normalizeFix(fix);
  if (!f) return null;
  const { label, pct, ...rest } = f;   // eslint-disable-line no-unused-vars
  if (rest.action === "use" && !rest.item_id && row.match?.item_id) rest.item_id = row.match.item_id;
  return { key: row.key, ...rest };
}

/** The cost a price becomes when a markup of pct percent is taken out of it, or null. */
export function costWithout(unitCost, pct) {
  const v = Number(unitCost), p = Number(pct);
  if (unitCost == null || !Number.isFinite(v) || !Number.isFinite(p) || p <= -100) return null;
  return Math.round((v / (1 + p / 100)) * 10000) / 10000;
}

/** What "Need a look" shows: rows with one reason that share it (the look's `why`), across files, become one group with
 *  the reason once and group buttons; rows with several reasons, and reasons only one row has, stay single rows. Group
 *  buttons are that reason's own fixes every row offers, except "use" (each row has its own Library item). */
export function lookItems(drop) {
  const files = drop?.files || [];
  const fileName = (r) => (files.find((f) => f.index === r.file) || files[r.file] || {}).name || "";
  const buckets = new Map();
  const order = [];
  for (const r of lookRows(drop)) {
    const key = r.look.length === 1 ? `why|${r.look[0].why || ""}` : `row|${r.key}`;
    if (!buckets.has(key)) { buckets.set(key, []); order.push(key); }
    buckets.get(key).push(r);
  }
  const ownFixes = (r) => (r.look[0].fixes || []).map(normalizeFix).filter(Boolean);
  return order.map((key) => {
    const rows = buckets.get(key);
    const first = rows[0], look = first.look[0];
    if (rows.length < 2) return { kind: "row", key, row: first, fileName: fileName(first) };
    const fixes = ownFixes(first).filter((f) => f.action !== "use" && rows.every((r) => ownFixes(r).some((g) => g.action === f.action)));
    const names = [...new Set(rows.map(fileName))];
    return { kind: "group", key, title: look.title || "", text: look.text || "", fileName: names.length === 1 ? names[0] : "",
             fileNames: names.length > 1, rows: rows.map((r) => ({ ...r, fileName: fileName(r) })), fixes, pct: Number(look.pct) || null };
  });
}

/** The first `limit` rows of lookItems() (a group cut short keeps its head and its first rows), and how many rows that
 *  is: the rows waiting for a look after an Accept sit above the Items list, so only the first few show until "Show
 *  more" (final walk 2026-12-15: a long waiting list pushed the Items list off the screen). */
export function firstLooks(items, limit) {
  const out = [];
  let shown = 0;
  for (const it of items || []) {
    if (shown >= limit) break;
    if (it.kind !== "group") { out.push(it); shown += 1; continue; }
    const rows = it.rows.slice(0, limit - shown);
    out.push(rows.length === it.rows.length ? it : { ...it, rows, allRows: it.rows });   // a group's fix still settles all of it
    shown += rows.length;
  }
  return { items: out, shown };
}

/** How a stored drop comes back when the Library opens again (a reload, another browser): "reading" and "review" for
 *  a drop not accepted yet, "held" for an accepted one with rows still waiting for a look, "" when nothing is open. */
export function resumeAs(drop) {
  if (!drop?.id) return "";
  if (drop.status === "reading") return "reading";
  if (drop.status === "ready") return "review";
  if (drop.status === "accepted" && lookRows(drop).length) return "held";
  return "";
}

/** An open drop found on load (a reload, another browser, or one stranded mid-read) waits as its own notice above the
 *  items: it never takes the Library over by itself (tester 2026-12-15: a pending drop that never finished hid the whole
 *  items list until it was cancelled). {how, files, items, reading} for a drop being read or in review; null otherwise
 *  (rows held after an Accept come back as the done banner, which never hides the list). */
export function pendingDrop(drop) {
  const how = resumeAs(drop);
  if (how !== "reading" && how !== "review") return null;
  const files = (drop.files || []).map((f) => f?.name).filter(Boolean);
  return { how, files, items: headlineOf(drop).items, reading: how === "reading" };
}

/** The review this tab is in, kept in its sessionStorage while a drop is open in it: the drop, the group the review shows
 *  ("need", "t:doors", …) and whether it was reopened from "Finish the rows". A reload in the middle of a review used to
 *  land on the drop box with only a "waiting for your review" notice (pendingDrop is for a drop found on load that this
 *  tab was not working on), so it read as lost and was dropped again (TTV walk 2026-12-15). */
const REVIEW_KEY = "ot.library.review";
export const reviewKept = {
  get(store) {
    try {
      const v = JSON.parse(store?.getItem(REVIEW_KEY) || "null");
      return v && typeof v.id === "string" && v.id ? { id: v.id, group: typeof v.group === "string" ? v.group : "", finishing: !!v.finishing } : null;
    } catch { return null; }
  },
  set(store, value) {
    try {
      if (value?.id) store?.setItem(REVIEW_KEY, JSON.stringify({ id: value.id, group: value.group || "", finishing: !!value.finishing }));
      else store?.removeItem(REVIEW_KEY);
    } catch { /* storage blocked */ }
  },
};

/** How a stored drop comes back on load, given the review this tab kept (reviewKept): this tab's own drop comes back
 *  where it was ("reading", "review", or "finishing" for the rows reopened after an Accept); an accepted drop with rows
 *  waiting is "held" (the done banner); any other open drop (another tab, another browser, an old one) is "pending", the
 *  notice that never takes the Library over; "" when nothing is open (a stopped, cancelled or undone drop). */
export function restoreAs(drop, kept) {
  const how = resumeAs(drop);
  if (!how) return "";
  const mine = !!kept?.id && kept.id === drop.id;
  if (how === "held") return mine && kept.finishing ? "finishing" : "held";
  return mine ? how : "pending";
}

/** The full-width flow's short hold on the sorted trades (components/library/LibraryDrop.jsx FlowView): it starts when
 *  a read finishes (reading → ready), keeps while the review is ready, and ends on any other phase. Its timer belongs to
 *  the hold itself, so a phase change during it can never leave the review (and its Accept) hidden. */
export function sortHolding(was, phase, holding) {
  if (was === "reading" && phase === "ready") return true;
  return phase === "ready" ? !!holding : false;
}

/** The review's group to open on: the one kept, while the review still has it; else the review's own first. */
export function reviewGroup(kept, groups, first) {
  return kept && groups.includes(kept) ? kept : first;
}

/** A grouped row's own buttons: its fixes when it has one the group's buttons do not offer ("Same item" for the
 *  Library item each "Close to …" row has), else none (the group's buttons answer it). */
export function rowFixes(group, row) {
  const own = lookFixes(row);
  const shared = new Set((group?.fixes || []).map((f) => f.action));
  return own.some((f) => !shared.has(f.action)) ? own : [];
}

/** The ticked-off inclusion and exclusion lines after one is ticked or cleared. */
export const withoutText = (list, text, keep) => {
  const rest = (list || []).filter((t) => t !== text);
  return keep ? rest : [...rest, text];
};

/** The change a typed price sends: { key, unit_cost }, or { error } for text that is not one clear amount. */
export function priceChange(row, text) {
  const value = parseAmountText(text);
  if (!Number.isFinite(value) || value < 0) return { error: true };
  return { key: row.key, unit_cost: value };
}

/** The saved price an update replaces, for "Update from …": with the saved unit when the row changes it ("$1.10/lb" when
 *  the file prices the item per SF), so a price per one unit is never read as a price per another. */
export function beforePrice(row, money) {
  const was = row?.before || {};
  const unit = String(was.unit || "");
  const price = money(was.unit_cost);
  return unit && unit.toLowerCase() !== String(row?.unit || "").toLowerCase() ? `${price}/${unit}` : price;
}

/** A look's own price field is shown when the row has a price to correct or none at all. */
export const priceEditable = (row) => row.state !== "skip";

/** Rows grouped by trade for "Items by trade": the server's by_trade order first (largest first), then any other trade,
 *  then rows with no trade. [{ trade, label, rows }] */
export function rowsByTrade(drop, otherLabel = "Other") {
  const rows = (drop?.rows || []).filter((r) => r.state !== "skip");
  const labels = new Map((drop?.totals?.by_trade || []).map((t) => [t.trade || "", t.label || t.trade || ""]));
  const groups = new Map();
  for (const t of labels.keys()) groups.set(t, []);
  for (const r of rows) {
    const t = r.trade || "";
    if (!groups.has(t)) groups.set(t, []);
    groups.get(t).push(r);
  }
  return [...groups.entries()].filter(([, list]) => list.length)
    .map(([trade, list]) => ({ trade, label: labels.get(trade) ? tradeLabelText(labels.get(trade)) : (trade || otherLabel), rows: list }));
}

/** What a file gave, in words, when the server sent no note of its own: "48 prices, 3 labor rates". */
export function countsNote(file, words) {
  const c = file?.counts || {};
  const parts = [];
  if (c.items) parts.push(`${c.items} ${words.price(c.items)}`);
  if (c.labor) parts.push(`${c.labor} ${words.labor(c.labor)}`);
  if (c.paid) parts.push(`${c.paid} ${words.paid(c.paid)}`);
  return parts.join(", ");
}

/** The groups under "Learned from your old bids", each with the line count and the key the server's `use` takes. */
export function learnedGroups(learned) {
  const l = learned || {};
  const list = (v) => (Array.isArray(v) ? v : []);
  const wording = list(l.inclusions).length + list(l.exclusions).length + list(l.terms).length + (l.warranty ? 1 : 0) + (l.valid_days ? 1 : 0);
  return [
    { id: "markups", count: list(l.markups).length },
    { id: "labor", count: list(l.labor_rates).length },
    { id: "wording", count: wording },
    { id: "outline", count: list(l.outline).length },
  ].filter((g) => g.count > 0);
}

/** The `use` object after one box is ticked or cleared (the server keeps the rest as it was). */
export const useWith = (use, id, on) => ({ markups: !!use?.markups, labor: !!use?.labor, wording: !!use?.wording, outline: !!use?.outline, [id]: !!on });

/** "about $0.002": the drop's own estimate when it sends one. */
export function aiCostText(ai) {
  const usd = Number(ai?.estimate_usd);
  if (!Number.isFinite(usd) || usd <= 0) return "";
  return usd < 0.01 ? formatUnitMoney(usd, "USD", 3) : formatMoney(usd);
}

export const isReading = (drop) => drop?.status === "reading";
export const isReady = (drop) => drop?.status === "ready";

/** Names shown more than once in a list of rows (material and labor twins), lowercased. */
export const repeatedNames = (rows) => {
  const seen = new Map();
  for (const r of rows || []) { const k = String(r.name || "").trim().toLowerCase(); seen.set(k, (seen.get(k) || 0) + 1); }
  return new Set([...seen].filter(([, n]) => n > 1).map(([k]) => k));
};

/** The category word a row's name carries: always for labor, equipment and subcontract, and for any row whose name is
 *  shown twice (then material too). "" when none is needed. */
export function categoryWord(row, repeated = new Set()) {
  const c = String(row?.category || "material").toLowerCase();
  if (c === "labor" || c === "equipment" || c === "subcontract") return c;
  return repeated.has(String(row?.name || "").trim().toLowerCase()) ? c : "";
}

/** What an Accept did, leading with what actually happened (retest 9: a labor sheet read "Added 0 new items, updated 0
 *  items. 4 labor rates", an all-Same drop "Added 0 new items, updated 0 items. It is in your Library now."). done: the
 *  accept answer { added, updated, unchanged, labor, paid, settings }; held: rows still waiting for a look.
 *  → { head, detail } */
export function doneWords(done = {}, held = 0) {
  const n = (v) => Number(v || 0);
  const count = (v, one, many) => `${n(v).toLocaleString(appLocale())} ${n(v) === 1 ? one : many}`;
  const items = (v) => count(v, tx("new item"), tx("new items"));
  const changed = (v) => count(v, tx("item"), tx("items"));
  const labor = done.labor ? count(done.labor, tx("labor rate"), tx("labor rates")) : "";
  const same = done.unchanged ? tx("Same as your Library: {{what}}", { what: count(done.unchanged, tx("item"), tx("items")) }) : "";
  let head, rest = [];
  if (n(done.added) && n(done.updated)) head = tx("Added {{added}}, updated {{updated}}.", { added: items(done.added), updated: changed(done.updated) });
  else if (n(done.added)) head = tx("Added {{what}}.", { what: items(done.added) });
  else if (n(done.updated)) head = tx("Updated {{what}}.", { what: changed(done.updated) });
  if (head) rest = [labor, same];
  else if (labor) { head = tx("Added {{what}}.", { what: labor }); rest = [same]; }
  else if (n(done.unchanged)) { head = tx("Nothing changed."); rest = [same]; }
  else if ((done.settings || []).length) head = tx("Company defaults updated");
  else head = tx("Nothing was added.");
  const detail = [...rest, done.paid ? count(done.paid, tx("paid price"), tx("paid prices")) : "",
    (done.settings || []).length && head !== tx("Company defaults updated") ? tx("Company defaults updated") : "",
    held > 0 ? tx("{{n}} row{{v1}} waiting for a look", { n: n(held).toLocaleString(appLocale()), v1: plural(held) }) : ""].filter(Boolean).join(" · ");
  return { head, detail };
}
