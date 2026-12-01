// Premium's schedule view, written from its own graph schema.
// Each joined row and cell retains the sheet and box that supplied its value.
export function scheduleTableView(table) {
  if (!table || typeof table !== 'object') throw new Error('schedule table required');
  const name = header => typeof header === 'string' ? header : String(header?.text || header?.name || '').trim();
  const parts = (table.parts || []).filter(part => Array.isArray(part.rows));
  const headers = [...new Set([...(table.headers || []), ...parts.flatMap(part => part.headers || [])].map(name).filter(Boolean))];
  const sources = [{ ...table, parts: undefined }, ...parts];
  const rows = sources.flatMap(source => (source.rows || []).map(row => ({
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
    const attributes = rows.map(row => String(row.cells?.[identity]?.text || row.key || '').trim()).filter(Boolean);
    return {...table,headers:[identity,...new Set(attributes)],transposed_view:true,
      rows:units.map(unit=>({key:unit,sheet:table.sheet,cells:{
        [identity]:{text:unit,sheet:table.sheet,bbox:table.header_cells?.[unit]?.bbox || null,
          source:'column_header',citation_unavailable:!table.header_cells?.[unit]?.bbox},
        ...Object.fromEntries(rows.map(row=>[String(row.cells?.[identity]?.text || row.key || '').trim(),row.cells?.[unit]]).filter(([key,value])=>key&&value)),
      }}))};
  }
  return { ...table, headers, rows };
}
