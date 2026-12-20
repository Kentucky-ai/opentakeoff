import React, { useEffect, useRef, useState } from 'react';
import { tx } from '../i18n/index.js';
import { AnnotationInk, supportedMarkup } from './AnnotationWorkbench.jsx';
import { bounds, box, markupBounds, shiftedMarkup, visibleMarkup, clampAnnotationMove } from '../lib/annotationTools.js';
import { ringSelfIntersects } from '../lib/geometry.js';
import { flattenCurve } from '../lib/curve.js';
import { enclosed, corners } from '../lib/roomSelection.js';
import './RoomSelection.css';

// The two layers have independent histories. Route each gesture through its
// existing editor so an entire placement or deletion is one undo step.
export default function RoomSelection({ tf, toImage, spaceRef, panels, shapes, hit, ids, select,
  markups, commit, place, onCopy, onCut, onPaste, canPaste = false, onFlip, onRotate, remove, close, locked, message }) {
  const [notes, setNotes] = useState(false);
  const [polygon, setPolygon] = useState(false);
  const [vertices, setVertices] = useState([]);
  const [cursor, setCursor] = useState(null);
  const [chosen, setChosen] = useState([]);
  const [placing, setPlacing] = useState(false);
  const press = useRef(null);
  const panel = key => panels.find(p => p.key === key && p.img?.w && p.img?.h);
  const stage = (p,[x,y]) => [x*p.img.w+p.xOffset,y*p.img.h];
  const rows = markups.filter(m => supportedMarkup(m) && panel(m.sheet_id) && markupBounds(m));
  const rect = m => markupBounds(m).map(pt => stage(panel(m.sheet_id),pt));
  const picked = rows.filter(m => chosen.includes(m.id));
  const count = notes ? picked.length : ids.length;
  const source = picked.length && panel(picked[0].sheet_id);
  const canEdit = count > 0 && !vertices.length && !placing;
  function reset() {
    press.current = null;
    setVertices([]); setCursor(null); setPlacing(false);
  }
  function clear() {
    reset(); setChosen([]); select([]);
  }
  function pick(ring) {
    if (ringSelfIntersects(ring)) {
      message(tx('The outline crosses itself. Draw it again.')); reset(); return;
    }
    const found = notes ? rows.filter(m => enclosed(corners(rect(m)), ring, true))
      : shapes.filter(s => {
        const p = panel(s.sheet_id);
        if (!p) return false;
        const pts = (s.verts_norm || []).map(q => stage(p,q));
        return enclosed(s.curved ? flattenCurve(pts) : pts, ring,
          !['linear','surface_area','count'].includes(s.measure_role));
      });
    const next = [...new Set([...(notes ? chosen : ids), ...found.map(s => s.id)])];
    if (notes) setChosen(next); else select(next);
    reset();
  }
  function toggle(pt) {
    const id = notes ? [...rows].reverse().find(m => {
      const [[x,y],[u,v]] = rect(m), pad = 7/tf.scale;
      return pt[0]>=x-pad && pt[0]<=u+pad && pt[1]>=y-pad && pt[1]<=v+pad;
    })?.id : hit(pt);
    const current = notes ? chosen : ids;
    const next = !id ? [] : current.includes(id) ? current.filter(i => i!==id) : [...current,id];
    if (notes) setChosen(next); else select(next);
  }
  function erase() {
    if (!canEdit) return;
    if (!notes) return remove();
    if (picked.some(m => locked(m.sheet_id))) return;
    commit(markups.filter(m => !picked.includes(m)));
    setChosen([]);
  }
  function copy() {
    if (!canEdit) return;
    if (!notes) return place();
    if (picked.some(m => m.sheet_id !== source.key)) {
      message(tx('Select markups on one sheet at a time.')); return;
    }
    setCursor(null); setPlacing(true);
  }
  function translated(pt) {
    if (!source || !pt) return [];
    const {w,h} = source.img;
    const [[x,y],[u,v]] = bounds(picked.flatMap(rect));
    const originals = picked.map(m => visibleMarkup(m,w,h));
    const delta = clampAnnotationMove(originals,(pt[0]-(x+u)/2)/w,(pt[1]-(y+v)/2)/h,w,h);
    return originals.map(m => shiftedMarkup(m,...delta));
  }
  function drop(pt) {
    if (!source || locked(source.key)) return;
    if (pt[0]<source.xOffset || pt[0]>source.xOffset+source.img.w || pt[1]<0 || pt[1]>source.img.h) {
      message(tx('Place the markups on their original sheet.')); return;
    }
    const now = new Date().toISOString();
    try {
      const copies = translated(pt).map(m => ({...m, id:'mk_'+crypto.randomUUID(),
        rfi_id:'', created_at:now, updated_at:now}));
      commit([...markups,...copies]);
      setChosen(copies.map(m=>m.id)); reset();
    } catch (error) { message(error.message); }
  }
  function down(e) {
    if (e.button !== 0 || spaceRef.current) return;
    e.stopPropagation();
    if (press.current) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    const pt = toImage(e.clientX,e.clientY);
    press.current = {id:e.pointerId,pt};
    setCursor(pt);
    if (!placing && !polygon) setVertices([pt]);
  }
  function up(e) {
    if (press.current?.id !== e.pointerId) return;
    e.stopPropagation();
    const start = press.current.pt, pt = toImage(e.clientX,e.clientY);
    press.current = null;
    if (placing) return drop(pt);
    const near = p => Math.hypot(pt[0]-p[0],pt[1]-p[1])*tf.scale < 6;
    if (polygon) {
      if (vertices.length >= 3 && near(vertices[0])) pick(vertices);
      else if (!vertices.length || !near(vertices.at(-1))) setVertices([...vertices,pt]);
    } else if (near(start)) { toggle(pt); reset(); }
    else pick(corners(box(start,pt)));
  }
  useEffect(() => {
    if (placing && !picked.length) setPlacing(false);
  }, [placing, picked.length]);
  useEffect(() => {
    const key = e => {
      if (e.target.closest?.('input,textarea,select,[contenteditable=true],[role=dialog]')) return;
      if (e.key === 'Escape') { clear(); close(); }
      else if (e.key === 'Enter' && polygon && vertices.length>=3) pick(vertices);
      else if (e.key === 'Delete' || e.key === 'Backspace') {
        if (vertices.length) setVertices(vertices.slice(0,-1));
        else erase();
      } else if (notes && (e.metaKey || e.ctrlKey) && e.key.toLowerCase()==='a') {
        if (!placing) setChosen(rows.map(m=>m.id));
      } else if (notes && (e.metaKey || e.ctrlKey) && e.key.toLowerCase()==='c') copy();
      else if (!notes && (e.metaKey || e.ctrlKey) && e.key.toLowerCase()==='c') { if (canEdit) onCopy?.(); }
      else if (!notes && (e.metaKey || e.ctrlKey) && e.key.toLowerCase()==='x') { if (canEdit) onCut?.(); }
      else if (!notes && (e.metaKey || e.ctrlKey) && e.key.toLowerCase()==='v') { if (canPaste) onPaste?.(); }
      else if (!notes && !e.metaKey && !e.ctrlKey && !e.altKey && e.key.toLowerCase()==='r' && canEdit) { onRotate?.(1); }
      else if (!notes && !e.metaKey && !e.ctrlKey && e.shiftKey && e.key.toLowerCase()==='h' && canEdit) { onFlip?.('h'); }
      else if (!notes && !e.metaKey && !e.ctrlKey && e.shiftKey && e.key.toLowerCase()==='v' && canEdit) { onFlip?.('v'); }
      else return;
      e.preventDefault(); e.stopImmediatePropagation();
    };
    window.addEventListener('keydown',key,true);
    return () => window.removeEventListener('keydown',key,true);
  });
  const draft = !cursor || !vertices.length ? [] : polygon ? [...vertices,cursor] : corners(box(vertices[0],cursor));
  let ghost = [];
  if (placing && cursor) { try { ghost = translated(cursor); } catch { /* explain at drop */ } }
  const hint = placing ? tx('Click another room on this sheet to place the copy')
    : polygon ? tx('Click corners, then the first point or Enter')
    : tx('Drag around whole items or click to toggle');
  return <>
    <svg className="room-pick" onPointerDown={down} onPointerUp={up}
      onPointerMove={e => { if (press.current || vertices.length || placing) setCursor(toImage(e.clientX,e.clientY)); }}
      onPointerCancel={reset} onDoubleClick={e => {
        e.stopPropagation(); if (polygon && vertices.length>=3) pick(vertices);
      }}>
      <g transform={`translate(${tf.x} ${tf.y}) scale(${tf.scale})`} pointerEvents="none">
        <g stroke="var(--cobalt)" strokeWidth={2/tf.scale} fill="var(--cobalt)" fillOpacity=".12">
          {picked.map(m => {
            const [[x,y],[u,v]] = rect(m), pad=5/tf.scale;
            return <rect key={m.id} x={x-pad} y={y-pad} width={u-x+2*pad} height={v-y+2*pad}/>;
          })}
          {draft.length>0 && <polygon points={draft.join(' ')} strokeDasharray={`${6/tf.scale} ${3/tf.scale}`}/>}
          {polygon && vertices.map(([x,y],i) => <circle key={i} cx={x} cy={y} r={(i?3:5)/tf.scale} fill="white" fillOpacity={1}/>)}
        </g>
        {source && placing ? <g opacity=".7" transform={`translate(${source.xOffset} 0)`}>
          {ghost.map(m=><AnnotationInk key={m.id} markup={m} panel={source} zoom={tf.scale}/>)}
        </g> : null}
      </g>
    </svg>
    <div className="room-pick-tools" role="group" aria-label={tx('Multi-select options')}
      onPointerDown={e=>e.stopPropagation()} onDoubleClick={e=>e.stopPropagation()}>
      {!placing && <>
        <button aria-pressed={!notes} onClick={()=>{clear();setNotes(false);}}>{tx('Takeoffs')}</button>
        <button aria-pressed={notes} onClick={()=>{clear();setNotes(true);}}>{tx('Markups')}</button>
        <i/>
        <button aria-pressed={!polygon} onClick={()=>{reset();setPolygon(false);}}>{tx('Rectangle')}</button>
        <button aria-pressed={polygon} onClick={()=>{reset();setPolygon(true);}}>{tx('Polygon')}</button>
        <i/>
        <span role="status">{count} {tx('selected')}</span>
        <button disabled={!canEdit} onClick={copy}>{tx('Copy to room')}</button>
        {!notes && <>
          <button disabled={!canEdit} onClick={()=>onCopy?.()} title={tx('Copy selected takeoffs (⌘C)')}>{tx('Copy')}</button>
          <button disabled={!canEdit} onClick={()=>onCut?.()} title={tx('Cut selected takeoffs (⌘X)')}>{tx('Cut')}</button>
          <button disabled={!canPaste} onClick={()=>onPaste?.()} title={tx('Paste takeoffs (⌘V)')}>{tx('Paste')}</button>
          <i/>
          <button disabled={!canEdit} onClick={()=>onRotate?.(1)} title={tx('Rotate 90° clockwise (R)')}>{tx('Rotate 90°')}</button>
          <button disabled={!canEdit} onClick={()=>onFlip?.('h')} title={tx('Flip horizontal (⇧H)')}>{tx('Flip H')}</button>
          <button disabled={!canEdit} onClick={()=>onFlip?.('v')} title={tx('Flip vertical (⇧V)')}>{tx('Flip V')}</button>
        </>}
        <button disabled={!canEdit} onClick={erase}>{tx('Delete')}</button>
        <button onClick={clear}>{tx('Clear')}</button>
      </>}
      <button onClick={placing ? reset : close}>{placing ? tx('Cancel') : tx('Done')}</button>
      <small>{hint}</small>
    </div>
  </>;
}
