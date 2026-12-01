import React,{useMemo,useState} from 'react';
import {parseExactLength} from '../lib/manualEditing.js';
import { tx } from "../i18n/index.js";

// Always leavable (owner 2026-10-18: "no way to exit out of this when its open"): × and Esc close the card and keep
// the shape, Cancel shape drops it; an unscaled sheet offers Set scale instead of a button that can never enable.
export default function ExactDraftCard({rectangle,units,onPreview,onApply,onClose,onCancel,onSetScale,needsScale,toScreen}){
 const [length,setLength]=useState(''),[width,setWidth]=useState(''),[angle,setAngle]=useState('0');
 const values=useMemo(()=>({length:parseExactLength(length,units),width:parseExactLength(width,units),angle:Number(angle)}),[length,width,angle,units]);
 const preview=onPreview(values),style={width:90,padding:'5px 6px',background:'var(--paper-bright)',color:'var(--ink)',border:'1px solid var(--ink-faint)'};
 return <>{preview.ok&&<svg data-exact-preview style={{position:'absolute',inset:0,width:'100%',height:'100%',pointerEvents:'none',zIndex:10}}><polyline points={preview.points.map(toScreen).concat(rectangle?[toScreen(preview.points[0])]:[]).map(p=>p.join(',')).join(' ')} stroke="var(--cobalt)" fill={rectangle?"rgba(31,63,199,.12)":"none"} strokeWidth="2" strokeDasharray="6 4"/></svg>}<form data-exact-draft onKeyDown={e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();onClose()}}} onPointerDown={e=>e.stopPropagation()} onPointerMove={e=>e.stopPropagation()} onDoubleClick={e=>e.stopPropagation()} onSubmit={e=>{e.preventDefault();if(preview.ok)onApply(values)}} style={{position:'absolute',left:64,bottom:58,zIndex:12,width:300,maxWidth:'calc(100% - 80px)',padding:12,background:'var(--paper-bright)',color:'var(--ink)',border:'1px solid var(--cobalt)',boxShadow:'var(--shadow-pop)',fontSize:12}}>
  <div style={{display:'flex',alignItems:'center',justifyContent:'space-between',gap:8}}><b>{rectangle?tx("Exact rectangle"):tx("Exact next segment")}</b><button type="button" aria-label={tx("Close")} title={tx("Close (Esc) — the shape stays")} onClick={onClose} style={{border:'none',background:'transparent',color:'var(--ink-muted)',cursor:'pointer',fontSize:16,lineHeight:1,padding:'0 2px'}}>×</button></div><div style={{display:'flex',gap:8,marginTop:8,flexWrap:'wrap'}}>
   <label>{tx("Length (")}{units==='metric'?'m':tx("ft / in")})<br/><input autoFocus aria-label={tx("Exact length")} value={length} onChange={e=>setLength(e.target.value)} style={style}/></label>
   {rectangle&&<label>{tx("Width (")}{units==='metric'?'m':tx("ft / in")})<br/><input aria-label={tx("Exact width")} value={width} onChange={e=>setWidth(e.target.value)} style={style}/></label>}
   <label>{tx("Clockwise angle (°)")}<br/><input aria-label={tx("Exact angle")} type="number" step="any" value={angle} onChange={e=>setAngle(e.target.value)} style={style}/></label>
  </div><p role="status" style={{margin:'8px 0',color:preview.ok?'var(--ink)':'var(--ink-muted)'}}>{preview.message}</p>
  <div style={{display:'flex',gap:7,flexWrap:'wrap'}}>{needsScale&&onSetScale?<button className="ot-btn ot-btn-sm" type="button" onClick={onSetScale}>{tx("Set scale")}</button>:<button className="ot-btn ot-btn-sm" type="submit" disabled={!preview.ok}>{rectangle?tx("Create rectangle"):tx("Add point")}</button>}<button className="ot-btn ot-btn-sm" type="button" onClick={onClose}>{tx("Keep drawing")}</button>{onCancel&&<button className="ot-btn ot-btn-sm" type="button" onClick={onCancel}>{tx("Cancel shape")}</button>}</div>
 </form></>;
}
