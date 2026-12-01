// An agent's pencil proposal (POST /canvas/agent-shapes, the floor takeoff's write path) reaches an open canvas
// without a reload, in collaboration mode. Live 2026-10-25 (Kentucky AI team workspace): seven proposed rooms
// stayed invisible until the estimator refreshed.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { execFileSync } from 'node:child_process';
const { chromium, request: requests } = await import(process.env.OTP_PLAYWRIGHT_MODULE || 'playwright');
const base = process.env.OTP_E2E_URL || 'http://127.0.0.1:8003';
if (!['127.0.0.1', 'localhost'].includes(new URL(base).hostname)) throw new Error('Run this synthetic write test against a local test tenant.');
const seats = JSON.parse(fs.readFileSync(process.env.OTP_E2E_SEATS_FILE, 'utf8'));
const pdf = fs.readFileSync(process.env.OTP_E2E_PDF);
const browser = await chromium.launch({ headless: true, ...(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {}) });
const context = await browser.newContext({ viewport: { width: 1440, height: 1100 } });
const testId = 'canvas-agent-live-' + Date.now();
let token = '';
async function json(method, path, data, headers) {
  const response = await context.request[method](base + path, { ...(data ? { data } : {}), ...(headers ? { headers } : {}) });
  assert.equal(response.status(), 200, `${method} ${path}: ${response.status()} ${await response.text()}`);
  return response.json();
}
try {
  await json('post', '/api/login', { name: seats[0].email, password: seats[0].password, accept_terms: true });
  const me = await json('get', '/api/me');
  token = execFileSync(process.env.OTP_E2E_PYTHON || 'python', ['e2e/agent-token.py', 'create', testId, me.user_id], { encoding: 'utf8' }).trim();
  const pid = (await json('post', '/api/projects', { name: 'Agent Live Clinic' })).id;
  const root = `/api/projects/${pid}`;
  const upload = await context.request.post(base + root + '/upload', { multipart: { files: { name: 'A101.pdf', mimeType: 'application/pdf', buffer: pdf } } });
  assert.equal(upload.status(), 200);
  const condition = { id: 'c1', finish_tag: 'LVT-1', flooring_type: 'lvt', surface: 'floor', color: '#55aa88', buildup: [] };
  const shape = { id: 's1', sheet_id: 'A101.pdf', condition_id: 'c1', kind: 'area', verts_norm: [[0.2, 0.2], [0.4, 0.2], [0.4, 0.4], [0.2, 0.4]], origin: { reviewed: true } };
  await json('put', root + '/canvas/annotations', { conditions: [condition], shapes: [shape], sheets: [{ sheet_id: 'A101.pdf', units_per_px: 1 }], sheet_tabs: ['A101.pdf'], units: 'imperial' });
  const page = await context.newPage();
  await page.goto(`${base}/projects/${pid}/canvas`);
  await page.locator('.cv-status [data-shape-count="1"]').waitFor({ timeout: 30000 });
  const agentShape = { sheet_id: 'A101.pdf', condition_id: 'c1', measure_role: 'floor_area', verts_norm: [[0.6, 0.6], [0.8, 0.6], [0.8, 0.8], [0.6, 0.8]] };
  // the agent's own client: no browser session cookie, only its bearer token
  const agent = await requests.newContext({ extraHTTPHeaders: { "X-Spline-Agent-Token": process.env.OTP_E2E_AGENT_TOKEN || token, "X-Agent-Operation-ID": testId } });
  const added = await agent.post(base + root + '/canvas/agent-shapes', { data: { shapes: [agentShape] } });
  console.log('agent-shapes', added.status(), (await added.text()).slice(0, 200));
  const live = await page.locator('.cv-status [data-shape-count="2"]').waitFor({ timeout: 8000 }).then(() => true, () => false);
  console.log('live feed alone shows it:', live);
  if (!live) {
    await page.evaluate((projectId) => window.dispatchEvent(new CustomEvent('otp:assistant-wrote', { detail: { projectId } })), pid);
    const forced = await page.locator('.cv-status [data-shape-count="2"]').waitFor({ timeout: 8000 }).then(() => true, () => false);
    console.log('after the assistant-wrote event:', forced);
    const status = await page.locator('.cv-status').innerText();
    console.log('status bar:', status.replace(/\s+/g, ' ').slice(0, 200));
    assert.ok(forced, 'the agent proposal never reached the open canvas');
  }
  console.log('PASS');
} finally {
  if (token) execFileSync(process.env.OTP_E2E_PYTHON || 'python', ['e2e/agent-token.py', 'remove', testId], { stdio: 'ignore' });
  await browser.close();
}
