// Helpers for a PR evidence capture script: open the app started by start_app.sh, take screenshots in light and dark,
// record a flow, and keep a log of what was done for the "How this evidence was gathered" note.
//
//   import { openApp, newProject, skipFirstRun, shot, fact, finish } from "./.claude/skills/pr-evidence/scripts/capture_lib.mjs";
//   const app = await openApp({ env: "/path/app-8766.env", out: "/path/pr-736/after", scheme: "dark", record: true });
//   await app.page.goto(app.url + "/");
//   await shot(app, "01-documents-tab", "Documents tab after the rename");
//   fact(app, "groupsAfterReload", await app.page.locator("section.ds-group").allInnerTexts());
//   await finish(app);   // closes the browser, saves the video, writes capture.json
//
// Run the same script once per side (base, branch) and per color scheme, changing only `env`, `out` and `scheme`, plus
// one recording run per side (record: true).
import { readFileSync, mkdirSync, writeFileSync, renameSync, existsSync } from "node:fs";
import { join, dirname, basename } from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath, pathToFileURL } from "node:url";

// Playwright comes from frontend/node_modules (a devDependency there), so this file needs no install of its own.
// OTP_PLAYWRIGHT_MODULE overrides it, as it does for the e2e scripts.
const repo = join(dirname(fileURLToPath(import.meta.url)), "../../../..");
const playwrightPath = process.env.OTP_PLAYWRIGHT_MODULE
  || pathToFileURL(createRequire(join(repo, "frontend/package.json")).resolve("playwright")).href;
const playwright = await import(playwrightPath);
const chromium = playwright.chromium || playwright.default.chromium;

function readEnv(file) {
  const env = {};
  for (const line of readFileSync(file, "utf8").split("\n")) {
    const at = line.indexOf("=");
    if (at > 0) env[line.slice(0, at)] = line.slice(at + 1);
  }
  return env;
}

// Stills look best at device scale 2. A recording is made at the viewport's CSS size, and Playwright can draw frames
// small in a corner of a grey canvas when the scale is 2 or the viewport is tall, so a recording run defaults to scale
// 1 at 1440x900: record the flow in its own run rather than in the run that takes the stills.
export async function openApp({ env, out, scheme = "light", record = false, firstRun = false, width = 1440, height = 900,
                                scale = record ? 1 : 2 }) {
  const app = readEnv(env);
  mkdirSync(out, { recursive: true });
  // OTP_CHROMIUM: a Chrome or Chromium binary, for when the Playwright in frontend/ has no browser of its own downloaded
  const browser = await chromium.launch(process.env.OTP_CHROMIUM ? { executablePath: process.env.OTP_CHROMIUM } : {});
  const context = await browser.newContext({
    viewport: { width, height },
    deviceScaleFactor: scale,
    colorScheme: scheme,
    // the local server wants its token on every request; the header is enough, no sign-in cookie needed
    extraHTTPHeaders: { "X-OTP-Local-Token": app.OTP_LOCAL_TOKEN },
    ...(record ? { recordVideo: { dir: join(out, ".video"), size: { width, height } } } : {}),
  });
  // Skip the product tour and the first-run account dialog unless the PR is about them (firstRun: true keeps them).
  if (!firstRun) {
    await context.addInitScript(() => { try { localStorage.setItem("spline_tour_seen", "1"); } catch { /* none */ } });
  }
  const page = await context.newPage();
  const requests = [];
  page.on("request", (r) => { if (r.url().includes("/api/")) requests.push(`${r.method()} ${new URL(r.url()).pathname}`); });
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  return {
    browser, context, page, out, scheme, url: app.OTP_E2E_URL, requests, errors,
    log: {
      ref: app.APP_REF, commit: app.APP_COMMIT, url: app.OTP_E2E_URL, scheme,
      viewport: `${width}x${height}@${scale}x`, browser: `Chromium ${browser.version()} (Playwright, headless)`,
      started: new Date().toISOString(), shots: [], video: null,
    },
  };
}

// Click "Continue without an account" when the first-run dialog shows. Call after the first page.goto. The dialog opens
// a moment after the page loads, so wait for it briefly before deciding it isn't coming. In a recording, start the
// flow after this call and trim the wait out (video.sh <in> <out> <start>).
export async function skipFirstRun(app, waitMs = 3000) {
  const dialog = app.page.getByTestId("first-run");
  const shown = await dialog.waitFor({ state: "visible", timeout: waitMs }).then(() => true, () => false);
  if (shown) {
    await app.page.getByRole("button", { name: "Continue without an account" }).click();
    await dialog.waitFor({ state: "detached" });
  }
}

// Create a project and upload a PDF through the API, as the e2e scripts do. Returns the project id.
export async function newProject(app, name, pdfPath) {
  const api = app.context.request;
  const made = await api.post(`${app.url}/api/projects`, { data: { name } });
  if (!made.ok()) throw new Error(`create project: ${made.status()} ${await made.text()}`);
  const { id } = await made.json();
  if (pdfPath) {
    const up = await api.post(`${app.url}/api/projects/${id}/upload`, {
      multipart: { files: { name: basename(pdfPath), mimeType: "application/pdf", buffer: readFileSync(pdfPath) } },
    });
    if (!up.ok()) throw new Error(`upload: ${up.status()} ${await up.text()}`);
  }
  app.log.project = { id, name, pdf: pdfPath ? basename(pdfPath) : null };
  return id;
}

// A screenshot named <name>-<scheme>.png. `what` is the caption: say what a reviewer should see in it.
// options: anything page.screenshot takes (clip, fullPage), or { locator } to capture one element, e.g.
//   shot(app, "02-groups", "Mechanical 3 sheets", { locator: page.locator("section.ds-group").first() })
export async function shot(app, name, what, { locator, ...options } = {}) {
  const file = join(app.out, `${name}-${app.scheme}.png`);
  await (locator ? locator.screenshot({ path: file, ...options }) : app.page.screenshot({ path: file, ...options }));
  app.log.shots.push({ file, what, at: new Date().toISOString() });
  return file;
}

// Record a fact the PR body will quote (a count, a group list, a field read from the page or the API), so the number in
// the body comes from the run and not from someone reading a screenshot.
export function fact(app, name, value) {
  (app.log.facts ||= {})[name] = value;
  return value;
}

export async function finish(app) {
  const video = app.page.video();
  await app.context.close();   // the video is only complete once the context closes
  if (video) {
    const raw = await video.path();
    const dest = join(app.out, `flow-${app.scheme}.webm`);
    if (existsSync(raw)) { renameSync(raw, dest); app.log.video = dest; }
  }
  await app.browser.close();
  app.log.finished = new Date().toISOString();
  app.log.apiRequests = app.requests;
  app.log.pageErrors = app.errors;
  writeFileSync(join(app.out, `capture-${app.scheme}.json`), JSON.stringify(app.log, null, 2));
  return app.log;
}
