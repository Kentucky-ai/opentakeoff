import {figureTileJob} from './tileJob.js';
self.onmessage=event=>{
 const {input,conditionId}=event.data;
 try{
  const source=input.conditions.find(c=>c.id===conditionId);
  if(!source)throw Error('Choose a tile condition first.');
  const choices=[0,45,90].map(angle=>{
   const condition={...source,tile_setup:{...source.tile_setup,rotation_deg:angle}};
   const job=figureTileJob({...input,conditions:[condition],rooms:(input.rooms||[]).filter(r=>r.condId===conditionId)});
   const agg=job.byCond[conditionId],p=agg?.primary;
   if(!p||agg.errors?.length)throw Error(agg?.errors?.[0]?.message||'This direction has no valid tile layout.');
   return {angle,pieces:p.whole,orderSf:p.orderSf,netSf:p.netSf,wastePct:p.wastePct};
  });
  self.postMessage({choices});
 }catch(error){self.postMessage({error:error.message})}
};
