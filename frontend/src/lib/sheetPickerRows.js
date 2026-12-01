// Every page of every plan file, as picker rows: the plan index's sheet number and title
// where the plans were indexed, else the file name and page. `files` = /canvas/sheets,
// `index` = /plan-index (optional).
import { tx } from "../i18n/index.js";
export function pickerRows(files, index) {
  const byKey = new Map((index?.sheets || []).map((s) => [s.sheet_id, s]));
  const rows = [];
  for (const f of files || []) {
    if (f.superseded_by) continue;
    const pages = f.pages || (index?.files || []).find((x) => x.name === f.name)?.pages || 1;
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
