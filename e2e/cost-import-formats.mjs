// The Library import wizard with the files contractors really send, through the real UI (Chromium), against a
// disposable local-mode server (OTP_LOCAL=1). Every case was a silent failure or a wrong row once: a Windows-1252 CSV,
//   (the server now needs a token on every call: see e2e/README.md "The local token" for the start command and the NODE_OPTIONS preload)
// a quote photo taken upside down / turned, an .ods and .xls with a merged title band, a pasted email quote, a labor
// sheet whose wage column is "Journeyman Rate". For each, the columns the wizard matched, the questions it asks and the
// dry-run rows are read from the screen and compared with what the file says. Files come from OTP_E2E_FILES (a folder).
//
//   OTP_E2E_URL=http://127.0.0.1:8765 OTP_E2E_FILES=/tmp/ui-files OTP_E2E_EVIDENCE=/tmp/shots node e2e/cost-import-formats.mjs
import fs from "node:fs";
import path from "node:path";
import assert from "node:assert/strict";

const { chromium } = await import(process.env.OTP_PLAYWRIGHT_MODULE || "playwright");
const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8765";
assert(["localhost", "127.0.0.1"].includes(new URL(base).hostname), "Disposable local server only");
const files = process.env.OTP_E2E_FILES;
assert(files, "OTP_E2E_FILES: the folder of files to import");
const evidence = process.env.OTP_E2E_EVIDENCE || "/tmp/cost-import-formats";
fs.mkdirSync(evidence, { recursive: true });
const browser = await chromium.launch(process.env.OTP_CHROMIUM_PATH ? { executablePath: process.env.OTP_CHROMIUM_PATH } : {});
const page = await (await browser.newContext({ viewport: { width: 1440, height: 1000 } })).newPage();
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const idle = async () => {
  await page.waitForTimeout(400);
  await page.waitForFunction(() => !document.querySelector('.ciw-body[aria-busy="true"]'), null, { timeout: 180000 });
};
const visit = async () => {
  await page.goto(base + "/library", { waitUntil: "networkidle" });
  const skip = page.getByRole("button", { name: "Continue without an account" });
  if (await skip.isVisible({ timeout: 1500 }).catch(() => false)) await skip.click();
};
let shot = 0;
const snap = (name) => page.screenshot({ path: path.join(evidence, `${String(++shot).padStart(2, "0")}-${name}.png`), animations: "disabled" });

async function run({ file, section = "Items", mapped = {}, dry = [], absent = [], questions = [], choose = [] }) {
  await visit();
  if (section !== "Items") await page.locator("a,button").filter({ hasText: new RegExp(`^\\s*\\d*\\s*${section}\\s*$`) }).first().click();
  const open = section === "Labor" ? page.getByRole("button", { name: "Import", exact: true }).first() : page.getByRole("button", { name: "Import price list" }).first();
  await open.click();
  const dialog = page.getByRole("dialog");
  await dialog.locator('input[aria-label="Price list file"]').setInputFiles(path.join(files, file));
  await idle();
  const tag = path.parse(file).name;
  await dialog.locator('.ciw-step[aria-current="step"]', { hasText: "Columns" }).waitFor({ timeout: 60000 });
  await snap(`${tag}-columns`);
  for (const [field, column] of Object.entries(mapped)) {
    assert.equal(await dialog.getByLabel(`Column for ${field}`, { exact: true }).inputValue(), column, `${file}: ${field} matched`);
  }
  await dialog.getByRole("button", { name: "Check the rows" }).click();
  await idle();
  await snap(`${tag}-check`);
  const text = async () => (await dialog.innerText()).replace(/\s+/g, " ");
  const shown = await text();
  for (const q of questions) assert(shown.includes(q), `${file}: the check step shows "${q}"`);
  for (const name of choose) {   // the person answers each group with its one-click choice
    await dialog.getByRole("button", { name, exact: true }).first().click();
    await idle();
  }
  // with nothing to ask the wizard goes straight from the check to the dry run; with questions it waits for a choice
  const dryButton = dialog.getByRole("button", { name: "See the dry run" });
  if (await dryButton.isVisible({ timeout: 2000 }).catch(() => false) && (await dryButton.isEnabled())) {
    await dryButton.click();
    await idle();
  }
  if (await dialog.locator(".ciw-dry").isVisible({ timeout: 2000 }).catch(() => false)) {
    await snap(`${tag}-dry-run`);
    const rows = await text();
    for (const d of dry) assert(rows.includes(d), `${file}: the dry run shows "${d}"`);
    for (const d of absent) assert(!rows.includes(d), `${file}: the dry run does not show "${d}"`);
  } else {
    assert(dry.length === 0, `${file}: the dry run is waiting on a choice`);
  }
  await page.keyboard.press("Escape");
  console.log("ok", file);
}

try {
  await run({ file: "windows_export.csv", mapped: { "Name / description": "Description", "Unit price (one price)": "Price" },
              dry: ["Café tile 12x12 ½ in", "$1,234.50", 'Señor base 4" ±', "$2.50"] });
  await run({ file: "labor_journeyman.csv", section: "Labor", dry: ["Carpenter", "Laborer", "$50.82", "$34.88"] });
  await run({ file: "nasty_merged.ods", dry: ["ST-248", "DW-58", "$15.75", "$4.50"], absent: ["PT-1", "$4.25"], questions: ["Rows left out"],
              choose: ["Keep the last row only", "Import without coverage"] });
  await run({ file: "nasty_merged.xls", dry: ["ST-248", "DW-58", "$15.75", "$4.50"], absent: ["PT-1", "$4.25"], questions: ["Rows left out"],
              choose: ["Keep the last row only", "Import without coverage"] });
  await run({ file: "email_quote.txt", dry: [], absent: ["Q-1042", "555-0100"], questions: ["Q-1042"] });
  for (const f of ["quote_photo_rot180.png", "quote_photo_rot270.png"]) {
    await run({ file: f, dry: ["Porcelain tile 12x24", "$4.85", "Crack isolation membrane", "$1,460.00"], questions: ["Polymer-modified thinset"],
                choose: ["They are unit prices", "Import without coverage"] });
  }
  assert.deepEqual(errors, [], "no page errors");
  console.log(JSON.stringify({ ok: true, evidence }));
} finally {
  await browser.close();
}
