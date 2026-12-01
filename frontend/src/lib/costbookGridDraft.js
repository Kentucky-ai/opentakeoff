// Clipboard and stable identity only. All business validation and prices stay server-side.
export const GRID_CELL_LIMIT = 500;
export const GRID_READ_ONLY = new Set(["members", "equipment", "categories", "aliases", "loaded_rate", "hourly_rate"]);
export const asCell = value => value == null ? "" : typeof value === "object" ? JSON.stringify(value) : String(value);

export function parseGridPaste(text) {
  if (text.length > 200000) throw new Error("Paste is too large. Review up to 500 changed cells at a time.");
  const rows = [], row = [];
  let cell = "", quoted = false;
  for (let i = 0; i < text.length; i++) {
    const char = text[i];
    if (char === '"') {
      if (quoted && text[i + 1] === '"') { cell += '"'; i++; }
      else if (quoted || !cell) quoted = !quoted;
      else cell += char;
    } else if (!quoted && (char === "\t" || char === "\n" || char === "\r")) {
      row.push(cell); cell = "";
      if (char !== "\t") { rows.push([...row]); row.length = 0; if (char === "\r" && text[i + 1] === "\n") i++; }
    } else cell += char;
  }
  if (quoted) throw new Error("Paste contains an unclosed quote.");
  if (cell || row.length || !rows.length) { row.push(cell); rows.push([...row]); }
  if (rows.some(row => row.length !== rows[0].length)) throw new Error("Every pasted row must have the same number of columns.");
  if (rows.length * rows[0].length > GRID_CELL_LIMIT) throw new Error("Paste up to 500 cells at a time.");
  return rows;
}

export function gridChanges(baseRows, addedRows, patches, fields) {
  const base = new Map(baseRows.map(row => [row.id, row]));
  const changes = [];
  for (const row of [...baseRows.filter(row => patches.has(row.id)), ...addedRows]) {
    const patch = patches.get(row.id) || {};
    const values = { ...row, ...patch };
    const create = !base.has(row.id);
    const changed = Object.fromEntries(fields.filter(field => !GRID_READ_ONLY.has(field) &&
      (create ? values[field] !== "" && values[field] != null || field === "name" : asCell(values[field]) !== asCell(row[field])))
      .map(field => [field, asCell(values[field])]));
    if (Object.keys(changed).length) changes.push({ id: row.id, fields: changed, ...(create ? { create: true } : {}) });
  }
  return changes;
}

export function pasteGridCells({ text, rows, columns, rowId, columnKey, allowAdd, newId }) {
  const matrix = parseGridPaste(text);
  const startRow = rows.findIndex(row => row.id === rowId);
  const startColumn = columns.indexOf(columnKey);
  if (startRow < 0 || startColumn < 0) throw new Error("Select a target cell before pasting.");
  const targets = columns.slice(startColumn, startColumn + matrix[0].length);
  if (targets.length !== matrix[0].length || targets.some(field => GRID_READ_ONLY.has(field)))
    throw new Error("The paste reaches a read-only field or extends beyond the last column.");
  if (startRow + matrix.length > rows.length && !allowAdd) throw new Error("The paste extends beyond the visible rows. Enable adding rows or select a different start.");
  const updates = [], added = [];
  matrix.forEach((cells, offset) => {
    let target = rows[startRow + offset];
    if (!target) { target = { id: newId(), name: "" }; added.push(target); }
    updates.push({ id: target.id, fields: Object.fromEntries(targets.map((field, index) => [field, cells[index]])) });
  });
  return { updates, added };
}
