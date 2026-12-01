import React,{useEffect,useRef,useState} from 'react';
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";
export default function TileDirectionChoices({input,conditionId,onApply}){
 const [result,setResult]=useState(null),[busy,setBusy]=useState(false),task=useRef(null);
 const stop=()=>{if(task.current){clearTimeout(task.current.timer);task.current.worker.terminate();task.current=null}};
 useEffect(()=>{stop();setResult(null);setBusy(false);return stop},[input,conditionId]);
 const compare=()=>{
  stop();setResult(null);setBusy(true);
  try{
   const worker=new Worker(new URL('../suites/flooring/tile/directions.worker.js',import.meta.url),{type:'module'});
   const finish=data=>{if(task.current?.worker!==worker)return;stop();setBusy(false);setResult(data)};
   task.current={worker,timer:setTimeout(()=>finish({error:tx("Direction comparison took too long. Keep the current layout or try fewer rooms.")}),45000)};
   worker.onmessage=e=>finish(e.data);worker.onerror=()=>finish({error:tx("Could not compare directions. Your current layout is unchanged.")});
   worker.postMessage({input,conditionId});
  }catch{setBusy(false);setResult({error:tx("Direction comparison is unavailable in this browser.")})}
 };
 return <div data-tile-directions style={{marginBottom:10,padding:8,border:'1px solid var(--ink-faint)',fontSize:12}}>
  <button className="ot-btn ot-btn-sm" onClick={compare} disabled={!input||busy}>{busy?tx("Comparing directions…"):tx("Compare tile directions")}</button>
  <div style={{color:'var(--ink-muted)',marginTop:4}}>{tx("Compare the whole condition, including cuts and reusable offcuts. Choose a direction to apply.")}</div>
  {result?.error&&<div role="status">{result.error}</div>}
  {result?.choices&&<div style={{display:'flex',gap:6,flexWrap:'wrap',marginTop:7}}>{result.choices.map(c=><button key={c.angle} data-tile-direction={c.angle} className="ot-btn ot-btn-sm" onClick={()=>onApply(c.angle)}>{c.angle}° · {c.pieces} {" "}<Tx k={"tiles · <0/> SF · <1/>% over net"} c={[c.orderSf.toFixed(2), (100*c.wastePct).toFixed(1)]} /></button>)}</div>}
 </div>;
}
