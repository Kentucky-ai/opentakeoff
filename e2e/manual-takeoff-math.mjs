// Actual PDF/browser/API workflow. The oracle below uses elementary geometry,
// never the production measurement modules. External plans stay outside git.
import fs from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { chromium } from 'playwright';
import { pickStandardScale } from './scalePicker.mjs';
import { armTool, armCalibrate } from './canvasTools.mjs';
import * as pdfjs from '../frontend/node_modules/pdfjs-dist/legacy/build/pdf.mjs';

const root = process.env.OTP_UI_ROOT;
assert(root, 'Set OTP_UI_ROOT to a disposable bootstrap tenant');
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8003';
assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname));
const external = process.env.OTP_MANUAL_PDFS;
const report = { completed: false, cases: [], errors: [] }, projects = [];
const output = process.env.OTP_MANUAL_REPORT || path.join(root, 'manual-math.json');
const browser = await chromium.launch({ headless: true, executablePath: process.env.OTP_CHROMIUM_PATH || '/usr/bin/chromium', args: ['--no-sandbox'] });
const context = await browser.newContext({ viewport: { width: 1800, height: 1100 }, storageState: path.join(root, 'session.json') });
const page = await context.newPage();
page.on('pageerror', error => report.errors.push(error.message));
let pid, dims, fileName;
const request = async (method, route, options) => {
  const response = await context.request[method](base + route, options);
  assert(response.ok(), `${route}: ${response.status()} ${await response.text()}`);
  return response.json();
};
const ann = () => request('get', `/api/projects/${pid}/canvas/annotations`);
async function waitSaved(predicate) {
  const end = Date.now() + 25000;
  while (Date.now() < end) { const value = await ann(); if (predicate(value)) return value; await page.waitForTimeout(150); }
  await page.screenshot({ path: path.join(root, 'manual-math-failure.png') }).catch(() => {});
  throw Error('Expected persisted manual measurement did not arrive');
}
const round = n => +n.toFixed(2);
const near = (value, expected, label, tolerance = .021) => assert(Math.abs(value - expected) < tolerance, `${label}: ${value} vs ${expected}`);
const length = pts => pts.slice(1).reduce((n, p, i) => n + Math.hypot(p[0] - pts[i][0], p[1] - pts[i][1]), 0);
const area = pts => Math.abs(pts.reduce((n, p, i) => { const q = pts[(i + 1) % pts.length]; return n + p[0] * q[1] - q[0] * p[1]; }, 0)) / 2;
const perimeter = pts => length([...pts, pts[0]]);
function oracle(shape, condition, sheet) {
  if (shape.measure_role === 'count') return { count: 1 };
  const axes = sheet.calibration_axes;
  const region = sheet.calibration_regions?.find(r => shape.verts_norm.every(([x,y]) => x >= r.bounds_norm[0] && y >= r.bounds_norm[1] && x <= r.bounds_norm[2] && y <= r.bounds_norm[3]));
  const sx = axes?.units_per_px_x ?? region?.units_per_px ?? sheet.units_per_px;
  const sy = axes?.units_per_px_y ?? sx;
  const transform = pts => pts.map(([x,y]) => [x * dims.w * sx, y * dims.h * sy]);
  const pts = transform(shape.verts_norm), holes = (shape.verts_norm_holes || []).map(transform);
  if (shape.measure_role === 'linear') {
    const lf = length(pts);
    return { perimeter_lf: round(lf), area_sf: round(lf * (condition.thickness_in || 0) / 12) };
  }
  if (shape.measure_role === 'surface_area') return { perimeter_lf: round(length(pts)), area_sf: round(length(pts) * shape.height_ft) };
  return { area_sf: round(area(pts) - holes.reduce((n,h) => n + area(h), 0)), perimeter_lf: round(perimeter(pts) + holes.reduce((n,h) => n + perimeter(h), 0)) };
}
function verify(value) {
  const conditions = new Map(value.conditions.map(c => [c.id,c]));
  for (const shape of value.shapes) {
    const expected = oracle(shape, conditions.get(shape.condition_id), value.sheets.find(s => s.sheet_id === shape.sheet_id));
    for (const [key,n] of Object.entries(expected)) near(shape.computed[key], n, `${shape.measure_role} ${key}`, .011);
  }
}
const rail = name => page.locator('[data-tool-rail]').getByRole('button', { name, exact: true });
async function click(x,y, index = 0) {
  const box = await page.locator('[data-presence-stage] > canvas').nth(index).boundingBox();
  assert(box); const px = box.x + box.width * x, py = box.y + box.height * y;
  assert(px > 0 && px < 1800 && py > 0 && py < 1100, 'Point must be visible');
  // A toast over the sheet (e.g. "Drawings read · no schedules found" when the plan index finishes) takes a click meant for
  // the drawing: close it, as a person would, and never let a click land off the sheet unnoticed (integration 2026-11-20:
  // the bow-tie's second point fell on that toast, the drawn area became a valid triangle and was saved).
  const covered = () => page.evaluate(([x, y]) => !document.elementFromPoint(x, y)?.closest('[data-presence-stage]'), [px, py]);
  for (let tries = 0; await covered() && tries < 5; tries++) {
    const toast = page.locator('.ot-toast').filter({ has: page.getByRole('button', { name: 'Dismiss message' }) }).first();
    if (!(await toast.isVisible().catch(() => false))) break;
    await toast.getByRole('button', { name: 'Dismiss message' }).click(); await page.waitForTimeout(250);
  }
  assert(!(await covered()), `the point (${x}, ${y}) is on the sheet, not under a panel or notice`);
  await page.mouse.click(px,py);
}
async function activate(tag) { await page.keyboard.press('Escape'); await page.locator(`[title^="${tag} — press"], [title^="${tag} · click activates"]`).first().click(); }
async function draw(tag, tool, points, finish = true) {
  await activate(tag); await armTool(page, tool);
  const before = (await ann()).shapes.length;
  for (const point of points) await click(...point);
  if (finish) await page.keyboard.press('Enter');
  const value = await waitSaved(a => a.shapes.length === before + 1); verify(value);
  const made = value.shapes.at(-1);
  if(tool !== 'Rectangle') for(const [i,point] of points.entries()) {
    near(made.verts_norm[i][0],point[0],'Clicked normalized X',.002);
    near(made.verts_norm[i][1],point[1],'Clicked normalized Y',.002);
  }
  return made;
}
const conditions = () => [
  { id:'area', finish_tag:'AREA-1', trade:'paint', measure_kind:'area', multiplier:2 },
  { id:'line', finish_tag:'LINE-1', trade:'general', measure_kind:'linear', thickness_in:6, multiplier:1 },
  { id:'wall', finish_tag:'WALL-1', trade:'paint', measure_kind:'area', height_ft:8.375, multiplier:1 },
  { id:'count', finish_tag:'COUNT-1', trade:'electrical', measure_kind:'count', multiplier:3 },
  { id:'volume', finish_tag:'VOLUME-1', trade:'concrete', measure_kind:'volume', params:{depth_ft:.5}, multiplier:1 },
].map((c,i) => ({ color:['#448866','#8855bb','#bb7744','#4477bb','#776655'][i], fill:'#558866', hatch:'solid', buildup:[], ...c }));
async function create(file, label) {
  fileName = path.basename(file);
  const bytes = fs.readFileSync(file), doc = await pdfjs.getDocument({ data:new Uint8Array(bytes), verbosity:0 }).promise;
  const source = await doc.getPage(1), vp = source.getViewport({scale:2});
  dims = { w:vp.width, h:vp.height }; await doc.destroy();   // the exact page box at 2x, as the canvas measures (a 531.5 px page is not 532)
  pid = (await request('post','/api/projects',{data:{name:`Fictional manual math ${label}`}})).id; projects.push(pid);
  await request('post',`/api/projects/${pid}/upload`,{multipart:{files:{name:fileName,mimeType:'application/pdf',buffer:bytes}}});
  const value = await ann();
  await request('put',`/api/projects/${pid}/canvas/annotations`, {data:{...value,base_rev:value.rev,conditions:conditions(),shapes:[],markups:[],sheet_tabs:[fileName],sheets:[{sheet_id:fileName}]}});
  await page.goto(base+`/projects/${pid}/canvas`); await page.locator('[data-tool-rail]').waitFor();
  const view = page.getByRole('button',{name:'View',exact:true}); if (await view.count() && await view.first().isVisible()) await view.first().click();
  await page.locator('[data-presence-stage][data-render-status=ready] > canvas').first().waitFor({timeout:60000});
  // a small landscape sheet opens at 100% under the floating tool settings bar; fit it to the window as a person would,
  // so the clicks land on the drawing, not on the Straight / Curve switch
  await page.getByRole('button',{name:'Fit sheet to view',exact:true}).click().catch(()=>{});
  await page.waitForTimeout(400);
  // the draw style (Straight / Curve) is remembered across projects: start each case straight
  await page.evaluate(()=>localStorage.removeItem('spline_draw_style'));
  // a small sheet opens at 100% with its top under that floating bar: drag the sheet down clear of it with Select
  const sheetBox = await page.locator('[data-presence-stage] > canvas').first().boundingBox();
  if (sheetBox && sheetBox.y < 240) {
    await page.locator('[data-tool-rail]').getByRole('button',{name:'Select',exact:true}).click();
    const x = sheetBox.x + sheetBox.width / 2, y0 = sheetBox.y + sheetBox.height + 40;
    await page.mouse.move(x, y0); await page.mouse.down(); await page.mouse.move(x, y0 + 120, {steps:6}); await page.mouse.move(x, y0 + 240 - sheetBox.y, {steps:6}); await page.mouse.up();
  }
  await page.waitForTimeout(400);
  return { label, sha256:createHash('sha256').update(bytes).digest('hex'), dims, checks:[] };
}
async function scale(label) {
  await pickStandardScale(page, label);
  await waitSaved(a => a.sheets.find(s => s.sheet_id === fileName)?.units_per_px > 0);
  await page.waitForTimeout(450);
}
async function estimate(value) {
  verify(value);
  await request('post',`/api/projects/${pid}/canvas/commit`,{data:{}});
  const model = await request('get',`/api/projects/${pid}/model`);
  for (const condition of value.conditions) {
    const shapes = value.shapes.filter(s => s.condition_id === condition.id);
    if (!shapes.length) continue;
    const expected = shapes.map(s => oracle(s,condition,value.sheets.find(sheet => sheet.sheet_id === s.sheet_id)));
    const mult = condition.multiplier || 1;
    const sf = expected.reduce((n,q)=>n+(q.area_sf||0),0)*mult;
    const lf = expected.reduce((n,q,i)=>n+(shapes[i].measure_role === 'linear' ? q.perimeter_lf : 0),0)*mult;
    const ea = expected.reduce((n,q)=>n+(q.count||0),0)*mult;
    const item = model.scope_items.find(s => s.finish_tag === condition.finish_tag);
    assert(item,`Missing estimate row ${condition.finish_tag}`);
    if(sf) near(item.measure.area_sf,sf,`${condition.finish_tag} estimate SF`);
    if(lf) near(item.measure.perimeter_lf,lf,`${condition.finish_tag} estimate LF`);
    if(ea) assert.equal(item.measure.count,ea);
    if(condition.measure_kind === 'volume') near(item.measure.volume_cy,sf*.5/27,'Estimate volume',.001);
  }
}

try {
  const inputs = process.env.OTP_MANUAL_CASES === 'advanced' ? [] : [[path.join(root,'A101.pdf'),'owned-square'],
    ...[0,90,180,270].map(r=>[new URL(`../backend/tests/fixtures/pdf_parity/corpus/frame-origin-${r}.pdf`,import.meta.url).pathname,`owned-rotation-${r}`])];
  if(external && process.env.OTP_MANUAL_CASES !== 'advanced') for(const [file,label] of [['site-hamburg-ny-15316.pdf','public-plan-A'],['site-bristol-pa-clyde-waite.pdf','public-plan-B']]) inputs.push([path.join(external,file),label]);
  for(const [file,label] of inputs) {
    const receipt = await create(file,label); report.cases.push(receipt);
    // Count genuinely works without any physical calibration.
    await draw('COUNT-1','Count',[[.72,.72]],false); receipt.checks.push('count-without-scale');
    await scale('1/8" = 1\'-0"');
    await draw('AREA-1','Rectangle',[[.15,.15],[.35,.35]],false);
    await draw('AREA-1','Area',[[.45,.15],[.65,.15],[.65,.25],[.55,.25],[.55,.35],[.45,.35]]);
    await draw('LINE-1','Linear',[[.15,.55],[.35,.65]]);
    await draw('WALL-1','Surface Area',[[.45,.55],[.65,.65]]);
    await draw('VOLUME-1','Rectangle',[[.75,.15],[.85,.25]],false);
    receipt.checks.push('rectangle-area','concave-area','diagonal-border','wall-height','volume-depth');
    const beforeInvalid = (await ann()).shapes.length;
    await activate('AREA-1'); await rail('Area').click();
    for(const point of [[.15,.8],[.35,.9],[.15,.9],[.35,.8]]) await click(...point);
    await page.keyboard.press('Enter'); await page.getByText('The boundary crosses itself. Trace a simple area before finishing.',{exact:true}).waitFor();
    assert.equal((await ann()).shapes.length,beforeInvalid); receipt.checks.push('self-crossing-refused');
    await page.keyboard.press('Escape'); await armTool(page, 'Rectangle cutout'); await click(.2,.2); await click(.25,.25);
    const cut = await waitSaved(a => a.shapes.some(s => s.verts_norm_holes?.length)); verify(cut);
    const original = cut.shapes.find(s => s.verts_norm_holes?.length); const cutArea = original.computed.area_sf;
    await page.keyboard.press('Control+z'); await waitSaved(a => !a.shapes.some(s => s.verts_norm_holes?.length));
    await page.keyboard.press('Control+Shift+z'); await waitSaved(a => a.shapes.some(s => s.id === original.id && s.computed.area_sf === cutArea));
    receipt.checks.push('area-hole','undo-redo-cut');
    if(label==='owned-square') {
      await page.keyboard.press('Escape'); await page.locator('[data-tool-rail]').getByRole('button',{name:'Select',exact:true}).click(); await click(.3,.3);
      await page.keyboard.press('Control+c'); const beforeCopy=(await ann()).shapes.length; await page.keyboard.press('Control+v');
      const copied=await waitSaved(a=>a.shapes.length===beforeCopy+1); verify(copied);
      const duplicate=copied.shapes.at(-1); assert.equal(duplicate.verts_norm_holes.length,1);
      near(duplicate.computed.area_sf,cutArea,'Clipboard preserves net hole area',.011);
      const edge=await draw('AREA-1','Rectangle',[[.85,.75],[.99,.99]],false);
      await page.keyboard.press('Escape'); await page.locator('[data-tool-rail]').getByRole('button',{name:'Select',exact:true}).click(); await click(.92,.85);
      await page.keyboard.press('Control+c');const beforeEdge=(await ann()).shapes.length;await page.keyboard.press('Control+v');
      const edgeCopy=await waitSaved(a=>a.shapes.length===beforeEdge+1); verify(edgeCopy);
      near(edgeCopy.shapes.at(-1).computed.area_sf,edge.computed.area_sf,'Page-edge copy must not shrink',.011);
      receipt.checks.push('clipboard-preserves-cutout','page-edge-copy-preserves-area');
    }
    await page.keyboard.press('Escape'); await armTool(page, 'Rectangle cutout'); await click(.52,.52); await click(.58,.68);
    const split = await waitSaved(a => a.shapes.filter(s => s.measure_role === 'surface_area').length === 2); verify(split);
    receipt.checks.push('split-wall-from-exact-length');
    await estimate(await ann()); receipt.checks.push('estimate-reconciliation-multipliers');
    for(const nextScale of ['1/4" = 1\'-0"','1:50']) {
      const previous = await ann(), previousScale = previous.sheets[0].units_per_px;
      await scale(nextScale);
      const changed = await waitSaved(a => a.sheets[0].units_per_px !== previousScale && a.shapes[1].computed.area_sf !== previous.shapes[1].computed.area_sf);
      verify(changed); await estimate(changed); receipt.checks.push(`rescale-${nextScale}`);
    }
    const saved = await ann(); await page.reload(); await page.locator('[data-tool-rail]').waitFor(); await page.waitForTimeout(900);
    const reopened = await ann(); verify(reopened);
    assert.deepEqual(reopened.shapes.map(s=>s.computed),saved.shapes.map(s=>s.computed));
    receipt.checks.push('reload-preserves-quantities');
    if(label==='owned-square') await page.screenshot({path:path.join(root,'manual-math-owned.png')});
    console.log(`PASS ${label}: ${receipt.checks.length} mathematical/browser checks`);
  }
  // Custom calibration and supported mixed-scale inspection use actual UI
  // controls. Malformed/cross-region/cross-sheet input must have no effect.
  const advanced = await create(path.join(root,'A101.pdf'),'custom-regional-axes'); report.cases.push(advanced);
  await armCalibrate(page); await click(.1,.45); await click(.3,.45);
  await page.getByLabel('Known length in feet',{exact:true}).fill('12'); await page.getByRole('button',{name:'Apply',exact:true}).click();
  await waitSaved(a=>Math.abs(a.sheets[0].units_per_px-.05)<.001);
  await draw('AREA-1','Rectangle',[[.15,.15],[.35,.35]],false);
  advanced.checks.push('custom-dimension-calibration');
  async function checkAndDimension(expected, canRecalibrate = true) {
    await page.keyboard.press('Escape'); await armTool(page,'Check a dimension'); await click(.15,.55); await click(.35,.65);
    await page.getByPlaceholder("feet (12'6 ok)",{exact:true}).fill(String(expected));
    await page.getByText(/Matches — the scale checks out/).waitFor();
    assert.equal(await page.getByRole('button',{name:'Recalibrate to this',exact:true}).count(),canRecalibrate ? 1 : 0);
    await page.getByRole('button',{name:'Measure another',exact:true}).click();
    await page.keyboard.press('Escape'); await page.keyboard.press('n'); await click(.15,.55); await click(.35,.65);
    const value=await waitSaved(a=>a.markups.some(m=>m.type==='dimension'));
    near(value.markups.find(m=>m.type==='dimension').len_ft,expected,'Dimension annotation');
    await page.keyboard.press('Escape');
  }
  await checkAndDimension(Math.hypot(12,6)); advanced.checks.push('custom-check-and-dimension');
  if(!await page.locator('[data-quantity-readout]').count()){await page.getByTitle(/^More — setup, view prefs/).first().click();await page.locator('[data-tool-menu]').getByRole('menuitemcheckbox',{name:/^Readout/}).or(page.locator('[data-tool-menu]').getByRole('button',{name:/^Readout/})).first().click();await page.keyboard.press('Escape');}
  await activate('WALL-1'); await armTool(page, 'Surface Area'); await click(.2,.7); await page.keyboard.press('q'); await click(.3,.6); await click(.4,.7);
  const readout=await page.locator('[data-quantity-readout]').innerText();
  const preview=Number(readout.match(/([\d,.]+)\s+SF wall/)?.[1].replaceAll(',',''));
  assert(Number.isFinite(preview),'Curved wall must have a surface preview');
  await page.keyboard.press('Enter'); const arc=await waitSaved(a=>a.shapes.some(s=>s.measure_role==='surface_area'));
  const curvedWall=arc.shapes.find(s=>s.measure_role==='surface_area');
  near(curvedWall.computed.perimeter_lf,Math.PI*6,'Semicircular wall length',.05);
  near(curvedWall.computed.area_sf,Math.PI*6*8.375,'Semicircular wall surface',.4);
  near(preview,curvedWall.computed.area_sf,'Arc preview equals saved surface',.11);
  verify(arc); advanced.checks.push('circular-wall-analytic-length','circular-wall-preview-equals-save');
  await activate('LINE-1'); await rail('Linear').click(); for(const p of [[.5,.7],[.6,.7],[.6,.8]]) await click(...p);
  assert((await page.locator('[data-quantity-readout]').innerText()).includes('LF'),'Open run preview uses length');
  assert(!(await page.locator('[data-quantity-readout]').innerText()).includes('perim'),'Open run must not preview a closed polygon');
  await page.keyboard.press('Enter'); await waitSaved(a=>a.shapes.some(s=>s.measure_role==='linear'));
  advanced.checks.push('open-run-preview-uses-length');
  async function ruler(extra) {
    await page.goto(base+'/projects/'+pid); // close the canvas before fixture edits
    const value=await ann();
    await request('put',`/api/projects/${pid}/canvas/annotations`,{data:{...value,base_rev:value.rev,shapes:[],markups:[],sheets:[{sheet_id:fileName,units_per_px:999,...extra}]}});
    await page.goto(base+`/projects/${pid}/canvas`); await page.locator('[data-presence-stage][data-render-status=ready] > canvas').first().waitFor({timeout:60000});
  }
  await ruler({calibration_axes:{schema_version:'opentakeoff.calibration_axes.v1',confirmed:true,units_per_px_x:.05,units_per_px_y:.1}});
  await draw('AREA-1','Rectangle',[[.15,.15],[.35,.35]],false);
  await draw('LINE-1','Linear',[[.15,.55],[.35,.65]]);
  await draw('WALL-1','Surface Area',[[.45,.55],[.65,.65]]);
  await checkAndDimension(Math.hypot(12,12),false);
  await estimate(await ann()); advanced.checks.push('axis-area-line-surface','axis-check-and-dimension','axis-estimate');
  await ruler({calibration_regions:[
    {schema_version:'opentakeoff.calibration_region.v1',id:'left',confirmed:true,bounds_norm:[0,0,.45,1],units_per_px:.05},
    {schema_version:'opentakeoff.calibration_region.v1',id:'right',confirmed:true,bounds_norm:[.55,0,1,1],units_per_px:.1},
  ]});
  await draw('AREA-1','Rectangle',[[.15,.15],[.35,.35]],false);
  await draw('AREA-1','Rectangle',[[.6,.15],[.8,.35]],false);
  await draw('LINE-1','Linear',[[.15,.55],[.35,.65]]);
  await draw('WALL-1','Surface Area',[[.65,.55],[.85,.65]]);
  await checkAndDimension(Math.hypot(12,6),false);
  await estimate(await ann()); advanced.checks.push('regional-area-line-surface','regional-check-and-dimension','regional-estimate');
  const beforeCross=await ann(); await activate('LINE-1'); await rail('Linear').click(); await click(.3,.8); await click(.7,.8); await page.keyboard.press('Enter');
  await page.getByText(/Geometry crosses, touches or overlaps calibration regions/).first().waitFor();
  assert.deepEqual((await ann()).shapes,beforeCross.shapes); advanced.checks.push('cross-region-no-effect');
  // Grouped sheets have a screen gap, which must never become wall length.
  const second='second.pdf'; await request('post',`/api/projects/${pid}/upload`,{multipart:{files:{name:second,mimeType:'application/pdf',buffer:fs.readFileSync(new URL('../backend/tests/fixtures/pdf_parity/corpus/frame-origin-90.pdf',import.meta.url))}}});
  await page.goto(base+'/projects/'+pid); const group=await ann();
  await request('put',`/api/projects/${pid}/canvas/annotations`,{data:{...group,base_rev:group.rev,shapes:[],markups:[],sheet_tabs:[fileName,second],sheet_group:[fileName,second],sheets:[fileName,second].map(sheet_id=>({sheet_id,units_per_px:.05,scale_origin:{confirmed:true}}))}});
  await page.goto(base+`/projects/${pid}/canvas`); await page.locator('[data-presence-stage][data-render-status=ready] > canvas').nth(1).waitFor({timeout:60000});
  await activate('WALL-1'); await armTool(page, 'Surface Area'); await click(.5,.5,0); await click(.5,.5,1); await page.keyboard.press('Enter');
  await page.getByText(/That trace crosses onto another sheet/).first().waitFor(); assert.equal((await ann()).shapes.length,0);
  advanced.checks.push('grouped-wall-span-no-effect');
  await draw('AREA-1','Rectangle',[[.15,.15],[.35,.35]],false);
  await page.keyboard.press('Escape'); await page.locator('[data-tool-rail]').getByRole('button',{name:'Select',exact:true}).click(); await click(.3,.3,0); await page.keyboard.press('Control+c');
  const destination=await page.locator('[data-presence-stage] > canvas').nth(1).boundingBox();
  await page.mouse.move(destination.x+destination.width*.3,destination.y+destination.height*.3); await page.keyboard.press('Control+v');
  const pasted=await waitSaved(a=>a.shapes.length===2), onSecond=pasted.shapes.find(s=>s.sheet_id===second);
  assert(onSecond,'Paste must use the sheet under the pointer');
  near(onSecond.computed.area_sf,pasted.shapes[0].computed.area_sf,'Cross-sheet copy preserves physical area',.011);
  near(onSecond.computed.perimeter_lf,pasted.shapes[0].computed.perimeter_lf,'Cross-sheet copy preserves physical perimeter',.011);
  const targetDoc=await pdfjs.getDocument({data:new Uint8Array(fs.readFileSync(new URL('../backend/tests/fixtures/pdf_parity/corpus/frame-origin-90.pdf',import.meta.url))),verbosity:0}).promise;
  const targetPage=await targetDoc.getPage(1), targetVp=targetPage.getViewport({scale:2});await targetDoc.destroy();
  const targetPoints=onSecond.verts_norm.map(([x,y])=>[x*targetVp.width*.05,y*targetVp.height*.05]);
  near(onSecond.computed.area_sf,round(area(targetPoints)),'Cross-sheet paste area',.011);
  near(onSecond.computed.perimeter_lf,round(perimeter(targetPoints)),'Cross-sheet paste perimeter',.011);
  await request('post',`/api/projects/${pid}/canvas/commit`,{data:{}});
  const pastedModel=await request('get',`/api/projects/${pid}/model`);
  near(pastedModel.scope_items.find(s=>s.finish_tag==='AREA-1').measure.area_sf,pasted.shapes.reduce((n,s)=>n+s.computed.area_sf,0)*2,'Cross-sheet estimate');
  advanced.checks.push('cross-sheet-paste-recomputes-frame','cross-sheet-estimate');
  console.log(`PASS custom/regional/axes/grouped: ${advanced.checks.length} checks`);
  assert.deepEqual(report.errors,[]); report.completed=true;
} catch(error) {
  report.failure=error.message; await page.screenshot({path:path.join(root,'manual-math-failure.png')});
  console.error((await page.locator('body').innerText()).slice(-1400)); throw error;
} finally {
  fs.writeFileSync(output,JSON.stringify(report,null,2)+'\n');
  for(const id of projects) await context.request.delete(base+`/api/projects/${id}`);
  await browser.close();
}
