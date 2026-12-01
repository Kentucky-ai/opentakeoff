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
  // Start from a clear bell: adding the reviewer is itself a notification ("Dana added you to Maple Clinic"), and a
  // reused tenant keeps earlier runs' entries. Mark everything read (the bell's "Mark all read") before counting.
  for (const context of contexts)
    await json(context, "post", "/api/notifications/read-all");
  for (const context of contexts)
    await context.addInitScript(() =>
      localStorage.setItem("spline_tour_seen", "1"),
    );
  const pages = await Promise.all(contexts.map((c) => c.newPage()));
  const sameUser = await contexts[1].newPage();
  for (const page of [...pages, sameUser]) {
    page.on("pageerror", (error) => errors.push(error.message));
    await page.goto(base + "/");
    await page
      .getByRole("button", { name: "Notifications (0 unread)", exact: true })
      .waitFor();
  }
  const comment = (
    await json(contexts[0], "post", root + "/comments", {
      body: `Please review @<${reviewer.user_id}>.`,
      anchor: { kind: "project_meta", entity_id: "root" },
    })
  ).comment;
  for (const page of [pages[1], sameUser])
    await page
      .getByRole("button", { name: "Notifications (1 unread)", exact: true })
      .waitFor();
  assert.equal(
    await pages[0]
      .getByRole("button", { name: "Notifications (0 unread)", exact: true })
      .count(),
    1,
  );
  await pages[1]
    .getByRole("button", { name: "Notifications (1 unread)", exact: true })
    .click();
  await pages[1]
    .getByRole("button", { name: /mentioned you on Maple Clinic/ })
    .click();
  await pages[1].waitForURL(
    (url) =>
      url.searchParams.get("comment_id") === comment.id &&
      url.hash === "#comments",
  );
  await pages[1].getByText("Mentioned you", { exact: true }).waitFor();
  for (const page of [pages[1], sameUser])
    await page
      .getByRole("button", { name: "Notifications (0 unread)", exact: true })
      .waitFor();
  await sameUser.reload();
  await sameUser
    .getByRole("button", { name: "Notifications (0 unread)", exact: true })
    .click();
  await sameUser
    .getByRole("button", { name: /mentioned you on Maple Clinic/ })
    .waitFor();
  if (process.env.OTP_E2E_EVIDENCE_DIR) {
    fs.mkdirSync(process.env.OTP_E2E_EVIDENCE_DIR, { recursive: true });
    await sameUser.screenshot({
      path: process.env.OTP_E2E_EVIDENCE_DIR + "/notification-bell.png",
    });
  }
  assert.deepEqual(errors, []);
  console.log(
    "Notification bell: live private delivery, thread navigation, shared read count and reload persistence passed.",
  );
} finally {
  if (pid) await contexts[0].request.delete(base + `/api/projects/${pid}`);
  await Promise.all(contexts.map((context) => context.close()));
  await browser.close();
}
