// Read-only plan navigation. Keep the printed row, tag sightings and actual
// takeoff geometry distinct. A tag or a schedule value never creates an area.
import { evidenceBox } from './planEvidence.js';
import { cropAround } from './decisionFocus.js';
import { finishColumns, inside, isArea } from './scheduleTakeoff.js';

const key = s => String(s ?? '').trim().toUpperCase().replace(/[.\s]/g, '');
const page = s => String(s || '').replace(/#1$/, '');
const mid = b => [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2];
const contains = (b, [x,y]) => x >= b[0] && x <= b[2] && y >= b[1] && y <= b[3];
function extent(points) {
  return points.reduce(([l,t,r,b], [x,y]) => [Math.min(l,x),Math.min(t,y),Math.max(r,x),Math.max(b,y)], [1,1,0,0]);
}
function region(boxes) {
  return extent(boxes.flatMap(([l,t,r,b]) => [[l,t],[r,b]]));
}

export function planRows({ table, tables, rooms, words, sheet, annotations, value, excluded }) {
  const cols = finishColumns(table);
  if (!cols) return null;
  const rows = table.rows.map((row, ri) => ({
    ri, name: String(value(row, cols.room) || row.key || '').trim(),
    code: excluded(row) ? '' : String(value(row, cols.floor) || '').trim().toUpperCase(),
    targets: [],
  }));
  const names = new Set(rows.map(r => key(r.name)).filter(Boolean));
  const blocked = new Map();
  for (const t of tables || [table]) for (const part of [t,...(t.parts || [])]) {
    const b = evidenceBox(part.region), id = page(part.sheet || t.sheet);
    if (!blocked.has(id)) blocked.set(id, []);
    if (b) blocked.get(id).push(b);
    else for (const r of part.rows || []) for (const c of Object.values(r.cells || {})) {
      const cell = evidenceBox(c?.bbox);
      if (cell) blocked.get(id).push(cell);
    }
  }
  const hits = new Map();
  function add(name, id, box) {
    const k = key(name);
    if (!names.has(k) || !id || !box || blocked.get(id)?.some(b => contains(b, mid(box)))) return;
    if (!hits.has(k)) hits.set(k, []);
    const list = hits.get(k);
    if (!list.some(h => h.sheet === id && (contains(h.tag, mid(box)) || contains(box, mid(h.tag))))) {
      list.push({sheet:id, tag:box, shapes:[]});
    }
  }
  for (const r of rooms || []) {
    const id = page(r.sheet), b = evidenceBox(r.bbox);
    add(r.tag,id,b);
    if (id === page(table.sheet) || id === page(sheet)) add(r.name,id,b);
  }
  // A name-only plan can have no indexed room numbers. Use complete printed
  // spans on this sheet, outside every table. Bare numbers can be dimensions.
  for (const w of words || []) {
    if (!/[a-z]/i.test(w.str)) continue;
    add(w.str,page(sheet),evidenceBox([w.x0,w.y0,w.x1,w.y1]));
  }
  const byCondition = new Map((annotations?.conditions || []).map(c => [c.id, String(c.finish_tag || c.tag || '').trim().toUpperCase()]));
  const areas = (annotations?.shapes || []).filter(s => isArea(s) && s.id && s.sheet_id).map(s => ({
    id:s.id, sheet:page(s.sheet_id), code:byCondition.get(s.condition_id), pending:s.origin?.reviewed === false,
    name:key(s.origin?.room_number || s.label), box:extent(s.verts_norm), shape:s,
  }));
  const materials = new Map();
  const materialKey = (id, code) => JSON.stringify([id,code]);
  for (const a of areas) {
    if (!a.code) continue;
    const k = materialKey(a.sheet, a.code);
    if (!materials.has(k)) materials.set(k, []);
    materials.get(k).push(a);
  }
  const sameMaterial = (id, code) => materials.get(materialKey(id, code)) || [];
  const byRow = new Map();
  for (const row of rows) {
    byRow.set(table.rows[row.ri], row);
    row.materialSheet = [page(sheet), page(table.sheet)].find(id => sameMaterial(id,row.code).length);

    const k = key(row.name);
    if (!k) continue;
    const targets = (hits.get(k) || []).map(h => ({...h, shapes:[]}));
    for (const a of areas) {
      const found = targets.filter(t => t.tag && t.sheet === a.sheet && contains(a.box,mid(t.tag)) &&
        inside(mid(t.tag),a.shape.verts_norm) && !(a.shape.verts_norm_holes || []).some(h => inside(mid(t.tag),h)));
      for (const t of found) t.shapes.push(a);
      if (!found.length && a.name === k && (a.sheet === page(table.sheet) || a.sheet === page(sheet) || /^\d/.test(k))
          && !targets.some(t => t.tag && t.sheet === a.sheet)) targets.push({sheet:a.sheet,tag:null,shapes:[a]});
    }
    // Prefer the copy that has a takeoff, retaining other sightings for the arrows.
    const score = t => (t.shapes.length ? 4 : 0) + (t.sheet === page(sheet) ? 2 : 0) + (t.sheet === page(table.sheet) ? 1 : 0);
    row.targets = targets.sort((a,b) => score(b)-score(a));
  }
  return { rows, byRow, sameMaterial, cols };
}

export function planWalk(plan, table, ri, column, mode = 'room', preview = false) {
  const selected = plan?.rows[ri];
  if (!selected || mode === 'source' || (!selected.targets.length && !(mode === 'material' && selected.materialSheet))) return null;
  const spots = [];
  let i = 0;
  for (const row of preview ? [selected] : plan.rows) {
    const floor = column === plan.cols.floor || column === plan.cols.room;
    const code = floor ? row.code : '';
    const seen = new Set();
    if (row.ri === ri) i = spots.length;
    const targets = mode === 'material' && row.materialSheet && !row.targets.length
      ? [{sheet:row.materialSheet, tag:null, shapes:[]}] : row.targets;
    for (const t of targets) {
      const all = mode === 'material' && !!code;
      if (all && seen.has(t.sheet)) continue;
      seen.add(t.sheet);
      const same = code && !preview ? plan.sameMaterial(t.sheet,code) : [];
      const picked = floor && code ? t.shapes.filter(a => a.code === code) : [];
      const tags = all && !same.length
        ? plan.rows.filter(r => r.code === code).flatMap(r => r.targets.filter(v => v.sheet === t.sheet && v.tag).map(v => v.tag))
        : [];
      const frames = all && same.length ? same.map(a => a.box) : tags.length ? tags : t.shapes.map(a => a.box);
      if (t.tag) frames.push(t.tag);
      if (!frames.length) continue;
      const hl = [...new Map((tags.length ? tags : t.tag ? [t.tag] : []).map(b => [String(b), b])).values()];
      const marks = all ? same : picked;
      spots.push({sheet_id:t.sheet, hl, box:cropAround(region(frames),{pad:.16,minSpan:all ? .23 : .14}),
        title:[row.name, code].filter(Boolean).join(' · '),
        scheduleCell:{table:table.index,ri:row.ri,column,rowKey:table.rows[row.ri].key,mode},
        plan:{mode,code,ids:marks.map(a => a.id), pending:marks.some(a => a.pending),
          other:all ? [] : same.filter(a => !picked.includes(a)).map(a => a.id)}});
    }
  }
  if (spots[i]?.scheduleCell.ri !== ri) return null;
  return {kind:'Schedule', q:'plan-'+table.index+'-'+column+'-'+mode, title:spots[i].title, i, spots};
}

// Jump from an excluded estimate line to each saved area, never an unkept suggestion.
export function measuredAreaWalk(ann, tag) {
  if (!tag) return null;
  const norm = s => String(s || '').trim().toUpperCase().replace(/\s+/g, ' ');
  const ids = new Set((ann?.conditions || []).filter(c => norm(c.finish_tag) === norm(tag)).map(c => c.id));
  const spots = [];
  for (const s of ann?.shapes || []) {
    if (!ids.has(s.condition_id) || !s.sheet_id || !s.id || !isArea(s) || s.origin?.reviewed === false) continue;
    const box = evidenceBox(extent(s.verts_norm));
    if (!box) continue;
    spots.push({sheet_id:page(s.sheet_id), box:cropAround(box, {pad:.35,minSpan:.14}), hl:[box],
      title:[s.label,tag].filter(Boolean).join(' · '),
      plan:{mode:'room',code:tag,ids:[s.id],other:[],pending:false}});
  }
  return spots.length ? {kind:'Scope',q:'estimate-area',title:tag,i:0,spots} : null;
}

// Saved area already includes attached holes. With an independent deduction we
// can't promise a net room figure, so leave the quantity to the condition totals.
export function selectedArea(shapes, spot) {
  if (!spot?.plan?.ids.length) return null;
  const ids = new Set(spot.plan.ids);
  const picked = shapes.filter(s => ids.has(s.id) && page(s.sheet_id) === spot.sheet_id);
  if (picked.length !== ids.size || picked.some(s => !Number.isFinite(s.computed?.area_sf))) return null;
  const conditions = new Set(picked.map(s => s.condition_id));
  if (shapes.some(s => s.measure_role === 'deduct' && !s.cuts_shape_id &&
      page(s.sheet_id) === spot.sheet_id && conditions.has(s.condition_id))) return null;
  return picked.reduce((total,s) => total + s.computed.area_sf,0);
}
