import assert from "node:assert/strict";
import { restoreRevisionShapes } from "../frontend/src/lib/revisionRestore.mjs";
import { regionFromReference } from "../frontend/src/lib/calibration.js";

// #253's existing restore mechanism, extended with a current regional frame.
const shape = {id:"left",sheet_id:"closed.pdf",condition_id:"paint",measure_role:"floor_area",
  verts_norm:[[.1,.1],[.3,.1],[.3,.3],[.1,.3]],computed:{area_sf:999}};
const payload = {conditions:[{id:"paint",trade:"paint",measure_kind:"area"}],shapes:[shape,{...shape,id:"right",
  verts_norm:[[.6,.1],[.8,.1],[.8,.3],[.6,.3]]}]};
let frames = 0;
const dims = {w:640.5,h:441.5};
const calibration = {calibration_regions:[regionFromReference("plan",[0,0,.45,1],28.8225,dims),
  regionFromReference("detail",[.55,0,1,1],57.645,dims)]};
const before = structuredClone(payload);
const restored = await restoreRevisionShapes(payload,async () => { frames++; return {dims,upp:99,calibration}; });
assert.equal(frames,1);
// 0.2*640.5*0.1 = 12.81 ft, 0.2*441.5*0.1 = 8.83 ft.
assert.equal(restored[0].computed.area_sf,113.1123);   // full precision (0.2 x 640.5 x 0.1 ... ft), shown as 113.11
assert.equal(restored[1].computed.area_sf,452.4492);
assert.deepEqual(payload,before);
const changed = structuredClone(calibration);
changed.calibration_regions[0].units_per_px=.2;
assert.equal((await restoreRevisionShapes(payload,()=>({dims,upp:0,calibration:changed})))[0].computed.area_sf,452.4492);
const crossing = {...shape,verts_norm:[[.3,.1],[.7,.1],[.7,.3],[.3,.3]]};
await assert.rejects(restoreRevisionShapes({shapes:[shape,crossing]},()=>({dims,upp:99,calibration})),/crosses/);
await assert.rejects(restoreRevisionShapes(payload,()=>null),/Cannot restore/);
await assert.rejects(restoreRevisionShapes({shapes:[shape]},()=>({dims,upp:.1,calibration:{scale_origin:{confirmed:false}}})),/Confirm/);
await assert.rejects(restoreRevisionShapes({shapes:[{...shape,verts_norm:[[NaN,0]]}]},()=>({dims,upp:1})),/malformed/);
await assert.rejects(restoreRevisionShapes(payload,()=>({dims,upp:99,calibration:{...calibration,calibration_axes:{x:.1,y:.2}}})),/supported method/);
assert.equal((await restoreRevisionShapes({shapes:[{measure_role:"count",computed:{count:99}}]},()=>{throw Error("No ruler needed");}))[0].computed.count,1);
// Preserve uniform current-ruler behavior inherited from #253.
assert.equal((await restoreRevisionShapes({shapes:[shape]},()=>({dims:{w:1000,h:1000},upp:.05})))[0].computed.area_sf,100);
console.log("Existing revision restoration uses current uniform/contained-region rulers, fractional frames and closed-sheet lookup; failures are atomic and counts bypass source scale.");
