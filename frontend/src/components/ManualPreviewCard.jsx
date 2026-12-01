import React from 'react';
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

export default function ManualPreviewCard({left,top,tag,area,message,evidence,staged,canCorrect,canUndo,onCorrect,onUndo,onTraceBoundary}) {
  return <div data-manual-assistance role="status" aria-live="polite"
    onPointerDown={e=>e.stopPropagation()} onPointerMove={e=>e.stopPropagation()} onDoubleClick={e=>e.stopPropagation()}
    style={{position:'absolute',left,top,width:280,zIndex:9,padding:'10px 12px',background:'var(--paper-bright)',color:'var(--ink)',
      border:`1px solid ${evidence?.mismatch?'var(--c-warning)':'var(--cobalt)'}`,boxShadow:'var(--shadow-1)',fontSize:12,lineHeight:1.45,cursor:'default',pointerEvents:'none'}}>
    {evidence?.label&&<div style={{fontWeight:700}}>{evidence.label}</div>}
    {area!=null&&<div style={{fontWeight:700,fontFamily:'var(--f-mono)'}}>{area.toFixed(2)} SF {tag?`· ${tag}`:''}</div>}
    {evidence?.printedSf!=null&&<div data-area-comparison style={{color:evidence.mismatch?'#a06508':'var(--ink-soft)'}}>
      {evidence.referenceSource||tx("Nearby plan label")}: {evidence.printedSf}{" "}{tx("SF · measured")}{" "}{evidence.difference>=0?'+':''}{evidence.difference.toFixed(1)}%
      {evidence.mismatch&&" " + tx("— check the boundary and scale")}
    </div>}
    {evidence?.spansRooms&&<div data-boundary-warning style={{color:'#a06508'}}><Tx k={"Boundary includes <0/> room labels — close a gap or trace the boundary."} c={[evidence.roomCount]} /></div>}
    <div>{staged?tx("Review the outline · Enter creates · Esc discards"):message}</div>
    {canCorrect&&<div style={{display:'flex',flexWrap:'wrap',gap:5,marginTop:8}}>
      <button className="ot-btn ot-btn-sm" style={{pointerEvents:'auto'}} type="button" onClick={()=>onCorrect('split')}>{tx("Close gap")}</button>
      <button className="ot-btn ot-btn-sm" style={{pointerEvents:'auto'}} type="button" disabled={!staged&&area==null} onClick={()=>onCorrect('cutout')}>{tx("Exclude object")}</button>
      <button className="ot-btn ot-btn-sm" style={{pointerEvents:'auto'}} type="button" onClick={()=>onCorrect('exclude')}>{tx("Area continues")}</button>
      <button className="ot-btn ot-btn-sm" style={{pointerEvents:'auto'}} type="button" onClick={onTraceBoundary}>{tx("Trace boundary")}</button>
      {canUndo&&<button className="ot-btn ot-btn-sm" style={{pointerEvents:'auto'}} type="button" onClick={onUndo}>{tx("Undo correction")}</button>}
    </div>}
  </div>;
}
