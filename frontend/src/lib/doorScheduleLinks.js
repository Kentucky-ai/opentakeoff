// Shared identity and colour contract for plan doors, door rows and hardware sets.
export const HARDWARE_COLORS = ['#e5484d','#30a46c','#3e7bfa','#f5820b','#9a5cf0','#12a5bf','#dd4aa5','#a9803f','#6f9e1f','#0f9d8a','#c2553a','#6d6fd6'];
export const sheetKey = s => String(s || '').replace(/#1$/, '');
const titleKey = s => String(s || '').trim().toUpperCase().replace(/\s+/g, ' ');
export const markKey = s => String(s || '').trim().toUpperCase();
export function hardwareKey(value) {
  const s = String(value || '').toUpperCase().trim().replace(/^(?:HARDWARE|HW|HDWR?)\s*(?:SET)?\s*[-:#]?\s*/, '').replace(/^SET\s*[-:#]?\s*/, '').replace(/\s+/g, '');
  return /^\d+(?:\.0+)?$/.test(s) ? String(Number(s)) : s;
}
export function hardwareColor(value) {
  const k = hardwareKey(value);
  if (!k) return 'var(--c-warning, #e8a44f)';
  let h = 0; for (const c of k) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return HARDWARE_COLORS[h % HARDWARE_COLORS.length];
}
export function doorRowLink(suite, table, row) {
  if (!suite) return null;
  const title = titleKey(typeof table.title === 'string' ? table.title : table.title?.text);
  const opening = (suite.openings || []).find(o => sheetKey(o.row_sheet) === sheetKey(row.sheet || table.sheet)
    && titleKey(o.row_title || 'DOOR SCHEDULE') === title && markKey(o.row_key || o.mark) === markKey(row.key));
  if (opening) return { kind: 'door', mark: opening.mark, set: opening.hardware_set, color: hardwareColor(opening.hardware_set) };
  if (!/\b(?:HARDWARE|HDWR?|HW)\b/.test(title)) return null;
  const named = title.match(/\b(?:HARDWARE|HDWR?|HW)\s+(?:SET|GROUP)\s*(?:NO\.?|#|:)?\s*([A-Z]?\d+(?:\.\d+)?[A-Z]?)/);
  const set = hardwareKey(named?.[1] || row.key);
  if (!set || !(suite.openings || []).some(o => hardwareKey(o.hardware_set) === set)) return null;
  return { kind: 'hardware', set, color: hardwareColor(set) };
}
export function linkedDoorMarks(suite, set) {
  const key = hardwareKey(set);
  return key ? (suite?.openings || []).filter(o => hardwareKey(o.hardware_set) === key).map(o => o.mark) : [];
}
