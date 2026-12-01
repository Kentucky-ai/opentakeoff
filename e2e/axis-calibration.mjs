// Owned source: actual human X/Y form, current ruler restore and manual drawing.
import assert from "node:assert/strict";
import fs from "node:fs";
import { chromium } from "playwright";
const base = process.env.OTP_E2E_URL;
if (!["127.0.0.1","localhost"].includes(new URL(base).hostname)) throw Error("Use a disposable local tenant.");
const seat = JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE,"utf8"))[0];
const browser = await chromium.launch({headless:true,executablePath:process.env.OTP_CHROMIUM_PATH});
try {
  const context = await browser.newContext({viewport:{width:1440,height:1000}});
  const page = await context.newPage(), errors = [];
  page.on("pageerror",e=>errors.push(e.message));
  const call = async (method,path,data) => {
    const r = await context.request[method](base+path,data?{data}:{});
    assert.equal(r.status(),200,`${path}: ${await r.text()}`); return r.json();
  };
  await call("post","/api/login",{name:seat.email,password:seat.password,accept_terms:true});
  const project = await call("post","/api/projects",{name:"Owned orthogonal scales",takeoff_mode:"full",
    work_packages:[{id:"paint",label:"Coatings",trade:"paint"}],active_work_package_id:"paint"});
  const prefix = `/api/projects/${project.id}`;
  const upload = await context.request.post(base+prefix+"/upload",{multipart:{files:{name:"axes.pdf",mimeType:"application/pdf",buffer:fs.readFileSync(process.env.OTP_E2E_PDF)}}});
  assert.equal(upload.status(),200);
  // Horizontal & vertical scales are offered only on a sheet that already carries them (new ones
  // are no longer created from the canvas), so the sheet starts with a saved placeholder.
  await call("put",prefix+"/canvas/annotations",{sheets:[{sheet_id:"axes.pdf",units_per_px:99,calibration_axes:{schema_version:"opentakeoff.calibration_axes.v1",units_per_px_x:1,units_per_px_y:1,confirmed:true}}],
    conditions:[{id:"paint",trade:"paint",finish_tag:"P1",label:"Owned coating",work_package_id:"paint",measure_kind:"area",params:{},buildup:[]}],
    shapes:[{id:"area",sheet_id:"axes.pdf",condition_id:"paint",measure_role:"floor_area",verts_norm:[[.1,.1],[.3,.1],[.3,.3],[.1,.3]],computed:{area_sf:999}}],
    sheet_tabs:["axes.pdf"],sheet_group:["axes.pdf"]});
  await page.goto(`${base}/projects/${project.id}/canvas`);
  await page.getByRole("button",{name:"Regional scales",exact:true}).click(); await page.getByText("Horizontal & vertical scales",{exact:true}).click();
  await page.getByLabel("Axis Known horizontal length (ft)",{exact:true}).fill("20");
  await page.getByLabel("Axis Known vertical length (ft)",{exact:true}).fill("40");
  await page.getByRole("checkbox",{name:/I checked both references/}).check();
  await page.getByRole("button",{name:"Apply axis scales",exact:true}).click();
  await page.waitForTimeout(1500); // Existing annotation debounce.
  const calibrated = await call("get",prefix+"/canvas/annotations");
  // units per px depend on the render scale; the physics does not: vertical is twice horizontal (40 ft vs 20 ft over
  // the same full-sheet span on a square sheet) and the area below is 32 SF.
  const ax = calibrated.sheets[0].calibration_axes;
  assert(Math.abs(ax.units_per_px_y / ax.units_per_px_x - 2) < 1e-9, JSON.stringify(ax));
  await call("post",prefix+"/canvas/commit");
  assert.equal((await call("get",prefix+"/model")).scope_items[0].measure.area_sf,32);
  assert.equal((await call("get",prefix+"/canvas/quantity-check")).status,"passed");
  await page.reload();
  await page.getByRole("button",{name:"Regional scales",exact:true}).click(); await page.getByText("Horizontal & vertical scales",{exact:true}).click();
  assert.equal(Number(await page.getByLabel("Axis Known vertical length (ft)",{exact:true}).inputValue()),40);
  const saved = await call("get",prefix+"/canvas/annotations");
  await call("post",prefix+"/canvas/revisions",{name:"Original axis geometry",payload:{conditions:saved.conditions,shapes:saved.shapes,markups:[]}});
  await page.getByLabel("Axis Known vertical length (ft)",{exact:true}).fill("80");
  await page.getByRole("checkbox",{name:/I checked both references/}).check();
  await page.getByRole("button",{name:"Apply axis scales",exact:true}).click();
  await page.waitForTimeout(1500);
  await page.getByTitle("Close tab",{exact:true}).click();
  await page.locator('button[title^="More — setup"]').first().click(); await page.locator('[data-tool-menu]').getByRole('menuitem',{name:/^Revisions/}).first().click();
  const row = page.getByRole("row").filter({hasText:"Original axis geometry"});
  await row.getByRole("button",{name:"Restore",exact:true}).click();
  await row.getByRole("button",{name:"Really restore? (auto-backup saved)",exact:true}).click();
  await page.waitForTimeout(1500);
  const restored = await call("get",prefix+"/canvas/annotations");
  assert.equal(restored.shapes[0].computed.area_sf,64);
  assert(Math.abs(restored.sheets[0].calibration_axes.units_per_px_y / ax.units_per_px_y - 2) < 1e-9, 'restore keeps the current 80 ft ruler');
  await call("post",prefix+"/canvas/commit");
  assert.equal((await call("get",prefix+"/model")).scope_items[0].measure.area_sf,64);
  await call("put",prefix+"/canvas/annotations",{...restored,base_rev:restored.rev,sheet_tabs:["axes.pdf"],sheet_group:["axes.pdf"]});
  await page.goto(`${base}/projects/${project.id}/canvas`);
  await page.getByRole("button",{name:"Regional scales",exact:true}).waitFor();
  await page.getByText("Rendering sheet…",{exact:true}).waitFor({state:"hidden"});
  await page.getByRole("button",{name:"Area",exact:true}).click();
  const box = await page.locator("[data-presence-stage] canvas").first().boundingBox();
  assert.ok(box);
  for (const [x,y] of [[.55,.55],[.75,.55],[.75,.75],[.55,.75]]) await page.mouse.click(box.x+box.width*x,box.y+box.height*y);
  await page.keyboard.press("Enter"); await page.waitForTimeout(1500);
  assert.equal((await call("get",prefix+"/canvas/annotations")).shapes.length,2);
  assert.equal((await call("get",prefix+"/canvas/quantity-check")).status,"passed");
  assert.deepEqual(errors,[]);
  console.log("Actual X/Y form, 32 SF source arithmetic, reload, closed-tab restore to current 64 SF and manual area drawing passed without model calls.");
} finally { await browser.close(); }
