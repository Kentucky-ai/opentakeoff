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
  for (let index = 0; index < 2; index++)
    await json(contexts[index], "post", "/api/login", {
      name: seats[index].email,
      password: seats[index].password,
      accept_terms: true,
    });
  pid = (
    await json(contexts[0], "post", "/api/projects", { name: "Maple Clinic" })
  ).id;
  const root = `/api/projects/${pid}`,
    person = await json(contexts[1], "get", "/api/me");
  await json(contexts[0], "post", root + "/members", {
    user_id: person.user_id,
    role: "reviewer",
  });
  const pages = await Promise.all(contexts.map((context) => context.newPage()));
  for (const page of pages)
    page.on("pageerror", (error) => errors.push(error.message));
  await Promise.all(
    pages.map((page) => page.goto(`${base}/projects/${pid}#comments`)),
  );
  // The Overview's Comments section starts folded to one line ("No comments yet · Comment"): open it.
  for (const page of pages)
    await page.locator("[data-comments-folded] button[aria-expanded=false]").click();
  await Promise.all(
    pages.map((page) =>
      page.getByLabel("Comment text", { exact: true }).waitFor(),
    ),
  );
  await pages[0]
    .getByLabel("Comment text", { exact: true })
    .fill("Please review the scope.");
  await pages[0]
    .getByLabel("Mention a teammate", { exact: true })
    .selectOption(person.user_id);
  await pages[0]
    .getByRole("button", { name: "Post comment", exact: true })
    .click();
  await pages[1].getByText("Mentioned you", { exact: true }).waitFor();
  await pages[1]
    .getByText("Please review the scope.", { exact: false })
    .waitFor();
  await pages[1].getByRole("button", { name: "Reply", exact: true }).click();
  await pages[1]
    .getByLabel("Comment text", { exact: true })
    .fill("Reviewed the drawings.");
  await pages[1]
    .getByRole("button", { name: "Send reply", exact: true })
    .click();
  await pages[0].getByText("Reviewed the drawings.", { exact: true }).waitFor();
  await pages[1]
    .getByRole("button", { name: "Resolve thread", exact: true })
    .click();
  await pages[0].getByText("Resolved", { exact: true }).waitFor();
  await pages[0]
    .getByRole("button", { name: "Reopen thread", exact: true })
    .click();
  await pages[1].getByText("Open", { exact: true }).waitFor();
  assert.equal(
    (
      await contexts[1].request.post(base + root + "/edit", {
        data: { target: "notes", fields: { notes: "Refused" } },
      })
    ).status(),
    403,
  );
  // Delay a committed reply; newer typing must survive its acknowledgment.
  let release, committed;
  const gate = new Promise((resolve) => {
      release = resolve;
    }),
    saved = new Promise((resolve) => {
      committed = resolve;
    });
  await pages[0].route("**/comments", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    const response = await route.fetch();
    assert.equal(response.status(), 200);
    committed();
    await gate;
    await route.fulfill({ response });
  });
  await pages[0]
    .getByLabel("Comment text", { exact: true })
    .fill("First additional thread.");
  await pages[0]
    .getByRole("button", { name: "Post comment", exact: true })
    .click();
  await saved;
  await pages[0]
    .getByLabel("Comment text", { exact: true })
    .fill("New unsent draft.");
  release();
  await pages[0]
    .getByRole("button", { name: "Post comment", exact: true })
    .waitFor();
  assert.equal(
    await pages[0].getByLabel("Comment text", { exact: true }).inputValue(),
    "New unsent draft.",
  );
  await pages[0].unroute("**/comments");
  if (process.env.OTP_E2E_SCREENSHOTS)
    await pages[1].screenshot({
      path: process.env.OTP_E2E_SCREENSHOTS + "/comment-round.png",
    });
  assert.deepEqual(errors, []);
  console.log(
    "Two browsers: project discussion before a model exists, member mention, live reply/resolve/reopen, reviewer write boundary and late receipt preserving a newer draft passed",
  );
} finally {
  if (pid) await contexts[0].request.delete(base + `/api/projects/${pid}`);
  await browser.close();
}
