// Sheet names and stepping (UI rewrite 2026-10-30, audit #79, #52). The canvas header said "Sheet 1 / 65" while the
// plan-set index already knew "A101 FLOOR PLAN"; a fresh project opened on the cover. These helpers name a sheet from
// what was read (title-block number + drawing title), pick the first floor plan to open, filter the sheet switcher,
// and step to the next / previous sheet in set order. Pure: no React, no DOM (scripts/test_sheet_names.mjs).

// { number, title, full, named }: `named` is false when only the file name/page is known (a quick rename helps there).
export function sheetName(key, { labels = {}, indexed = {}, revisions = {}, fileBase = null } = {}) {
  const k = String(key || "");
  const [file, pg] = k.split("#");
  const page = Number(pg) || 1;
  const number = String(labels[k] || revisions[k]?.sheet_no || indexed[k]?.sheet_no || "").trim();
  // the plan index's row carries the record's resolved title (or says none was read: title_note); an addendum page's
  // lineage title is the reader's own snapshot, used only where the index has no word on the page
  const idx = indexed[k];
  const title = String((idx && (String(idx.title || "").trim() || idx.title_note) ? idx.title : revisions[k]?.title) || "").trim();
  const base = fileBase ? fileBase(file) : file.replace(/\.pdf$/i, "");
  // a name the server made from the file and page ("A101 p.1", named_from_file) is a label, not a sheet name: the sheet is unnamed
  const fromFile = !!(idx && idx.named_from_file && !number);
  const named = !fromFile && !!(number || title);
  const fallback = fromFile && title ? title : page > 1 ? `${base} · page ${page}` : base;
  const full = named ? [number, title].filter(Boolean).join(" ") : fallback;
  return { number: number || (named ? "" : fallback), title, full, named, page };
}

// Words that mark a sheet nobody takes off from first.
const NOT_A_PLAN = /\b(cover|title sheet|index|general notes|code|life safety|site|civil|demolition|demo|reflected|ceiling|roof|elevation|section|detail|schedule|enlarged|partial|electrical|mechanical|plumbing|structural|foundation|framing)\b/i;
const FLOOR_PLAN = /\bfloor\s*plan\b|\bfinish\s*plan\b/i;

// The first floor plan in set order: an architectural/interiors floor plan first ("A101 FLOOR PLAN"), then any floor
// or finish plan, then the first sheet that is not a cover / notes / index sheet. `order` is the set order of keys.
export function firstPlanSheet(order = [], indexed = {}) {
  const rows = order.map((k) => ({ k, no: String(indexed[k]?.sheet_no || ""), title: String(indexed[k]?.title || "") }));
  const plan = (r) => FLOOR_PLAN.test(r.title) && !/\b(enlarged|partial|reflected|ceiling|demo|demolition|furniture|electrical|power|lighting|plumbing|mechanical|fire)\b/i.test(r.title);
  return rows.find((r) => plan(r) && /^(A|I|ID)[-\s.]?\d/i.test(r.no))?.k
    || rows.find(plan)?.k
    || rows.find((r) => (r.title || r.no) && !NOT_A_PLAN.test(r.title) && !/^(G|T|CS)[-\s.]?\d/i.test(r.no))?.k
    || order[0] || "";
}

// The searchable switcher: every word must appear in the number, title, level or key.
export function filterSheets(entries = [], query = "") {
  const words = String(query || "").toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return entries;
  return entries.filter((e) => { const hay = `${e.number} ${e.title} ${e.level || ""} ${e.key}`.toLowerCase(); return words.every((w) => hay.includes(w)); });
}

// PageUp / PageDown: the neighbour in set order, or "" at either end.
export function stepSheet(order = [], current = "", dir = 1) {
  const i = order.indexOf(current);
  if (i < 0) return order[0] || "";
  return order[i + dir] || "";
}

// The sheet the takeoff work is on, so the canvas opens there instead of on an empty cover (live 2026-11-05: a new
// customer's canvas opened on G000, "0 shapes on this sheet", with all 42 shapes on A601). The sheet with the most
// recent pending suggestion wins (origin.proposed_ts), then the sheet holding the most shapes; "" when nothing is drawn.
// Keys are canvas sheet keys ("plans.pdf", "plans.pdf#3"; a page-1 "#1" is the bare file name).
export function workSheet(shapes = []) {
  const norm = (k) => String(k || "").replace(/#1$/, "");
  const count = new Map();
  let latest = "", latestTs = "";
  for (const s of shapes || []) {
    const k = norm(s?.sheet_id);
    if (!k) continue;
    count.set(k, (count.get(k) || 0) + 1);
    const o = s.origin || {};
    const ts = o.reviewed === false ? String(o.proposed_ts || "") : "";
    if (ts && ts > latestTs) { latestTs = ts; latest = k; }
  }
  if (latest) return latest;
  let best = "", n = 0;
  for (const [k, c] of count) if (c > n) { best = k; n = c; }
  return best;
}

// Where the canvas should land on open: `wanted` (a restored tab or the first floor plan) unless it holds no shapes
// while another sheet holds the work. Returns the key to open.
export function landingSheet(wanted = "", shapes = []) {
  const norm = (k) => String(k || "").replace(/#1$/, "");
  const work = workSheet(shapes);
  if (!work) return wanted;
  const here = (shapes || []).some((s) => norm(s?.sheet_id) === norm(wanted));
  return wanted && here ? wanted : work;
}

// A sheet row's title cell (Documents: the sheet list and the sheet cards). The Plan Indexer reads no title for a sheet
// whose only candidate is a string every title block repeats (the agency or project name) or a generic label: it
// publishes title "" with a title_note. Such a sheet is named by its number with "Add a title" (saved in the project's
// sheet names, editable); never "undefined", the dropped text, or a blank cell. `given` is a title just saved here.
// -> { number, title, added, addTitle, note }
export function sheetTitleCell(sheet = {}, given = null) {
  const s = sheet || {};
  const title = String((given ?? s.title) || "").trim();
  const number = String(s.sheet_no || "").trim();
  const added = !!title && (!!s.title_added || (given != null && (!!s.title_note || (!!number && !String(s.title || "").trim()))));
  return { number, title, added, addTitle: !title && !!number, note: String(s.title_note || "") };
}

/** A set whose pages carry no names ("006 p.9" ×32): a list of file-and-page labels cannot say which page is the floor plan,
 *  so the picker opens the pictures instead, the page number under each (novice pass, coordinator decision 1). */
export function browseByPictures(entries = []) {
  return entries.length > 1 && entries.every((e) => !e.named);
}
