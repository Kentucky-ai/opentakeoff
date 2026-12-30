// Sheet names and stepping (UI rewrite 2026-10-30, audit #79, #52). The canvas header said "Sheet 1 / 65" while the
// plan-set index already knew "A101 FLOOR PLAN"; a fresh project opened on the cover. These helpers name a sheet from
// what was read (title-block number + drawing title), pick the first floor plan to open, filter the sheet switcher,
// and step to the next / previous sheet in set order. Pure: no React, no DOM (scripts/test_sheet_names.mjs).

// Generic title-block stamps / clipped note fragments that are never real drawing titles when the filename itself
// carries the drawing title (e.g. "A600C-WINDOW-AND-DOOR-SCHEDULES-Rev.1.pdf" reading "PERMIT SET", or
// "A104C-FIRST-FLOOR-REFLECTED-CEILING-PLAN-Rev.1.pdf" reading "ON REFLECTED CEILING PLAN OR").
const ISSUE_STAMP_RE = /^(?:(?:100%|90%|75%|50%|30%)\s+)?(?:permit|bid|construction|progress|preliminary|design|dd|cd|sd|ifc|ifp|ifb|for\s+(?:permit|bid|construction|review|pricing|information)|issued\s+for\b.*|not\s+for\s+construction|revision|addendum|bulletin|record\s+drawings?|as[- ]?built)(?:\s+(?:set|documents?|issue|drawings?))?$/i;
const CLIPPED_NOTE_RE = /^(?:on|see|refer\s+to|per|for|notes?\s*:)\b.*\b(?:or|and|of|to|the|in|for|with)$/i;

/** Extract a clean drawing title from a single-sheet PDF filename that begins with its sheet number
 *  (e.g. "A600C-WINDOW-AND-DOOR-SCHEDULES-Rev.1.pdf" -> "WINDOW AND DOOR SCHEDULES"). Returns "" for generic
 *  multi-page set filenames ("plans.pdf", "set.pdf") or filenames without a descriptive title after the number. */
export function filenameSheetTitle(file, sheetNo = "") {
  const base = String(file || "").replace(/\.pdf$/i, "").trim();
  if (!base) return "";
  const num = String(sheetNo || "").trim();
  let rest = "";
  if (num) {
    const esc = num.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/[-_\s]+/g, "[-_\\s]*");
    const m = base.match(new RegExp(`^${esc}(?:\\s*[-_]+\\s*|\\s+)(.+)$`, "i"));
    if (m) rest = m[1];
  }
  if (!rest) return "";
  // Strip trailing revision tags ("-Rev.1", "_Rev 0", "(Rev 2)") and normalize hyphens/underscores to spaces
  rest = rest.replace(/(?:[-_\s]+|\()rev\.?\s*[a-z0-9]+(?:\))?$/i, "").replace(/[-_]+/g, " ").replace(/\s+/g, " ").trim();
  return rest.length >= 3 && /[a-z]/i.test(rest) ? rest : "";
}

/** Extract a leading architectural/MEP sheet number from a single-sheet filename when no title-block number was read
 *  yet (e.g. "A101C-FIRST-FLOOR-PLAN.pdf" -> "A101C", "E-102 - Electrical.pdf" -> "E-102"). Ignores dates ("12.09.2025"). */
export function filenameSheetNumber(file) {
  const base = String(file || "").replace(/\.pdf$/i, "").trim();
  const m = base.match(/^([A-Z]{1,3}[-.]?\d{1,4}(?:[.-]\d{1,3})?[A-Z]{0,2})(?:\s*[-_]+\s*|\s+|$)/i);
  if (!m) return "";
  const cand = m[1].toUpperCase();
  if (/^(?:REV|PAGE|PG|SH|SHEET|DOC|FILE|IMG|SCAN|PDF)\d/i.test(cand)) return "";
  return cand;
}

// A title block reader can take the project code that starts a drawing number for the number itself: "ABC01" on
// ABC01-E-R-104-0, so every drawing of the project had one number and each was offered as an addendum of the others.
// When the file name carries the full number that starts with what was read, that is the number (backend/sheet_index.py
// full_sheet_no is the server copy).
export function fullSheetNumber(number, file) {
  const num = String(number || "").trim();
  if (!num || /[-_\s.]/.test(num)) return num;
  const esc = num.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const m = String(file || "").match(new RegExp(`^(${esc}(?:-[A-Z]{1,3}){2,}-\\d{2,4}(?:-[A-Z0-9]{1,2})?)(?![A-Z0-9])`, "i"));
  return m ? m[1].toUpperCase() : num;
}

// { number, title, full, named }: `named` is false when only the file name/page is known (a quick rename helps there).
export function sheetName(key, { labels = {}, indexed = {}, revisions = {}, fileBase = null } = {}) {
  const k = String(key || "");
  const [file, pg] = k.split("#");
  const page = Number(pg) || 1;
  const number = fullSheetNumber(labels[k] || revisions[k]?.sheet_no || indexed[k]?.sheet_no, file);
  // the plan index's row carries the record's resolved title (or says none was read: title_note); an addendum page's
  // lineage title is the reader's own snapshot, used only where the index has no word on the page
  const idx = indexed[k];
  let title = String((idx && (String(idx.title || "").trim() || idx.title_note) ? idx.title : revisions[k]?.title) || "").trim();
  const base = fileBase ? fileBase(file) : file.replace(/\.pdf$/i, "");
  // If the title-block reader captured an issue stamp ("PERMIT SET") or clipped note fragment ("ON REFLECTED CEILING
  // PLAN OR") on a single-sheet PDF whose filename carries the real title, prefer the clean filename title.
  if (page === 1 && number && (!title || ISSUE_STAMP_RE.test(title) || CLIPPED_NOTE_RE.test(title))) {
    const fromName = filenameSheetTitle(file, number);
    if (fromName) title = fromName;
  }
  // a name the server made from the file and page ("A101 p.1", named_from_file) is a label, not a sheet name: the sheet is unnamed
  const fromFile = !!(idx && idx.named_from_file && !number);
  const named = !fromFile && !!(number || title);
  const fallback = fromFile && title ? title : page > 1 ? `${base} · page ${page}` : base;
  const full = named ? [number, title].filter(Boolean).join(" ") : fallback;
  return { number: number || (named ? "" : fallback), title, full, named, page, fileBase: base };
}

// ── drawing-set sheet order (parity with backend/sheet_order.py) ─────────────────────────────────────────────────────
// Discipline order: General, Title/Cover, Hazmat, Survey, Geotech, Civil, Landscape, Architectural, Interiors,
// Equipment, Structural, Fire Protection, Plumbing, Process, Mechanical, Electrical, Telecom, Resource, Other.
const DISCIPLINES = ["G", "T", "H", "V", "B", "C", "L", "A", "I", "Q", "S", "F", "P", "D", "M", "E", "W", "R", "X", "Z", "O"];
const DISC_ALIASES = { CS: "G", GI: "G", TS: "G", AD: "A", AS: "A", AC: "A", ID: "I", FP: "F", FA: "F", PL: "P", MP: "M", ME: "M", EL: "E", EP: "E", LS: "E", SD: "S" };

function disciplineRank(prefix) {
  if (!prefix) return [DISCIPLINES.length + 1, ""];
  const letter = DISC_ALIASES[prefix] || prefix[0];
  const idx = DISCIPLINES.indexOf(letter);
  return [idx >= 0 ? idx : DISCIPLINES.length, prefix];
}

export function sheetNumberKey(number, key = "") {
  const [file, pg] = String(key || "").split("#");
  const page = Number(pg) || 1;
  const raw = String(number || "").replace(/\s+/g, " ").trim().toUpperCase() || (page === 1 ? filenameSheetNumber(file) : "");
  if (!raw || !/[A-Z0-9]/.test(raw)) return null;
  const m = raw.match(/^([A-Z]+)[\s\-_.]*(.*)$/);
  const prefix = m ? m[1] : "";
  const rest = m ? m[2] : raw;
  const tokens = (rest.match(/\d+|[A-Z]+/g) || []).map((t) => (/^\d+$/.test(t) ? [0, Number(t), ""] : [1, 0, t]));
  return { rank: disciplineRank(prefix), tokens, text: raw, page };
}

function cmpNumKey(a, b) {
  if (a.rank[0] !== b.rank[0]) return a.rank[0] - b.rank[0];
  if (a.rank[1] !== b.rank[1]) return a.rank[1].localeCompare(b.rank[1]);
  const n = Math.min(a.tokens.length, b.tokens.length);
  for (let i = 0; i < n; i++) {
    const ta = a.tokens[i], tb = b.tokens[i];
    if (ta[0] !== tb[0]) return ta[0] - tb[0];
    if (ta[1] !== tb[1]) return ta[1] - tb[1];
    if (ta[2] !== tb[2]) return ta[2].localeCompare(tb[2]);
  }
  if (a.tokens.length !== b.tokens.length) return a.tokens.length - b.tokens.length;
  if (a.text !== b.text) return a.text.localeCompare(b.text);
  return a.page - b.page;
}

/** Sort sheet switcher entries in standard drawing-set order (G → C → L → A → I → S → F → P → M → E, natural numeric
 *  order within each discipline), with unnumbered documents/pages grouped cleanly after numbered sheets in page order. */
export function sortSheetEntries(entries = []) {
  const withIdx = entries.map((e, origIdx) => {
    // `sortNumber` / `sortNamed`, when given, order the entry instead of the number it shows: a number read off a
    // thumbnail as the gallery scrolls must not move the sheet (retest G17: the picker's order changed on its own)
    const named = e?.sortNamed ?? e?.named, number = e?.sortNumber ?? e?.number;
    const numKey = named && number ? sheetNumberKey(number, e.key) : sheetNumberKey("", e?.key);
    const [file, pg] = String(e?.key || "").split("#");
    return { e, origIdx, numKey, file, page: Number(pg) || 1 };
  });
  const numbered = withIdx.filter((x) => x.numKey).sort((a, b) => cmpNumKey(a.numKey, b.numKey) || a.origIdx - b.origIdx);
  const unnumbered = withIdx.filter((x) => !x.numKey).sort((a, b) => a.file.localeCompare(b.file, undefined, { numeric: true }) || a.page - b.page || a.origIdx - b.origIdx);
  return [...numbered, ...unnumbered].map((x) => x.e);
}

// Words that mark a sheet nobody takes off from first.
const NOT_A_PLAN = /\b(cover|title ?sheet|perspectives?|renderings?|index|general notes|code|life safety|site|civil|demolition|demo|reflected|ceiling|roof|elevation|section|detail|schedule|enlarged|partial|electrical|mechanical|plumbing|structural|foundation|framing)\b/i;
const FLOOR_PLAN = /\bfloor\s*plans?\b|\bfinish\s*plans?\b/i;   // "FLOOR PLANS & FINISH PLANS" (Porterville A3-101) is one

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

// The sheet the canvas stands on once a plan read ends, and where it opens a read set: the sheet this person last had on
// screen (when it is still in the set), else the first floor plan. Never the sheet the reading screen happened to be
// on: live e2e, the canvas followed the read across the set, then jumped, and a reload landed on its last sheet (S-422).
export function readLanding(order = [], indexed = {}, lastViewed = "") {
  if (lastViewed && order.includes(lastViewed)) return lastViewed;
  return firstPlanSheet(order, indexed);
}

/** Whether the reading screen may walk the set: only for a person with no sheet of their own in this project yet (a set
 *  just dropped), or when the guide asks for it. Someone already working on a sheet is not moved by a read. */
export function walkMayMove({ lastViewed = "", forced = false } = {}) {
  return !!forced || !lastViewed;
}

// The searchable switcher: every word must appear in the number, title, level, key, or classified type/discipline/trades.
export function filterSheets(entries = [], query = "") {
  const words = String(query || "").toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return entries;
  return entries.filter((e) => {
    const typesText = Array.isArray(e.sheet_types) ? e.sheet_types.map((t) => String(t.type || "").replace(/_/g, " ")).join(" ") : "";
    const tradesText = Array.isArray(e.trades) ? e.trades.join(" ") : "";
    const hay = `${e.number} ${e.title} ${e.level || ""} ${e.key} ${e.sheet_type || ""} ${e.discipline || ""} ${typesText} ${tradesText}`.toLowerCase();
    return words.every((w) => hay.includes(w));
  });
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

/** The Documents card's number and title for a sheet a person renamed (pages/project/DocsTab.jsx SheetCard). The rename
 *  takes the whole label ("A-101 Level 1 floor plan", prefilled from the number and title) and the index keeps it as the
 *  sheet's one name, with no number beside it; the card's number slot then read "p.1" (live test r30, item 13b). The
 *  number is the one the name leads with, else the one the sheet had before the name, else the page. */
const LEAD_NO_RE = /^([A-Z]{1,3}[-.]?\d{1,4}(?:\.\d{1,2}){0,2}[A-Z]?|\d{1,4}[-.]?[A-Z]{1,3}[-.]?\d{2,3})(?:\s*[—–:-]\s*|\s+)(.+)$/i;
export function renamedSheetCell(name, sheet = {}) {
  const text = String(name || "").trim();
  const before = String(sheet?.sheet_no_before_name || sheet?.sheet_no_read || sheet?.sheet_no || "").trim();
  if (before && text.toUpperCase() === before.toUpperCase()) return { number: before, title: "" };
  if (before && text.toUpperCase().startsWith(before.toUpperCase() + " ")) return { number: before, title: text.slice(before.length).replace(/^\s*[—–:-]?\s*/, "") };
  const lead = text.match(LEAD_NO_RE);
  if (lead && /\d/.test(lead[1])) return { number: lead[1], title: lead[2].trim() };
  return { number: before, title: text };
}

/** A set whose pages carry no names ("006 p.9" ×32): a list of file-and-page labels cannot say which page is the floor plan,
 *  so the picker opens the pictures instead, the page number under each (novice pass, coordinator decision 1). */
export function browseByPictures(entries = []) {
  return entries.length > 1 && entries.every((e) => !e.named);
}
