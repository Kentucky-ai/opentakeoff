// All index citations use page fractions. Never clamp pixel coordinates into a
// plausible-looking source box, or combine cells from different source pages.
import { normBox, cropAround } from './decisionFocus.js';

export function evidenceBox(box) {
  return Array.isArray(box) && box.length === 4 && box.every(n => typeof n === 'number' && Number.isFinite(n) && n >= 0 && n <= 1)
    ? normBox(box) : null;
}

export function evidenceFocus(citations, title = 'Source', kind = 'Source') {
  const seen = new Set();
  const spots = (citations || []).flatMap(c => {
    const box = evidenceBox(c.bbox_norm || c.bbox || c.region);
    const sheet = (c.sheet_id || c.sheet || '').replace(/#1$/, '');
    const key = JSON.stringify([sheet, box]);
    if (!sheet || !box || seen.has(key)) return [];
    seen.add(key);
    return [{ sheet_id: sheet, label: c.sheet_label || sheet,
      ref: c.ref || c.text || '', opt: '', box: cropAround(box, { pad: .05, minSpan: .08 }), hl: [box] }];
  });
  return spots.length ? { kind, q: `${kind}:${JSON.stringify(spots)}`, n: 0, title, i: 0, spots } : null;
}

// Whether evidenceFocus(citations) would find a spot — the same test, without building the focus (the schedule
// grid asks it for every cell it draws).
export function hasEvidence(citations) {
  return (citations || []).some(c => !!(c.sheet_id || c.sheet || '').replace(/#1$/, '') && !!evidenceBox(c.bbox_norm || c.bbox || c.region));
}

// Several sources in one walk, so ◀ ▶ on the canvas evidence bar step through them (live 2026-10-21 every schedule
// and assistant source opened alone, "evidence 1/1", and the arrows did nothing). Each spot keeps its own title.
export function evidenceWalk(items, start = 0, kind = 'Source') {
  const spots = [];
  let first = 0;
  items.forEach((item, k) => {
    const one = evidenceFocus(item.citations);
    if (!one) return;
    if (k === start) first = spots.length;
    spots.push(...one.spots.map(spot => ({ ...spot, title: item.title || '',
      ...(item.scheduleCell ? { scheduleCell: item.scheduleCell } : {}) })));
  });
  if (!spots.length) return null;
  return { kind, q: `${kind}:${JSON.stringify(spots.map(s => [s.sheet_id, s.box]))}`, n: 0, title: spots[first].title, i: first, spots };
}

export function scheduleCitations(table, row = null, column = null) {
  if (column != null) {
    const cell = row?.cells?.[column] || table.header_cells?.[column];
    return cell ? [{ ...cell, sheet: cell.sheet || row?.sheet || table.sheet, ref: `${row?.key || ''} · ${column}: ${cell.text || ''}` }] : [];
  }
  if (!row) return [table, ...(table.parts || [])].map(part => ({ sheet: part.sheet || table.sheet, bbox: part.region, ref: 'Schedule table' }));
  const groups = new Map();
  for (const cell of Object.values(row.cells || {})) {
    const box = evidenceBox(cell?.bbox), sheet = cell?.sheet || row.sheet || table.sheet;
    if (!box || !sheet) continue;
    const prev = groups.get(sheet);
    groups.set(sheet, prev ? [Math.min(prev[0], box[0]), Math.min(prev[1], box[1]), Math.max(prev[2], box[2]), Math.max(prev[3], box[3])] : box);
  }
  return [...groups].map(([sheet, bbox]) => ({ sheet, bbox, ref: `Row ${row.key || ''}` }));
}

export function turnCitations(turn) {
  const seen = new Set();
  return (turn?.steps || []).flatMap(step => step.link?.kind === 'citations' ? step.link.citations || [] : []).filter(c => {
    const key = JSON.stringify([c.project_id, c.sheet_id, c.bbox_norm, c.row_key, c.column, c.table_title, c.section, c.source_sha256, c.row_evidence_id]);
    if (!evidenceBox(c.bbox_norm) || seen.has(key)) return false;
    seen.add(key); return true;
  });
}

// Only source identities are linked in prose. A bare value such as "350" is
// ambiguous across columns; it remains plain text and has a labeled source chip.
export function citedText(text, citations) {
  const matches = [];
  for (const c of citations || []) {
    const key = c.row_key;
    if (!key) continue;
    let from = 0, at;
    while ((at = text.toLowerCase().indexOf(key.toLowerCase(), from)) >= 0) {
      const end = at + key.length;
      if (!/[\w-]/.test(text[at - 1] || '') && !/[\w-]/.test(text[end] || '')) matches.push({ at, end, cite: c });
      from = end;
    }
  }
  matches.sort((a, b) => a.at - b.at || b.end - a.end);
  const out = []; let cursor = 0;
  for (const match of matches) {
    if (match.at < cursor) continue;
    if (match.at > cursor) out.push({ text: text.slice(cursor, match.at) });
    out.push({ text: text.slice(match.at, match.end), cite: match.cite }); cursor = match.end;
  }
  if (cursor < text.length) out.push({ text: text.slice(cursor) });
  return out.length ? out : [{ text }];
}


export function sameCitationRow(left, right) {
  return ['project_id','sheet_id','row_key','table_title','section','source_sha256','row_evidence_id']
    .every(key => left[key] === right[key]);
}
