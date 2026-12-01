import assert from "node:assert/strict";
import fs from "node:fs";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
const { chromium } = await import(


  process.env.OTP_PLAYWRIGHT_MODULE || "playwright"
);
const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8003";
if (!["127.0.0.1", "localhost"].includes(new URL(base).hostname))
  throw new Error("Use a disposable local test tenant.");
const seats = JSON.parse(
    fs.readFileSync(process.env.OTP_E2E_SEATS_FILE, "utf8"),
  ),
  pdf = fs.readFileSync(process.env.OTP_E2E_PDF);
const browser = await chromium.launch({
  headless: true,
  ...(process.env.OTP_CHROMIUM_PATH
    ? { executablePath: process.env.OTP_CHROMIUM_PATH }
    : {}),
});
const contexts = await Promise.all([
  browser.newContext({ viewport: { width: 1440, height: 1100 } }),
  browser.newContext({ viewport: { width: 1280, height: 1000 } }),
]);
let pid;
const errors = [];
const json = async (context, method, path, data) => {
  const response = await context.request[method](
    base + path,
    data ? { data } : {},
  );
  assert.equal(
    response.status(),
    200,
    `${method} ${path}: ${await response.text()}`,
  );
  return response.json();
};
try {
  for (let index = 0; index < 2; index++)
    await json(contexts[index], "post", "/api/login", {
      name: seats[index].email,
      password: seats[index].password,
      accept_terms: true,
    });
  if (process.env.OTP_E2E_FORCE_SSE === "1")
    await contexts[1].addInitScript(() => {
      window.WebSocket = class {
        constructor() {
          throw new Error("Synthetic WS failure");
        }
      };
    });
  pid = (
    await json(contexts[0], "post", "/api/projects", { name: "Maple Clinic" })
  ).id;
  const root = `/api/projects/${pid}`,
    person = await json(contexts[1], "get", "/api/me");
  await json(contexts[0], "post", root + "/members", {
    user_id: person.user_id,
    role: "estimator",
  });
  for (const name of ["A101.pdf", "A102.pdf"]) {
    const upload = await contexts[0].request.post(base + root + "/upload", {
      multipart: {
        files: {
          name,
          mimeType: "application/pdf",
          buffer:
            name === "A101.pdf"
              ? pdf
              : Buffer.concat([
                  pdf,
                  Buffer.from("\n% Synthetic second sheet\n"),
                ]),
        },
      },
    });
    assert.equal(upload.status(), 200);
  }
  const condition = {
    id: "c1",
    finish_tag: "LVT-1",
    flooring_type: "lvt",
    surface: "floor",
    color: "#55aa88",
    buildup: [
      {
        key: "b1",
        role: "finish",
        item: "Synthetic finish",
        unit: "sf",
        waste_pct: 0.1,
      },
    ],
  };
  await json(contexts[0], "put", root + "/canvas/annotations", {
    conditions: [condition],
    shapes: [],
    sheets: [
      { sheet_id: "A101.pdf", units_per_px: 1 },
      { sheet_id: "A102.pdf", units_per_px: 1 },
    ],
    sheet_tabs: ["A101.pdf", "A102.pdf"],
    units: "imperial",
  });
  const seeded = spawnSync(
    process.env.OTP_E2E_PYTHON ||
      fileURLToPath(new URL("../backend/.venv/bin/python", import.meta.url)),
    [fileURLToPath(new URL("seed-estimate.py", import.meta.url)), pid],
    { encoding: "utf8", env: process.env },
  );
  assert.equal(seeded.status, 0, seeded.stderr);
  const pages = await Promise.all(contexts.map((context) => context.newPage()));
  // OTP_E2E_CPU_THROTTLE=6 slows every page 6x (CDP): the stress setting that reproduces slow-runner races locally.
  const throttle = Number(process.env.OTP_E2E_CPU_THROTTLE || 1);
  if (throttle > 1)
    for (const page of pages)
      await (await page.context().newCDPSession(page)).send("Emulation.setCPUThrottlingRate", { rate: throttle });
  for (const page of pages)
    page.on("pageerror", (error) => errors.push(error.message));
  await Promise.all(
    pages.map((page) => page.goto(`${base}/projects/${pid}#estimate`)),
  );
  for (const page of pages) await openTypedQuantities(page);
  await Promise.all(
    pages.map((page) =>
      page.getByLabel("Area for LVT-1", { exact: true }).waitFor(),
    ),
  );
  const before = (await json(contexts[0], "get", root + "/state")).seq;
  await pages[0].getByLabel("Area for LVT-1", { exact: true }).focus();
  await pages[1].getByText("Dana editing", { exact: true }).waitFor();
  // The project header's People roster (one avatar stack, then "who is where") names Dana and the Estimate page.
  await pages[1].getByRole("img", { name: "Dana here now", exact: true }).waitFor();
  // (the open Bid settings drawer sits over the header, so open the roster from the keyboard)
  await pages[1].locator("summary[data-project-people]").press("Enter");
  await pages[1]
    .locator("[data-project-people-pop] .pr-row")
    .filter({ hasText: "Dana" })
    .filter({ hasText: "Estimate" })
    .waitFor();
  await pages[1].locator("summary[data-project-people]").press("Enter");
  await pages[0]
    .getByLabel("Area for LVT-1", { exact: true })
    .evaluate((element) => element.blur());
  await pages[1]
    .getByText("Dana editing", { exact: true })
    .waitFor({ state: "hidden" });
  assert.equal(
    (await json(contexts[0], "get", root + "/state")).seq,
    before,
    "focus/presence must not append operations",
  );
  await Promise.all(
    pages.map((page) => page.goto(`${base}/projects/${pid}/canvas`)),
  );
  // Each canvas's "N here" roster lists the teammate on their sheet with a Follow button.
  for (const page of pages) {
    await followButton(page, page === pages[0] ? "Robin" : "Dana").waitFor();
    await closeRoster(page);
  }
  // The canvas publishes a cursor only from a pointer move over a loaded sheet panel (and never replays it
  // when the sheet finishes loading), so move only once both canvases have rendered: a condition, not a sleep.
  const sheetsRendered = () =>
    Promise.all(
      pages.map((page) =>
        page.waitForFunction(
          () =>
            document.querySelector("[data-presence-stage]") &&
            !/Loading sheets…|Rendering sheet…/.test(document.body.innerText),
        ),
      ),
    );
  await sheetsRendered();
  const canvas = pages[1].locator("[data-presence-canvas]");
  const box = await canvas.boundingBox();
  // One move is enough: the server publishes every update (a too-early one is held and sent, not dropped).
  await pages[1].mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await pages[0].getByLabel("Robin's cursor", { exact: true }).waitFor();
  await pages[0]
    .locator(".cv-sheet-tab")
    .getByRole("img", { name: "Robin on this sheet", exact: true })
    .waitFor();
  await followButton(pages[0], "Robin").click();
  await followChip(pages[0], "Robin").waitFor();
  await pages[1].mouse.wheel(0, -200);
  await pages[1].waitForTimeout(400);
  const remote = await pages[1]
    .locator("[data-presence-stage]")
    .evaluate((element) => {
      const matrix = new DOMMatrix(getComputedStyle(element).transform);
      return {
        x: matrix.e,
        y: matrix.f,
        scale: matrix.a,
        width: element.parentElement.clientWidth,
        height: element.parentElement.clientHeight,
      };
    });
  // Follow fits the leader's visible drawing rectangle into the follower's screen, centred (the screens differ in
  // size, so the zoom is the fit, not the leader's raw scale): the follower's view centre is the leader's view centre
  // in drawing coordinates, and the leader's whole visible rectangle fits.
  await pages[0].waitForFunction((remote) => {
    const element = document.querySelector("[data-presence-stage]");
    if (!element) return false;
    const matrix = new DOMMatrix(getComputedStyle(element).transform);
    const width = element.parentElement.clientWidth, height = element.parentElement.clientHeight;
    const left = -remote.x / remote.scale, top = -remote.y / remote.scale;
    const w = remote.width / remote.scale, h = remote.height / remote.scale;
    const scale = Math.min(width / w, height / h);
    return (
      Math.abs(matrix.e - (width / 2 - (left + w / 2) * scale)) < 0.1 &&
      Math.abs(matrix.f - (height / 2 - (top + h / 2) * scale)) < 0.1 &&
      Math.abs(matrix.a - scale) < 0.0001
    );
  }, remote);
  await pages[1].locator('.cv-sheet-tab button.cv-tab-name[title="A102"]').click();
  await pages[0]
    .locator('.cv-sheet-tab[data-sheet-tab="active"] button.cv-tab-name[title="A102"]')
    .waitFor();
  await sheetsRendered();
  const currentBox=await canvas.boundingBox();
  await pages[1].mouse.move(currentBox.x + currentBox.width / 2, currentBox.y + currentBox.height / 2);
  await pages[0].getByLabel("Robin's cursor", { exact: true }).waitFor();
  if (process.env.OTP_E2E_SCREENSHOTS)
    await pages[0].screenshot({
      path: process.env.OTP_E2E_SCREENSHOTS + "/presence-follow.png",
    });
  await pages[1].close();
  // Robin left: the follow chip goes, and the roster no longer lists Robin to follow.
  await followChip(pages[0], "Robin").waitFor({ state: "hidden" });
  await pages[0].locator("[data-presence-roster]").click();
  await pages[0].locator("[data-presence-roster-pop]").waitFor();
  await rosterRow(pages[0], "Robin").waitFor({ state: "hidden" });
  await closeRoster(pages[0]);
  assert.deepEqual(errors, []);
  console.log(
    "Two browsers: attributed avatars, estimate editing badge, no durable focus write, sheet avatars, normalized named cursor, Follow zoom/sheet and disconnect cleanup passed" +
      (process.env.OTP_E2E_FORCE_SSE === "1" ? " with SSE fallback" : ""),
  );
} finally {
  if (pid) await contexts[0].request.delete(base + `/api/projects/${pid}`);
  await browser.close();
}

// Hand-typed scope quantities sit in the Estimate tab's Bid settings drawer (the toolbar's "More project actions" →
// Bid settings), in its collapsed "Typed quantities" section (the canvas measures them; typing is for jobs without a
// drawing): open both before using the Area / Perimeter fields.
async function openTypedQuantities(page) {
  const stage = page.locator('[data-tour="estimate-price"]');
  await stage.getByRole("button", { name: "More project actions", exact: true }).click();
  await page.getByRole("menuitem", { name: /^Bid settings/ }).click();
  const summary = page.locator("summary").filter({ hasText: /^Typed quantities/ }).first();
  await summary.waitFor();
  if (!(await summary.evaluate((el) => el.parentElement.open))) await summary.click();
}

// The canvas roster: the "N here" button opens "People on this set", one row per teammate with Follow / Stop.
function rosterRow(page, name) {
  return page.locator("[data-presence-roster-pop] .pr-row").filter({ has: page.locator(".pr-row-name", { hasText: name }) });
}
function followButton(page, name) {
  return {
    async waitFor() {
      await page.locator("[data-presence-roster]").filter({ hasText: /\d+ here/ }).waitFor();
      if (!(await page.locator("[data-presence-roster-pop]").count())) await page.locator("[data-presence-roster]").click();
      await rosterRow(page, name).getByRole("button", { name: "Follow", exact: true }).waitFor();
    },
    async click() {
      await this.waitFor();
      await rosterRow(page, name).getByRole("button", { name: "Follow", exact: true }).click();
    },
  };
}
async function closeRoster(page) {
  if (await page.locator("[data-presence-roster-pop]").count()) await page.locator("[data-presence-roster]").click();
  await page.locator("[data-presence-roster-pop]").waitFor({ state: "hidden" });
}
// While following: the "Following Robin · Esc to stop" chip with its Stop button.
function followChip(page, name) {
  return page.locator("[data-follow-chip]").filter({ hasText: `Following ${name}` }).getByRole("button", { name: "Stop", exact: true });
}
