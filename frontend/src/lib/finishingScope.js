// Estimator-requested scope only. No quantities, product, coverage or prices are supplied.
import { tx } from "../i18n/index.js";
export function finishingScopeOptions(condition = {}) {
  const common = [
    {id:'prep',label:tx("Substrate preparation"),role:'prep',basis:'area_sf',unit:'sf',help:tx("Confirm removal, patching/leveling area and average depth. Add its labor separately.")},
    {id:'moisture',label:tx("Moisture treatment"),role:'moisture_barrier',basis:'area_sf',unit:'gal',help:tx("Confirm testing, required system, treated area and supplier coverage; no treatment is assumed.")},
    {id:'transitions',label:tx("Transitions / exposed edges"),role:'transition',basis:'manual',unit:'lf',help:tx("Measure the actual doorway or exposed-edge run. A shared wall is not a threshold.")},
  ];
  if (['porcelain','ceramic','stone','terrazzo'].includes(condition.flooring_type)) common.push(
    {id:'joints',label:tx("Movement / control joints"),role:'sealant',basis:'manual',unit:'lf',help:tx("Measure the joint runs and confirm filler, backer, depth and treatment details.")});
  if (condition.flooring_type === 'terrazzo') common.push(
    {id:'divider',label:tx("Divider strips"),role:'trim',basis:'manual',unit:'lf',help:tx("Measure the actual divider pattern; floor perimeter is not divider length.")},
    {id:'sealer',label:tx("Terrazzo sealer"),role:'primer',basis:'area_sf',unit:'gal',help:tx("Use the supplier coverage and actual coat count; polishing is separate labor.")});
  return common;
}
export function scopeRow(task, {labor=false,wall=false} = {}) {
  const basis = wall && task.basis === 'area_sf' ? 'wall_sf' : task.basis;
  return {item:`${task.label}${labor?' labor':' — select product and quantity'}`,role:labor?'labor':task.role,
    basis,unit:labor?(basis==='manual'?'lf':'sf'):task.unit,src:'manual',needs_product:!labor,waste_pct:0,
    source:{kind:'scope_review',scope_task:task.id,ref:task.help}};
}
export function hasScopeRow(rows, task, labor=false) {
  return (rows || []).some(r=>(r.role==='labor')===labor && (r.source?.scope_task===task.id || (!labor && (r.need===task.id || (['prep','moisture','transitions'].includes(task.id) && r.role===task.role)))));
}
