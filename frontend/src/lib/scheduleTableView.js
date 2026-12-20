// Premium's schedule view, written from its own graph schema.
// Each joined row and cell retains the sheet and box that supplied its value.

// Words a schedule prints in its column headings. A body row made only of these (and of the table's own heading words),
// with no digit, is the header printed again inside the table — a schedule continued down the sheet, or one per unit
// block: "NUMBER | TYPE | SIZE | SIZE | NOTES", "NUMBER | TYPE | WIDTH | HEIGHT | NOTES". It is no row (stress test
// 2026-12-15: Unit B showed 8 rows and Unit C 12, "Tag shared" issues on NUMBER and TYPE, and "DR-TYPE SIZExSIZE" on the
// estimate). backend/scope_tables.py header_repeat is the same rule for the rows Yes makes conditions of.
const COLUMN_WORDS = new Set(("NO NUMBER NUM MARK TAG ID TYPE SIZE WIDTH HEIGHT WD HT HGT THK THICK THICKNESS NOTES NOTE " +
  "REMARKS REMARK COMMENTS DESCRIPTION DESC MATERIAL MATL MAT FINISH FIN FRAME FR DOOR DR WINDOW WIN PANEL LEAF HARDWARE " +
  "HDWR HDW HW SET GROUP ROOM NAME QTY QUANTITY LOCATION LOC DETAIL DETAILS DET HEAD JAMB SILL MANUFACTURER MFR MFG MODEL " +
  "CATALOG COLOR FIRE RATING RATED LABEL GLAZING GLASS OPERATION ELEV ELEVATION AREA FLOOR BASE WALL WALLS CEILING CLG " +
  "HR MIN REF SHEET OF AND X").split(" "));
const headWords = (s) => String(s ?? '').toUpperCase().replace(/['’]/g, '').split(/[^A-Z0-9#]+/).filter(Boolean);
const headKey = (s) => headWords(s).join(' ');

/** Whether a body row repeats the table's header: two or more filled cells, no digit, every word a heading word (the
 *  table's own or a common column word), and one cell reading as one of the table's headings (or three cells or more).
 *  @param {string[]} headers  the table's column names
 *  @param {string[]} texts    the row's cell texts (the key too, when it is printed) */
export function headerRepeatRow(headers, texts) {
  const filled = (texts || []).map((t) => String(t ?? '').trim()).filter(Boolean);
  if (filled.length < 2 || filled.some((t) => /\d/.test(t))) return false;
  const named = new Set((headers || []).map((h) => headKey(String(h ?? '').replace(/\s+\d+$/, ''))).filter(Boolean));
  const vocab = new Set([...COLUMN_WORDS, ...[...named].flatMap((h) => h.split(' '))]);
  if (!filled.every((t) => headWords(t).length && headWords(t).every((w) => vocab.has(w)))) return false;
  return filled.length >= 3 || filled.some((t) => named.has(headKey(t)));
}

// A sub-heading printed across a schedule, starting a block of its rows: "STANDARD PLAN" / "ADAPTABLE PLAN", "UNIT A",
// "FIRST FLOOR". One filled cell (or the key alone), two words or more in capitals, a title rather than a mark or a note. The marks of
// one block are its own: B-01 under STANDARD PLAN and B-01 under ADAPTABLE PLAN are two doors (stress test 2026-12-15:
// the adaptable rows were flagged "Duplicate mark").
const NOT_A_HEADING = /^(?:NOTES?|SEE|TYP(?:ICAL)?|PROVIDE|REFER|ALL|UNLESS|REMARKS?|LEGEND|(?:GRAND |SUB-? ?)?TOTALS?)\b|^\*|^\d+[.)]\s/;
export function subheadingText(headers, row) {
  const filled = cellTexts(row, headers).map((t) => String(t ?? '').trim()).filter(Boolean);
  const key = String(row?.key ?? '').trim();
  const text = filled.length === 1 ? filled[0] : !filled.length ? key : '';
  if (!text || (key && key.toUpperCase() !== text.toUpperCase()) || /[a-z]/.test(text) || text.length > 40) return '';
  if (NOT_A_HEADING.test(text) || !/[A-Z]{3}/.test(text) || !/^[A-Z][A-Z0-9 &/'.(),-]*$/.test(text)) return '';
  return text.split(/\s+/).length >= 2 ? text : '';
}
// Each row's block (the sub-heading above it, or the reader's own section), the sub-heading rows marked as such.
function withBlocks(rows, headers) {
  let block = '';
  const out = rows.map((row) => {
    const heading = subheadingText(headers, row);
    if (heading) { block = heading; return { ...row, subheading: true, block: heading }; }
    return { ...row, block: String(row.section || '').trim() || block };
  });
  return out.some((row) => row.block) ? out : rows;
}
const cellTexts = (row, headers) => headers.map((h) => { const c = row?.cells?.[h]; return c && typeof c === 'object' ? c.text : c; });

export function scheduleTableView(table) {
  if (!table || typeof table !== 'object') throw new Error('schedule table required');
  const name = header => typeof header === 'string' ? header : String(header?.text || header?.name || '').trim();
  const parts = (table.parts || []).filter(part => Array.isArray(part.rows));
  const headers = [...new Set([...(table.headers || []), ...parts.flatMap(part => part.headers || [])].map(name).filter(Boolean))];
  const sources = [{ ...table, parts: undefined }, ...parts];
  const rows = sources.flatMap(source => (source.rows || []).filter(row => !headerRepeatRow(headers, cellTexts(row, headers))).map(row => ({
    ...row, sheet: row.sheet || source.sheet || table.sheet,
    cells: Object.fromEntries(headers.map(header => {
      const cell = row.cells?.[header];
      return [header, cell ? { ...cell, sheet: cell.sheet || row.sheet || source.sheet || table.sheet } : undefined];
    })),
  })));
  const identity = headers[0];
  const units = headers.slice(1);
  const sideways = /^(MARK|TAG|UNIT|DESIGNATION|ROOM|ROOM NO|ATTRIBUTE)$/i.test(identity || '')
    && units.length > 0 && units.every(unit => !/^COL\d+$/i.test(unit)
      && /^(?:[A-Z]{1,8}[- .]?\d[\w.-]*|\d{1,4}[A-Z]?)$/i.test(unit))
    && rows.some(row => row.cells?.[identity]?.text);
  if (sideways) {
    // every printed row is kept: two rows read alike (two "CL" lines, one after the other) become CL and CL 2, never
    // one column; the codes are deduped later, where conditions are made (live test 2026-12-15)
    const named = attributeNames(rows.map(row => String(row.cells?.[identity]?.text || row.key || '').trim()));
    return {...table,headers:[identity,...named.filter(Boolean)],transposed_view:true,
      rows:units.map(unit=>({key:unit,sheet:table.sheet,cells:{
        [identity]:{text:unit,sheet:table.sheet,bbox:table.header_cells?.[unit]?.bbox || null,
          source:'column_header',citation_unavailable:!table.header_cells?.[unit]?.bbox},
        ...Object.fromEntries(rows.map((row,i)=>[named[i],row.cells?.[unit]]).filter(([key,value])=>key&&value)),
      }}))};
  }
  return { ...table, headers, rows: withBlocks(rows, headers) };
}

// Row names as column names, a repeat numbered by its place (CL, CL 2); a blank stays blank.
function attributeNames(names) {
  const seen = new Map(), used = new Set(names);
  return names.map(name => {
    if (!name) return '';
    const n = (seen.get(name) || 0) + 1;
    seen.set(name, n);
    if (n === 1) return name;
    let k = n, out = `${name} ${k}`;
    while (used.has(out)) out = `${name} ${++k}`;
    used.add(out);
    return out;
  });
}
