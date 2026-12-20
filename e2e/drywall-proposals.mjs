// Owned source and normal wall/citation/review controls; no model calls.
import assert from "node:assert/strict";
import fs from "node:fs";
import { chromium } from "playwright";
import { execFileSync } from "node:child_process";
const base = process.env.OTP_E2E_URL;
if (!["127.0.0.1","localhost"].includes(new URL(base).hostname)) throw Error("Use a disposable local tenant.");
const seat = JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE,"utf8"))[0];
const browser = await chromium.launch({headless:true,executablePath:process.env.OTP_CHROMIUM_PATH});
// Fixtures: OTP_E2E_SPEC_PDF (any owned specification PDF; defaults to the fictional demo manual OpenTakeoff writes for
// its sandbox, backend/sandbox_assets/demo-specs.pdf) and OTP_E2E_AGENT_TOKEN (minted here with e2e/agent-token.py
// for the signed-in seat when unset, and removed afterwards). agent-token.py refuses unless DATABASE_URL is local; a
// files-store tenant has no database, so a local placeholder URL is passed to it only when none is set.
const specPdf = process.env.OTP_E2E_SPEC_PDF || new URL("../backend/sandbox_assets/demo-specs.pdf", import.meta.url).pathname;
const python = process.env.OTP_E2E_PYTHON || "python3", tokenId = `drywall-proposals-${Date.now()}`;
const tokenEnv = { ...process.env, DATABASE_URL: process.env.DATABASE_URL || "postgresql://127.0.0.1/otp-e2e-files-store" };
let mintedToken = false;
try {
  const context = await browser.newContext({viewport:{width:1440,height:1000}}), page = await context.newPage(), errors = [];
  let agentToken = process.env.OTP_E2E_AGENT_TOKEN;
  if (!agentToken) {
    agentToken = execFileSync(python, ["e2e/agent-token.py", "create", tokenId, seat.email.trim().toLowerCase()], { env: tokenEnv, encoding: "utf8" }).trim();
    mintedToken = true;
  }
  const agent = await browser.newContext({extraHTTPHeaders:{"X-Spline-Agent-Token":agentToken}});
  page.on("pageerror",e=>errors.push(e.message));
  const call = async (method,path,data,ctx=context) => {
    const r = await ctx.request[method](base+path,data?{data}:{});
    assert.equal(r.status(),200,`${path}: ${await r.text()}`); return r.json();
  };
  await call("post","/api/login",{name:seat.email,password:seat.password,accept_terms:true});
  await call("put","/api/company/suites",{on:["flooring","drywall"]});
  const template = await call("post","/api/library/templates/assembly",{starter_id:"drywall_board_purchase"});
  const project = await call("post","/api/projects",{name:"Owned cited wall proposals",takeoff_mode:"full",
    work_packages:[{id:"walls",label:"Walls",trade:"drywall",suite_id:"drywall"}],active_work_package_id:"walls"});
  const prefix = `/api/projects/${project.id}`;
  for (const [name, file] of [["A101.pdf", process.env.OTP_E2E_PDF], ["specifications.pdf", specPdf]]) {
    const r = await context.request.post(base+prefix+"/upload",{multipart:{files:{name,mimeType:"application/pdf",buffer:fs.readFileSync(file)}}});
    assert.equal(r.status(),200,await r.text());
  }
  await call("put",prefix+"/canvas/annotations",{sheets:[{sheet_id:"A101.pdf",units_per_px:.025,scale_origin:{confirmed:true}}],
    conditions:[{id:"wall",trade:"drywall",work_package_id:"walls",finish_tag:"W1",label:"Owned wall",measure_kind:"area",params:{},buildup:[]}],
    shapes:[],sheet_tabs:["A101.pdf"],sheet_group:["A101.pdf"]});
  await page.goto(`${base}/projects/${project.id}/canvas`);
  await page.getByText("Assisted Drywall wall inputs",{exact:true}).click();
  await page.getByLabel("Drywall wall type",{exact:true}).fill("W1");
  await page.getByLabel("Drywall default wall height",{exact:true}).fill("8");
  for (const [label,value] of [["Sides","2"],["Board layers","2"],["Board width (ft)","4"],["Board length (ft)","8"],
    ["Minimum deducted opening (SF)","0"],["Insulation layers (0 for none)","1"],["Board waste (%)","10"]])
    await page.getByLabel(`Drywall ${label}`,{exact:true}).fill(value);
  await page.getByText("Optional drawing reference",{exact:true}).click();
  await page.getByLabel("Drywall reference document",{exact:true}).selectOption("specifications.pdf");
  await page.getByRole("button",{name:"Apply wall inputs",exact:true}).click();
  await page.getByLabel("Company assembly", { exact: true }).click(); await page.locator(`[role="option"][data-value="${template.id}"]`).click();
  await page.getByRole("button",{name:"Apply assembly",exact:true}).click();
  await page.waitForTimeout(1500);
  // The owned A101 fixture is a single 400 pt square (edges at 1/6 and 5/6 of the page); its top wall is the one
  // straight 20 ft run. The tracer follows the closed square (80 LF, refused by the one-straight-run Drywall
  // policy), so the run is bounded at its two corners and the guided candidate is the one proposed.
  const traced = await call("post",prefix+"/canvas/agent-candidates/analyze/trace_line",{sheet_id:"A101.pdf",point:[.5,1/6],until:[[1/6,1/6],[5/6,1/6]]},agent);
  assert.equal(traced.guided_candidate?.length_ft,20);
  const proposal = await call("post",prefix+"/canvas/agent-candidates/propose",{candidate_ids:[traced.guided_candidate.candidate_id],condition_id:"wall"},agent);
  // traced endpoints land within a thousandth of a render pixel of the corners (799.9992 px): 160 SF to 0.01 SF
  assert.ok(Math.abs(proposal.quantities[0].area_sf-160)<0.01,`traced wall ${proposal.quantities[0].area_sf} SF`);
  assert.equal(proposal.pending_review,true);
  await page.reload();
  await page.getByText("Assisted Drywall wall inputs",{exact:true}).waitFor();
  await page.getByText("Rendering sheet…",{exact:true}).waitFor({state:"hidden"});
  const canvas = page.locator("[data-presence-stage] canvas").first(); await canvas.waitFor();
  await page.waitForFunction(() => {
    const box = document.querySelector("[data-presence-stage] canvas")?.getBoundingClientRect();
    return box?.width > 0 && box?.height > 0;
  });
  const box = await canvas.boundingBox(); assert.ok(box);
  await page.keyboard.press("v"); await page.mouse.click(box.x+box.width/2,box.y+box.height/6);
  await page.getByText("Proposed wall run",{exact:true}).waitFor();
  assert.match(await page.getByRole("region",{name:"Proposed wall review"}).innerText(),/specifications\.pdf/);
  // Use the existing documented Keep shortcut on the selected proposal.
  // General toolbar and focus-mode operability are owned by draft #258.
  await page.keyboard.press("Enter");
  for (let tries = 0; tries < 30; tries++) {
    if ((await call("get",prefix+"/canvas/annotations")).shapes[0].origin.reviewed) break;
    await page.waitForTimeout(400);
  }
  assert.equal((await call("get",prefix+"/canvas/annotations")).shapes[0].origin.reviewed,true);
  // Keep clears the selection. Select the accepted run to edit its openings.
  await page.mouse.click(box.x+box.width/2,box.y+box.height/6);
  await page.getByText("Drywall openings on this run",{exact:true}).click();
  await page.getByRole("button",{name:"Add opening",exact:true}).click();
  for (const [name,value] of [["Start","2"],["Width","3"],["Sill","0"],["Head","7"]])
    await page.getByLabel(`Opening 1 ${name}`,{exact:true}).fill(value);
  await page.getByRole("button",{name:"Apply openings",exact:true}).click(); await page.waitForTimeout(1500);
  await call("post",prefix+"/canvas/commit");
  const model = await call("get",prefix+"/model");
  assert.equal(model.scope_items[0].measure.wall_sf,139);
  assert.equal(model.estimate_lines[0].qty,20);
  assert.equal((await call("get",prefix+"/canvas/quantity-check")).status,"passed");
  // A new default does not resize an already reviewed wall or retain a citation
  // attached to a different height.
  await page.getByLabel("Drywall default wall height",{exact:true}).fill("10");
  await page.getByRole("button",{name:"Apply wall inputs",exact:true}).click();
  let saved;
  for (let tries = 0; tries < 30; tries++) {
    saved = await call("get",prefix+"/canvas/annotations");
    if (saved.conditions[0].height_ft === 10) break;
    await page.waitForTimeout(400);
  }
  assert.equal(saved.conditions[0].height_ft,10);
  assert.equal(saved.conditions[0].parameter_metadata.height_ft.source_refs,undefined);
  assert.equal(saved.shapes[0].height_ft,8);
  await call("post",prefix+"/canvas/commit");
  assert.equal((await call("get",prefix+"/model")).scope_items[0].measure.wall_sf,139);
  assert.deepEqual(errors,[]);
  console.log("Human height/wall/citation form, actual trace proposal, review/openings, 139 SF /20-sheet publication and existing-height preservation passed without model calls.");
} finally {
  if (mintedToken) execFileSync(python, ["e2e/agent-token.py", "remove", tokenId], { env: tokenEnv, stdio: "ignore" });
  await browser.close();
}
