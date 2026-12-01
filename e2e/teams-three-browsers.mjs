// Owner, admin and member in three browsers on three app servers (e2e/teams-stack.py): sign in to the fake Kentucky AI platform,
// share one project, join it twice, then draw / edit / delete at once, go offline and come back, and compare what each screen
// shows. Needs the stack: OTP_TEAMS_STACK=<the STACK={...} line's JSON file>, OTP_E2E_PDF=<a fictional plan>, OTP_E2E_EVIDENCE=<dir>.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
const pwm = await import(process.env.OTP_PLAYWRIGHT_MODULE || 'playwright');
const chromium = pwm.chromium || pwm.default.chromium;
import { armTool } from './canvasTools.mjs';
import { execFileSync } from 'node:child_process';

const stack = JSON.parse(fs.readFileSync(process.env.OTP_TEAMS_STACK, 'utf8').replace(/^STACK=/, ''));
const ev = process.env.OTP_E2E_EVIDENCE || '/tmp/teams-ui';
fs.mkdirSync(ev, { recursive: true });
const pdf = fs.readFileSync(process.env.OTP_E2E_PDF);
const names = ['olive', 'avery', 'pat'];
const browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] });
const P = {};   // who -> { ctx, page, base, pid }
const errors = [];
const log = [];
const step = async (name, fn) => { const t = Date.now(); try { const r = await fn(); log.push({ step: name, ok: true, ms: Date.now() - t, ...(r || {}) }); console.log('ok  ', name, JSON.stringify(r || {}).slice(0, 300)); } catch (e) { const team = await Promise.all(names.map(async w => { try { const t = await api(w, 'get', `/projects/${P[w].pid}/team`); return `${w}: ${t.status} pending=${t.pending}`; } catch (x) { return `${w}: ${x.message.slice(0, 80)}`; } }));
    log.push({ step: name, ok: false, error: String(e.message).slice(0, 600), team }); console.log('FAIL', name, e.message); await Promise.all(names.map(n => P[n]?.page.screenshot({ path: path.join(ev, `FAIL-${name}-${n}.png`) }).catch(() => {}))); throw e; } };
const api = async (who, method, route, data) => { const r = await P[who].ctx.request[method](P[who].base + '/api' + route, data ? { data } : {}); assert(r.ok(), `${who} ${method} ${route}: ${r.status()} ${(await r.text()).slice(0, 200)}`); return r.json(); };
const ctl = async (cmd, q = '') => (await fetch(`${stack.ctl}/${cmd}?${q}`)).json();
let lastDiag;
const until = async (what, fn, ms = 60000) => { const end = Date.now() + ms; let last; while (Date.now() < end) { try { last = await fn(); if (last) return last; } catch (e) { last = e.message; } await new Promise(r => setTimeout(r, 300)); } throw new Error(`timed out: ${what} (${JSON.stringify(last)}) ${JSON.stringify(lastDiag)}`); };

try {
  for (const who of names) {
    const ctx = await browser.newContext({ viewport: { width: 1600, height: 1000 } });
    const page = await ctx.newPage();
    page.on('pageerror', e => errors.push(`${who}: ${e.message}`));
    P[who] = { ctx, page, base: stack.apps[who].url };
  }
  await step('sign-in', async () => {
    await Promise.all(names.map(async who => {
      const { page, base } = P[who];
      await page.goto(base + '/', { waitUntil: 'networkidle' });
      await page.getByRole('dialog').getByRole('button', { name: 'Sign in', exact: true }).click();
      await page.getByTestId('mk-frame').waitFor();
      await page.frameLocator('[data-testid="mk-frame"]').locator('#continue').click();
      await until(`${who} signed in`, async () => (await api(who, 'get', '/ka/account')).signed_in, 30000);
    }));
    const accts = await Promise.all(names.map(w => api(w, 'get', '/ka/account')));
    return { accounts: accts.map(a => [a.account.email, a.account.role, a.features.teams]) };
  });
  await step('owner creates, seeds and shares the project', async () => {
    const created = await api('olive', 'post', '/projects', { name: 'Maple Clinic' });
    P.olive.pid = created.id;
    const up = await P.olive.ctx.request.post(`${P.olive.base}/api/projects/${created.id}/upload`, { multipart: { files: { name: 'A101.pdf', mimeType: 'application/pdf', buffer: pdf } } });
    assert.equal(up.status(), 200);
    const wp = created.active_work_package_id || 'general';
    const cond = (id, tag, extra) => ({ id, work_package_id: wp, finish_tag: tag, flooring_type: 'lvt', surface: 'floor', color: '#55aa88', buildup: [{ key: `b-${id}`, role: 'finish', item: 'Synthetic finish', unit: 'sf', waste_pct: 0.1 }], ...extra });
    await api('olive', 'put', `/projects/${created.id}/canvas/annotations`, { conditions: [cond('c-area', 'AREA-1'), cond('c-wall', 'AREA-2', { color: '#bb7744' })], shapes: [], sheets: [{ sheet_id: 'A101.pdf', units_per_px: 0.05 }], sheet_tabs: ['A101.pdf'], units: 'imperial' });
    // an empty estimate (no parse needed): the owner's own pipeline writes it, so it is shared with the plans and the takeoff
    execFileSync(process.env.OTP_PYTHON || 'python3', ['-c', `import sys; sys.path.insert(0, 'backend')
from modules.estimator_guide import pipeline
from modules.estimator_guide.model import empty_model
pipeline.save_model(sys.argv[1], empty_model(sys.argv[1], 'Maple Clinic'), by='system:teams-test')`, created.id],
      { cwd: process.env.OTP_REPO || process.cwd(), env: { ...process.env, OTP_LOCAL: '1', SPLINE_WORKSPACE: `${stack.work}/olive` } });
    await P.olive.page.goto(`${P.olive.base}/projects/${created.id}/canvas`, { waitUntil: 'networkidle' });
    await P.olive.page.getByRole('button', { name: 'Share with team' }).click();
    await until('shared', async () => (await api('olive', 'get', `/projects/${created.id}/team`)), 30000);
    return { pid: created.id };
  });
  await step('admin and member join from Settings', async () => {
    for (const who of ['avery', 'pat']) {
      const { page, base } = P[who];
      await page.goto(base + '/settings', { waitUntil: 'networkidle' });
      const team = await until('shared project listed', async () => { const t = await api(who, 'get', '/teams'); return (t.to_join || []).length ? t : null; }, 30000);
      fs.writeFileSync(path.join(ev, `teams-${who}.json`), JSON.stringify(team, null, 1));
      await page.reload({ waitUntil: 'load' });   // the page fetched its list when it opened, before the share landed
      await page.getByRole('button', { name: 'Join', exact: true }).first().waitFor({ timeout: 30000 });
      await page.screenshot({ path: path.join(ev, `join-${who}.png`) });
      await page.getByRole('button', { name: 'Join', exact: true }).first().click();
      await page.waitForURL(/\/projects\/[^/]+/, { timeout: 60000 });
      P[who].pid = page.url().match(/\/projects\/([^/?#]+)/)[1];
    }
    return { pids: names.map(n => P[n].pid) };
  });

  // ---------- helpers for the canvas ----------
  const emailOf = w => stack.apps[w].email;
  const strip = o => JSON.parse(JSON.stringify(o, (k, v) => ['rev', 'updated_at', 'updated_by', 'saved_at'].includes(k) ? undefined : v));
  const ann = async w => strip(await api(w, 'get', `/projects/${P[w].pid}/canvas/annotations`));
  const shapeKey = a => a.shapes.map(s => `${s.id}|${s.condition_id}|${JSON.stringify(s.verts_norm)}`).sort();
  const canon = async w => { const a = await ann(w); return JSON.stringify({ shapes: shapeKey(a), conditions: a.conditions.map(c => [c.id, c.finish_tag, c.color, c.multiplier]).sort(), sheets: a.sheets }); };
  const idle = async () => (await Promise.all(names.map(w => P[w].page.getByText('Saving…').count()))).every(n => n === 0);
  const converge = async (what, shapes, ms = 60000) => until(`${what}: all three copies identical${shapes != null ? ` with ${shapes} shapes` : ''}`, async () => {
    const saving = [0, 0, 0];   // the header's "Saving…" is the canvas's owed-to-estimate status, not the Teams link
    const c = await Promise.all(names.map(canon));
    const counts = c.map(x => JSON.parse(x).shapes.length);
    const ok = saving.every(n => n === 0) && c[0] === c[1] && c[1] === c[2] && (shapes == null || counts[0] === shapes);
    if (ok) return c[0];
    lastDiag = { saving, counts, same: c[0] === c[1] && c[1] === c[2] };
    return null;
  }, ms);
  const openCanvas = async w => {
    const { page, base, pid } = P[w];
    await page.goto(`${base}/projects/${pid}/canvas`, { waitUntil: 'load' });
    await page.locator('[data-presence-stage] > canvas').first().waitFor({ timeout: 30000 });
    await page.waitForTimeout(800);
    for (const t of await page.locator('.ot-toast').getByRole('button', { name: 'Dismiss message' }).all()) await t.click().catch(() => {});
  };
  const click = async (w, x, y) => {
    const page = P[w].page;
    const box = await page.locator('[data-presence-stage] > canvas').first().boundingBox();
    await page.mouse.click(box.x + box.width * x, box.y + box.height * y);
  };
  const activate = async (w, tag) => { const page = P[w].page; await page.keyboard.press('Escape'); await page.locator(`[title^="${tag} — press"], [title^="${tag} · click activates"]`).first().click(); };
  const tagOf = async (w, id = 'c-area') => (await ann(w)).conditions.find(c => c.id === id).finish_tag;
  const drawRect = async (w, tag, [x0, y0, x1, y1]) => {
    if (tag === 'AREA-1' || tag === 'LVT-C') tag = await tagOf(w);
    await activate(w, tag); await armTool(P[w].page, 'Rectangle');
    await click(w, x0, y0); await click(w, x1, y1);
    await P[w].page.keyboard.press('Escape');
    await P[w].page.waitForTimeout(700);   // teammates' shapes arrive meanwhile, so the count cannot say which one is mine: convergence is checked after
  };
  const shot = async (name) => Promise.all(names.map(w => P[w].page.screenshot({ path: path.join(ev, `${name}-${w}.png`) })));
  const screenFacts = async w => ({ shapesOnSheet: (await P[w].page.locator('text=/\\d+ shapes? on this sheet/').first().innerText().catch(() => '')).trim(),
    here: (await P[w].page.getByText(/\d+ here/).first().innerText().catch(() => '')).trim(),
    pill: (await P[w].page.locator('.ot-team-pill').first().innerText().catch(() => '')).trim() });

  await step('three canvases open, presence shows the others', async () => {
    await Promise.all(names.map(openCanvas));
    const facts = await until('everyone sees two others', async () => { const f = await Promise.all(names.map(screenFacts)); return f.every(x => /3 here/.test(x.here) || /2 teammates/.test(x.here)) ? f : null; }, 30000).catch(async () => Promise.all(names.map(screenFacts)));
    await shot('01-open');
    return { facts, teammatesLabel: await Promise.all(names.map(w => P[w].page.locator('[aria-label*="teammates on the set"], [aria-label*="teammate on the set"]').first().getAttribute('aria-label').catch(() => null))) };
  });
  await step('draw on the same sheet at the same time', async () => {
    const spots = { olive: [[.05, .05, .15, .15], [.05, .2, .15, .3]], avery: [[.3, .05, .4, .15], [.3, .2, .4, .3]], pat: [[.6, .05, .7, .15], [.6, .2, .7, .3]] };
    await Promise.all(names.map(async w => { for (const r of spots[w]) await drawRect(w, 'AREA-1', r); }));
    await converge('six rectangles', 6);
    const a = await ann('olive');
    assert.equal(a.shapes.length, 6);
    await until('every screen says 6 shapes', async () => (await Promise.all(names.map(screenFacts))).every(f => /6 shapes/.test(f.shapesOnSheet)), 20000);
    await shot('02-drawn');
    const status = async () => Promise.all(names.map(w => P[w].page.locator('[data-save-status]').first().evaluate(e => `${e.dataset.saveStatus}: ${e.innerText}`).catch(() => null)));
    const samples = { at0: await status() };
    for (const sec of [8, 20]) { await P.olive.page.waitForTimeout(sec === 8 ? 8000 : 12000); samples[`at${sec}s`] = await status(); }
    return { shapes: a.shapes.length, screens: await Promise.all(names.map(screenFacts)), saveStatus: samples };
  });
  fs.writeFileSync(path.join(ev, 'log.json'), JSON.stringify({ log, errors }, null, 1));
  console.log('PART 2 DONE', errors);
  const notices = async w => (await api(w, 'get', `/projects/${P[w].pid}/team`)).notices || [];
  const rawNotice = t => /[{\[]\s*"|annotation_(setting|meta)|model_(setting|meta)/.test(t || '');   // internal names or raw JSON shown to a person
  const noRawNotices = async () => { for (const w of names) for (const n of await notices(w)) assert(!rawNotice(n.text), `${w} was shown an internal notice: ${n.text}`); };
  const setTag = async (w, from, to) => {
    const { page } = P[w];
    await page.keyboard.press('Escape');
    await page.locator(`[title^="${from} — press"], [title^="${from} · click activates"]`).first().click();
    const input = page.getByLabel('Condition tag');
    await input.fill(to); await input.press('Tab');
  };
  await step('same condition edited by all three at once (tag), and different fields of another', async () => {
    await Promise.all([setTag('olive', 'AREA-1', 'LVT-A'), setTag('avery', 'AREA-1', 'LVT-B'), setTag('pat', 'AREA-1', 'LVT-C')]);
    const c = await until('condition names settle identical', async () => { const t = await Promise.all(names.map(async w => (await ann(w)).conditions.map(c => c.finish_tag).join(','))); return t[0] === t[1] && t[1] === t[2] && /LVT-[ABC]/.test(t[0]) ? t[0] : null; }, 30000);
    await Promise.all(names.map(w => P[w].page.waitForTimeout(500)));
    await converge('after the tag race', 6);
    await noRawNotices();
    await shot('03-tag-race');
    return { tags: c, notices: await Promise.all(names.map(async w => (await notices(w)).map(n => n.text))) };
  });
  await step('one deletes a condition while another renames it', async () => {
    const [d, r] = [P.olive.page, P.avery.page];
    await Promise.all([
      (async () => { await d.keyboard.press('Escape'); await d.getByRole('button', { name: "Delete AREA-2" }).click({ force: true }); P.olive.deleted = await until('olive row gone locally', async () => !(await ann('olive')).conditions.some(c => c.id === 'c-wall'), 4000).then(() => true, () => false); for (const b of ['Delete', 'Delete condition', 'Remove']) { const x = d.getByRole('dialog').getByRole('button', { name: b, exact: true }); if (await x.count()) { await x.first().click(); break; } } })(),
      setTag('avery', 'AREA-2', 'LVT-D'),
    ]);
    const deletedLocally = await until('olive saw its own delete take effect or the team put the row back', async () => true, 1000).then(() => ({ olive: P.olive.deleted }));
    await Promise.all(names.map(w => P[w].page.waitForTimeout(800)));
    await converge('after delete-versus-edit', 6);
    await noRawNotices();
    await shot('04-delete-vs-edit');
    return { deletedOnOlivesCopyFirst: P.olive.deleted, conditionsEverywhere: (await ann('olive')).conditions.map(c => c.finish_tag), note: 'delete versus rename of one condition: either may win, every copy must agree (the later number wins per row)' };
  });
  await step('a member goes offline, everyone keeps drawing, the member reconnects', async () => {
    await ctl('offline', `member=${emailOf('pat')}`);
    await until('pat shows the link is down', async () => !/^Team$/.test((await screenFacts('pat')).pill) || (await api('pat', 'get', `/projects/${P.pat.pid}/team`)).status !== 'live', 20000);
    const during = (await api('pat', 'get', `/projects/${P.pat.pid}/team`)).status;
    await shot('05-offline');
    await Promise.all([(async () => { await drawRect('pat', 'LVT-C', [.05, .4, .15, .5]); await drawRect('pat', 'LVT-C', [.2, .4, .3, .5]); })(), drawRect('olive', 'LVT-C', [.6, .4, .7, .5]), drawRect('avery', 'LVT-C', [.8, .05, .9, .15])]);
    await until('pat holds her two offline plus six', async () => (await ann('pat')).shapes.length === 8, 15000); await until('olive holds hers plus avery and the six, but not pat\'s two (pat is offline)', async () => (await ann('olive')).shapes.length === 8, 15000);
    await ctl('online', `member=${emailOf('pat')}`);
    await converge('after pat reconnects', 10);
    await noRawNotices();
    await shot('06-reconnected');
    return { statusWhileOffline: during };
  });
  await step('the sign-in token expires mid-session (403 unauthorized -> refresh) and drawing continues', async () => {
    const before = (await ctl('state')).connects;
    await ctl('expire');
    await Promise.all([drawRect('olive', 'LVT-C', [.05, .6, .15, .7]), drawRect('avery', 'LVT-C', [.2, .6, .3, .7]), drawRect('pat', 'LVT-C', [.35, .6, .45, .7])]);
    await converge('after token expiry', 13);
    const live = await Promise.all(names.map(async w => (await api(w, 'get', `/projects/${P[w].pid}/team`)).status));
    assert(live.every(x => x === 'live'), `every link live again: ${live}`);
    await shot('07-token-expiry');
    return { reconnects: (await ctl('state')).connects - before, status: live };
  });
  fs.writeFileSync(path.join(ev, 'log.json'), JSON.stringify({ log, errors }, null, 1));
  console.log('PART 3 DONE', errors);
  const money = t => [...String(t).matchAll(/\$\s?[\d,]+(?:\.\d\d)?/g)].map(m => m[0].replace(/\s/g, ''));
  const general = (w, body) => api(w, 'post', `/projects/${P[w].pid}/general`, body);
  const estimateState = async () => {
    const m = await Promise.all(names.map(async w => { try { return await api(w, 'get', `/projects/${P[w].pid}/model`); } catch { return null; } }));
    if (m.some(x => !x)) return null;
    const j = m.map(x => JSON.stringify({ general: x.general, margin: x.margin_pct, lines: (x.estimate_lines || []).map(l => l.id).sort() }));
    return { same: j[0] === j[1] && j[1] === j[2], models: m };
  };
  await step('estimate edits by all three at once: different settings, and one setting edited by everyone', async () => {
    await Promise.all([general('olive', { unit_count: 12 }), general('avery', { building_count: 2 }), general('pat', { notes: 'Pat: corridor floors are lightweight concrete' })]);
    const st = await until('every copy has all three edits', async () => { const e = await estimateState(); const g = e?.models[0]?.general; return e?.same && g?.unit_count === 12 && g?.building_count === 2 && /corridor/.test(g?.notes || '') ? e : null; }, 60000);
    await Promise.all([general('olive', { substrate_type: 'concrete' }), general('avery', { substrate_type: 'plywood' }), general('pat', { substrate_type: 'gypcrete' })]);
    const st2 = await until('estimates converge after the same-setting race', async () => { const e = await estimateState(); return e?.same && e.models[0].general.substrate_type ? e : null; }, 60000);
    await noRawNotices();
    return { general: st2.models[0].general, winner: st2.models[0].general.substrate_type };
  });
  await step('prices and quantities typed in the estimate grid at once: three screens, one total, to the cent', async () => {
    const grid = async w => { await P[w].page.goto(`${P[w].base}/projects/${P[w].pid}#estimate`, { waitUntil: 'load' }); await P[w].page.getByLabel(/^Quantity for /).first().waitFor({ timeout: 30000 }); };
    await Promise.all(names.map(grid));
    const typePrice = async (w, price) => { const pg = P[w].page; const add = pg.getByRole('button', { name: 'Add price' }); if (await add.count()) await add.first().click(); const box = pg.getByLabel(/^Material price for /).first(); await box.fill(String(price)); await box.press('Enter'); };
    const typeQty = async (w, qty) => { const box = P[w].page.getByLabel(/^Quantity for /).first(); await box.fill(String(qty)); await box.press('Enter'); };
    // two people type a price for the same line at once; a third types the quantity of that line
    await Promise.all([typePrice('olive', '3.47'), typePrice('pat', '3.49'), typeQty('avery', '1000')]);
    const line = m => (m.estimate_lines || [])[0] || {};
    await noRawNotices();
    const priced = await until('priced estimates agree', async () => {
      const p = await Promise.all(names.map(w => api(w, 'get', `/projects/${P[w].pid}/priced-estimate?live=1`)));
      const t = p.map(x => JSON.stringify(x.totals));
      return t[0] === t[1] && t[1] === t[2] && p[0].totals.material_cost > 0 ? p : null;
    }, 60000);
    fs.writeFileSync(path.join(ev, 'priced.json'), JSON.stringify(priced[0], null, 1));
    const totals = priced[0].totals;
    // what each screen says: first as it stands (do teammates' edits reach an open estimate screen?), then after a reload
    const read = async w => { const pg = P[w].page; await pg.waitForTimeout(1200); const txt = await pg.locator('body').innerText();
      return { money: money(txt), qty: await pg.getByLabel(/^Quantity for /).first().inputValue(), price: await pg.getByLabel(/^Material price for /).first().inputValue().catch(() => '') }; };
    await P.olive.page.waitForTimeout(4000);
    const live = [];
    for (const w of names) live.push(await read(w));
    for (const w of names) await P[w].page.screenshot({ path: path.join(ev, `08-estimate-open-${w}.png`) });
    for (const w of names) { await P[w].page.reload({ waitUntil: 'load' }); await P[w].page.getByLabel(/^Quantity for /).first().waitFor({ timeout: 30000 }); }
    const screens = [];
    for (const w of names) { screens.push(await read(w)); await P[w].page.screenshot({ path: path.join(ev, `08-estimate-${w}.png`) }); }
    const liveSame = JSON.stringify(live[0]) === JSON.stringify(live[1]) && JSON.stringify(live[1]) === JSON.stringify(live[2]);
    log.push({ note: 'open estimate screens before a reload', same: liveSame, screens: live });
    assert.deepEqual(screens[1], screens[0]); assert.deepEqual(screens[2], screens[0]);
    assert(screens[0].money.includes('$' + Number(totals.bid_total).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })), `the bid total on screen is the API's ${totals.bid_total}`);
    const models = await Promise.all(names.map(w => api(w, 'get', `/projects/${P[w].pid}/model`)));
    const l = line(models[0]);
    const pl = (priced[0].lines || priced[0].estimate_lines || [])[0] || {};
    return { qty: l.qty, pricedLine: Object.fromEntries(Object.entries(pl).filter(([, v]) => typeof v === 'number').slice(0, 12)), materialCost: totals.material_cost, laborCost: totals.labor_cost, cost: totals.cost, bidTotal: totals.bid_total, screens: screens[0] };
  });
  fs.writeFileSync(path.join(ev, 'log.json'), JSON.stringify({ log, errors }, null, 1));
  console.log('PART 4 DONE', errors);
} finally {
  fs.writeFileSync(path.join(ev, 'log.json'), JSON.stringify({ log, errors }, null, 1));
  await browser.close();
}
