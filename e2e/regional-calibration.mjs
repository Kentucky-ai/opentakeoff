// Owned 100-point source, authenticated regional editor and saved-quantity API.
import assert from "node:assert/strict";
import fs from "node:fs";
import { chromium } from "playwright";
import { headerMenuItem } from "./canvasTools.mjs";
const base = process.env.OTP_E2E_URL;
if (!["127.0.0.1", "localhost"].includes(new URL(base).hostname)) throw Error("Use a disposable local tenant.");
const seat = JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE,"utf8"))[0];
const browser = await chromium.launch({ headless:true, executablePath:process.env.OTP_CHROMIUM_PATH });
try {
 const context = await browser.newContext({ viewport:{width:1440,height:1000} });
 const page = await context.newPage();
 const errors=[]; page.on("pageerror",e=>errors.push(e.message));
 const call = async (method,path,data) => {
  const response=await context.request[method](base+path,data?{data}:{});
  assert.equal(response.status(),200,`${path}: ${await response.text()}`); return response.json();
 };
 await call("post","/api/login",{name:seat.email,password:seat.password,accept_terms:true});
 const project=await call("post","/api/projects",{name:"Owned regional calibration",takeoff_mode:"full",
  work_packages:[{id:"paint",label:"Paint",trade:"paint"}],active_work_package_id:"paint"});
 const uploaded=await context.request.post(`${base}/api/projects/${project.id}/upload`,{multipart:{files:{name:"regions.pdf",mimeType:"application/pdf",buffer:fs.readFileSync(process.env.OTP_E2E_PDF)}}});
 assert.equal(uploaded.status(),200);
 await call("put",`/api/projects/${project.id}/canvas/annotations`,{
  sheets:[{sheet_id:"regions.pdf",units_per_px:99,scale_origin:{confirmed:true}}],
  conditions:[{id:"paint",trade:"paint",finish_tag:"P1",label:"Owned paint",work_package_id:"paint",measure_kind:"area",params:{},buildup:[]}],
  shapes:[{id:"left",sheet_id:"regions.pdf",condition_id:"paint",measure_role:"floor_area",verts_norm:[[.1,.1],[.3,.1],[.3,.3],[.1,.3]],computed:{area_sf:999}},
   {id:"right",sheet_id:"regions.pdf",condition_id:"paint",measure_role:"floor_area",verts_norm:[[.6,.1],[.8,.1],[.8,.3],[.6,.3]],computed:{area_sf:999}}],
  sheet_tabs:["regions.pdf"],sheet_group:["regions.pdf"]});
 // Reproduce annotation/tab restoration arriving before the source list.
 await page.route(`**/api/projects/${project.id}/canvas/sheets`,async route=>{
  await new Promise(resolve=>setTimeout(resolve,250)); await route.continue();
 });
 await page.goto(`${base}/projects/${project.id}/canvas`);
 await page.waitForTimeout(1000);
 assert.deepEqual(errors,[]);
 // 2026-11-20: a new viewport (regional) scale is boxed on the sheet (Scale → Viewport scale); the numeric editor
 // ("Regional scales", beside the scale chip) appears once the sheet has one, and edits / adds viewports by numbers.
 try {
  await page.locator('[data-tour="canvas-scale"]').getByRole("button").first().click();
  await page.getByRole("menuitem",{name:/^Viewport scale/}).first().click();
 } catch (error) {
  if (process.env.OTP_E2E_DEBUG_SCREENSHOT) await page.screenshot({path:process.env.OTP_E2E_DEBUG_SCREENSHOT,fullPage:true});
  throw error;
 }
 await page.waitForFunction(()=>[...document.querySelectorAll("canvas")].some(c=>c.width>100),null,{timeout:60000});
 await page.getByRole("button",{name:"Fit sheet to view",exact:true}).click();
 await page.waitForTimeout(800);
 const sheetBox = await page.evaluate(()=>{const c=[...document.querySelectorAll("canvas")].sort((a,b)=>b.getBoundingClientRect().width-a.getBoundingClientRect().width)[0];
  const r=c.getBoundingClientRect(); return {x:r.x,y:r.y,w:r.width,h:r.height};});
 // corners clear of the card at the top; the numeric editor sets the exact edges below
 for (const [fx,fy] of [[.05,.5],[.43,.85]]) { await page.mouse.click(sheetBox.x+sheetBox.w*fx,sheetBox.y+sheetBox.h*fy); await page.waitForTimeout(200); }
 const card = page.getByRole("dialog",{name:"Viewport scale"});
 const scaleSelect = card.locator("select");
 await scaleSelect.selectOption({index:1});
 await card.getByRole("button",{name:"Apply to this box",exact:true}).click();
 // the right-hand takeoff lies outside this first box: the canvas asks before it loses its quantity
 const outside = page.getByRole("button",{name:"Add the viewport",exact:true});
 if (await outside.isVisible().catch(()=>false) || await outside.waitFor({timeout:3000}).then(()=>true,()=>false)) await outside.click();
 await page.getByRole("button",{name:"Regional scales",exact:true}).click();
 async function fill(index,name,bounds,width) {
  await page.getByLabel(`Viewport ${index} name`,{exact:true}).fill(name);
  for (const [edge,value] of ["left","top","right","bottom"].map((edge,n)=>[edge,bounds[n]])) await page.getByLabel(`Viewport ${index} ${edge} edge`,{exact:true}).fill(String(value));
  await page.getByLabel(`Viewport ${index} known width in feet`,{exact:true}).fill(String(width));
 }
 await fill(1,"plan",[0,0,45,100],9);
 await page.getByRole("button",{name:"Add a viewport by numbers",exact:true}).click();
 await fill(2,"detail",[55,0,100,100],18);
 await page.getByRole("checkbox",{name:/I checked these boxes and widths/}).check();
 await page.getByRole("button",{name:"Save viewport changes",exact:true}).click();
 await page.waitForTimeout(1500); // existing debounced annotation write
 const annotations=await call("get",`/api/projects/${project.id}/canvas/annotations`);
 assert.ok(Math.abs(annotations.sheets[0].calibration_regions[0].units_per_px - .1) < 1e-12);
 assert.ok(Math.abs(annotations.sheets[0].calibration_regions[1].units_per_px - .2) < 1e-12);
 await call("post",`/api/projects/${project.id}/canvas/commit`);
 const model=await call("get",`/api/projects/${project.id}/model`);
 assert.equal(model.scope_items[0].measure.area_sf,80);
 assert.equal((await call("get",`/api/projects/${project.id}/canvas/quantity-check`)).status,"passed");
 await page.reload();
 await page.getByRole("button",{name:"Regional scales",exact:true}).click();
 await page.getByLabel("Viewport 1 known width in feet",{exact:true}).waitFor();
 assert.equal(Number(await page.getByLabel("Viewport 1 known width in feet",{exact:true}).inputValue()),9);
 if (process.env.OTP_E2E_REGION_RESTORE === "1") {
  // A named revision carries geometry/conditions. #253 keeps today's ruler.
  const saved = await call("get",`/api/projects/${project.id}/canvas/annotations`);
  await call("post",`/api/projects/${project.id}/canvas/revisions`,{name:"Original regional geometry",
   payload:{conditions:saved.conditions,shapes:saved.shapes,markups:[]}});
  await page.getByLabel("Viewport 1 known width in feet",{exact:true}).fill("18");
  await page.getByRole("checkbox",{name:/I checked these boxes and widths/}).check();
  await page.getByRole("button",{name:"Save viewport changes",exact:true}).click();
  await page.waitForTimeout(1500);
  const scaled = await call("get",`/api/projects/${project.id}/canvas/annotations`);
  assert.equal(scaled.shapes.find(row=>row.id==="left").computed.area_sf,64);
  // Close its tab, then restore through the real revision UI.
  // one open sheet has no tab row (it shows from two tabs or a group): open the set's second sheet from the gallery,
  // then close this sheet's tab
  await page.keyboard.press("Escape");
  await page.getByTitle(/^Plan set — every sheet as a picture/).click();
  await page.locator('[data-sheetkey="regions.pdf#2"] [data-preview-well]').click();
  await page.locator("[data-sheet-row]").waitFor();
  await page.locator("[data-sheet-tab]").filter({has:page.getByRole("button",{name:/^Close /})}).first().getByTitle("Close tab",{exact:true}).click();
  await page.waitForTimeout(1500);
  assert.ok(!(await call("get",`/api/projects/${project.id}/canvas/annotations`)).sheet_tabs.includes("regions.pdf"), "the regions tab is closed");
  // Revisions is a header More-menu item now
  await headerMenuItem(page,"Revisions");
  const revision = page.getByRole("row").filter({hasText:"Original regional geometry"});
  await revision.getByRole("button",{name:"Restore",exact:true}).click();
  await revision.getByRole("button",{name:"Really restore? (auto-backup saved)",exact:true}).click();
  await page.waitForTimeout(1500);
  const restored = await call("get",`/api/projects/${project.id}/canvas/annotations`);
  assert.deepEqual(restored.shapes.map(row=>row.computed.area_sf),[64,64]);
  assert.equal(restored.sheets[0].calibration_regions[0].units_per_px,.2);
  await call("post",`/api/projects/${project.id}/canvas/commit`);
  assert.equal((await call("get",`/api/projects/${project.id}/model`)).scope_items[0].measure.area_sf,128);
  console.log("Closed-tab revision restore retained current regional calibration and saved 128 SF instead of restoring stale 80 SF.");
  const current = await call("get",`/api/projects/${project.id}/canvas/annotations`);
  await call("put",`/api/projects/${project.id}/canvas/annotations`,{...current,base_rev:current.rev,sheet_tabs:["regions.pdf"],sheet_group:["regions.pdf"]});
  await page.reload();
  // the browser brings back the tabs it had (this sheet and the second one, the second in front): go to this sheet's tab
  await page.locator("[data-topbar]").waitFor(); await page.waitForTimeout(1500);
  if (!(await page.getByRole("button",{name:"Regional scales",exact:true}).isVisible())) await page.locator('[data-sheet-tab] .cv-tab-name[title="regions"], [data-sheet-tab] .cv-tab-name').first().click();
  await page.getByRole("button",{name:"Regional scales",exact:true}).waitFor();
  await page.getByText("Rendering sheet…",{exact:true}).waitFor({state:"hidden"});
  const drawing = page.locator("[data-presence-stage] canvas").first();
  await drawing.waitFor();
  const box = await drawing.boundingBox(); assert.ok(box);
  await page.getByRole("button",{name:"Area",exact:true}).click();
  for (const [x,y] of [[.1,.5],[.3,.5],[.3,.7],[.1,.7]]) await page.mouse.click(box.x+box.width*x,box.y+box.height*y);
  await page.keyboard.press("Enter");
  await page.waitForTimeout(1500);
  const drawn = await call("get",`/api/projects/${project.id}/canvas/annotations`);
  if (drawn.shapes.length !== 3 && process.env.OTP_E2E_DEBUG_SCREENSHOT) await page.screenshot({path:process.env.OTP_E2E_DEBUG_SCREENSHOT,fullPage:true});
  assert.equal(drawn.shapes.length,3);
  await call("post",`/api/projects/${project.id}/canvas/commit`);
  const checked = await call("get",`/api/projects/${project.id}/canvas/quantity-check`);
  assert.equal(checked.status,"passed");
  assert.ok(drawn.shapes.find(row=>!["left","right"].includes(row.id)).computed.area_sf>0);
  console.log("Actual manual area drawing persisted a contained regional measurement and passed shared-ruler checking.");
 }
 assert.deepEqual(errors,[]);
 console.log("Regional editor, reload hydration, independent 16/64 SF arithmetic and 80 SF saved scope passed without model calls. Geometry authored through API.");
} finally { await browser.close(); }
