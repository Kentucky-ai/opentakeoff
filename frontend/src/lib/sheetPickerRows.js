// Every page of every plan file, as picker rows: the plan index's sheet number and title
// where the plans were indexed, else the file name and page. `files` = /canvas/sheets,
// `index` = /plan-index (optional).
import { tx } from "../i18n/index.js";

// A file's page count from everything that knows it: the manifest's count (absent until the canvas backfill stamps it),
// its page sizes, the index's file row and the highest page the index lists for the file. The picker once took the
// manifest's count or else 1, so a set whose files had no stamped count listed one row per file (tester 2026-12-15:
// "only 14 sheets" of a larger set). 0 = not known yet.
export function filePageCount(f, index) {
  const sheetPages = (index?.sheets || []).filter((s) => s.file === f.name || s.sheet_id === f.name || String(s.sheet_id || "").startsWith(`${f.name}#`))
    .map((s) => Number(s.page) || Number(String(s.sheet_id || "").split("#")[1]) || 1);
  return Math.max(0, Number(f.pages) || 0, Array.isArray(f.page_sizes) ? f.page_sizes.length : 0,
    Number((index?.files || []).find((x) => x.name === f.name)?.pages) || 0, ...sheetPages);
}

// Whether a listed file's page count is still unknown (the picker asks again until every count is in).
export function pagesUnknown(files, index) {
  return (files || []).some((f) => !f.superseded_by && !filePageCount(f, index));
}

export function pickerRows(files, index) {
  const byKey = new Map((index?.sheets || []).map((s) => [s.sheet_id, s]));
  const rows = [];
  for (const f of files || []) {
    if (f.superseded_by) continue;
    const pages = filePageCount(f, index) || 1;
    for (let p = 1; p <= pages; p++) {
      const key = p === 1 ? f.name : `${f.name}#${p}`;
      const ix = byKey.get(key) || {};
      rows.push({ sheet_id: key, number: ix.sheet_no || "", title: ix.title || "",
                  label: ix.sheet_no ? `${ix.sheet_no}${ix.title ? ` · ${ix.title}` : ""}` : ix.named_from_file && ix.title ? ix.title : tx("{{replaceN}} · p{{p}}", { replaceN: f.name.replace(/\.pdf$/i, ""), p }) });
    }
  }
  return dropSharedTitleLead(rows);
}

// Titles that all start with the same part ("XSCAPE · FLOOR PATTERN PLAN AREA A", the project name the title block
// prints on every sheet) showed only that part in the picker's narrow tile (live 2026-10-20, Theater: every sheet read
// "XSCAPE"). The part every titled sheet shares is dropped so the sheet's own title shows.
export function dropSharedTitleLead(rows) {
  const titled = rows.filter((r) => r.title.includes(" · "));
  if (titled.length < 2) return rows;
  const lead = titled[0].title.split(" · ")[0];
  if (!titled.every((r) => r.title.split(" · ")[0] === lead)) return rows;
  return rows.map((r) => {
    if (!r.title.startsWith(`${lead} · `)) return r;
    const title = r.title.slice(lead.length + 3);
    return { ...r, title, label: r.number ? `${r.number} · ${title}` : r.label };
  });
}
