import assert from "node:assert/strict";
import fs from "node:fs";
const { chromium } = await import(
  process.env.OTP_PLAYWRIGHT_MODULE || "playwright"
);
const base = process.env.OTP_E2E_URL || "http://127.0.0.1:8003";
if (!["127.0.0.1", "localhost"].includes(new URL(base).hostname))
  throw new Error("Use a disposable local tenant.");
const seats = JSON.parse(
  fs.readFileSync(process.env.OTP_E2E_SEATS_FILE, "utf8"),
);
const browser = await chromium.launch({
  headless: true,
  ...(process.env.OTP_CHROMIUM_PATH
    ? { executablePath: process.env.OTP_CHROMIUM_PATH }
    : {}),
});
const contexts = await Promise.all([
  browser.newContext(),
  browser.newContext(),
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
  for (let i = 0; i < 2; i++)
    await json(contexts[i], "post", "/api/login", {
      name: seats[i].email,
      password: seats[i].password,
      accept_terms: true,
    });
  pid = (
    await json(contexts[0], "post", "/api/projects", { name: "Maple Clinic" })
  ).id;
  const root = `/api/projects/${pid}`;
  const reviewer = await json(contexts[1], "get", "/api/me");
  await json(contexts[0], "post", root + "/members", {
    user_id: reviewer.user_id,
    role: "reviewer",
  });
  await json(contexts[0], "post", root + "/comments", {
    body: "Please review the lobby.",
    anchor: { kind: "project_meta", entity_id: "root" },
  });
  await contexts[1].addInitScript(() =>
    localStorage.setItem("spline_tour_seen", "1"),
  );
  const page = await contexts[1].newPage();
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(base + root.replace("/api", "") + "#activity");
  // The Activity feed starts folded ("N changes · Show"); the record export sits behind its own toggle inside it.
  await page.locator("[data-activity-feed] > button.pw-activity-head[aria-expanded=false]").click();
  await page.getByRole("button", { name: "Export a session record…", exact: true }).click();
  const downloadPromise = page.waitForEvent("download");
  await page
    .getByRole("button", { name: "Export session record (PDF)", exact: true })
    .click();
  const download = await downloadPromise;
  assert.equal(download.suggestedFilename(), "Session Record.pdf");
  const path = await download.path();
  assert.equal(fs.readFileSync(path).subarray(0, 5).toString(), "%PDF-");
  if (process.env.OTP_E2E_EVIDENCE_DIR) {
    fs.mkdirSync(process.env.OTP_E2E_EVIDENCE_DIR, { recursive: true });
    await download.saveAs(
      process.env.OTP_E2E_EVIDENCE_DIR + "/session-record.pdf",
    );
    await page.screenshot({
      path: process.env.OTP_E2E_EVIDENCE_DIR + "/record-export.png",
    });
  }
  await page
    .getByLabel("Record start date", { exact: true })
    .fill("2026-02-02");
  await page.getByLabel("Record end date", { exact: true }).fill("2026-02-01");
  await page
    .getByRole("button", { name: "Export session record (PDF)", exact: true })
    .click();
  await page
    .getByText("Choose an end date on or after the start date.", {
      exact: true,
    })
    .waitFor();
  assert.deepEqual(errors, []);
  console.log(
    "Session record: reviewer PDF download, filename, actual bytes and period validation passed.",
  );
} finally {
  if (pid) await contexts[0].request.delete(base + `/api/projects/${pid}`);
  await Promise.all(contexts.map((c) => c.close()));
  await browser.close();
}
