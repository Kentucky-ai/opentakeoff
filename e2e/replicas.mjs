import assert from "node:assert/strict";
import fs from "node:fs";
import { execFileSync } from "node:child_process";
const { chromium } = await import(
  process.env.OTP_PLAYWRIGHT_MODULE || "playwright"
);
const bases = [
  process.env.OTP_E2E_URL || "http://127.0.0.1:8005",
  process.env.OTP_E2E_SECOND_URL || "http://127.0.0.1:8006",
];
if (
  bases.some(
    (base) => !["localhost", "127.0.0.1"].includes(new URL(base).hostname),
  )
)
  throw new Error("Use disposable local replicas.");
const seats = JSON.parse(
  fs.readFileSync(process.env.OTP_E2E_SEATS_FILE, "utf8"),
);
const python = process.env.OTP_E2E_PYTHON || "backend/.venv/bin/python";
const browser = await chromium.launch({
  headless: true,
  ...(process.env.OTP_CHROMIUM_PATH
    ? { executablePath: process.env.OTP_CHROMIUM_PATH }
    : {}),
});
const contexts = await Promise.all(bases.map(() => browser.newContext()));
const errors = [];
let pid;
async function json(index, method, path, options = {}) {
  const response = await contexts[index].request[method](
    bases[index] + path,
    options,
  );
  assert.equal(
    response.status(),
    200,
    `${method} ${path}: ${await response.text()}`,
  );
  return response.json();
}
try {
  for (let i = 0; i < 2; i++)
    await json(i, "post", "/api/login", {
      data: {
        name: seats[i].email,
        password: seats[i].password,
        accept_terms: true,
      },
    });
  const teammate = await json(1, "get", "/api/me");
  pid = (
    await json(0, "post", "/api/projects", { data: { name: "Maple Clinic", work_packages: [{ id: "floors", label: "Flooring", trade: "flooring", suite_id: "flooring" }], active_work_package_id: "floors" } })
  ).id;
  const root = `/api/projects/${pid}`;
  await json(0, "post", root + "/members", {
    data: { user_id: teammate.user_id, role: "estimator" },
  });
  const pdf = execFileSync(python, [
    "-c",
    "import pymupdf,sys; d=pymupdf.open(); p=d.new_page(); p.insert_text((72,72),'A101 - Maple Clinic - Synthetic plan'); sys.stdout.buffer.write(d.tobytes())",
  ]);
  await json(0, "post", root + "/upload", {
    multipart: {
      files: { name: "A101.pdf", mimeType: "application/pdf", buffer: pdf },
    },
  });
  const download = await contexts[1].request.get(
    bases[1] + root + "/canvas/source/A101.pdf",
  );
  assert.equal(download.status(), 200);
  assert.deepEqual(await download.body(), pdf);
  const half = Math.floor(pdf.length / 2);
  for (let i = 0; i < 2; i++)
    await json(i, "post", root + "/upload-chunk", {
      multipart: {
        upload_id: "synthetic_cross_replica",
        name: "A102.pdf",
        index: String(i),
        total: "2",
        chunk: {
          name: "part",
          mimeType: "application/octet-stream",
          buffer: i ? pdf.subarray(half) : pdf.subarray(0, half),
        },
      },
    });
  execFileSync(python, ["e2e/seed-estimate.py", pid], { env: process.env });
  const pages = await Promise.all(contexts.map((context) => context.newPage()));
  for (const page of pages) {
    page.on("pageerror", (error) => errors.push(error.message));
    await page.addInitScript(() =>
      localStorage.setItem("spline_tour_seen", "1"),
    );
  }
  await Promise.all(
    pages.map((page, i) => page.goto(bases[i] + `/projects/${pid}#estimate`)),
  );
  for (const page of pages) await openTypedQuantities(page);
  await Promise.all(
    pages.map((page) =>
      page.getByLabel("Area for LVT-1", { exact: true }).waitFor(),
    ),
  );
  await pages[0].getByLabel("Area for LVT-1", { exact: true }).fill("25");
  await pages[0].getByLabel("Area for LVT-2", { exact: true }).click();
  await pages[1].waitForFunction(
    () =>
      document.querySelector('[aria-label="Area for LVT-1"]')?.value === "25",
  );
  await json(0, "post", root + "/reassess", { data: {} });
  let job;
  for (let attempt = 0; attempt < 100; attempt++) {
    job = await json(attempt % 2, "get", root + "/parse-status");
    if (["done", "error"].includes(job.state)) break;
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  assert.equal(job.state, "done", JSON.stringify(job));
  assert.ok(job.job_id);
  assert.equal(
    (await json(0, "get", root + "/parse-status")).job_id,
    (await json(1, "get", root + "/parse-status")).job_id,
  );
  assert.equal(
    (await json(1, "get", root + "/model")).scope_items[0].measure.area_sf,
    25,
  );
  if (process.env.OTP_E2E_EVIDENCE_DIR) {
    fs.mkdirSync(process.env.OTP_E2E_EVIDENCE_DIR, { recursive: true });
    await pages[1]
      .getByLabel("Area for LVT-1", { exact: true })
      .scrollIntoViewIfNeeded();
    await pages[1].screenshot({
      path: process.env.OTP_E2E_EVIDENCE_DIR + "/replica-edit.png",
    });
  }
  // The same cookie works on either server; logging it out revokes it on both.
  const cookies = await contexts[0].cookies();
  const cookie = cookies.map((item) => `${item.name}=${item.value}`).join("; ");
  assert.equal(
    (
      await contexts[1].request.get(bases[1] + "/api/me", {
        headers: { Cookie: cookie },
      })
    ).status(),
    200,
  );
  await json(0, "delete", root);
  pid = null;
  await json(0, "post", "/api/logout");
  assert.equal(
    (
      await contexts[1].request.get(bases[1] + "/api/me", {
        headers: { Cookie: cookie },
      })
    ).status(),
    401,
  );
  assert.deepEqual(errors, []);
  console.log(
    "Two replicas: R2 transport and fresh cache, cross-server chunks, live quantity, shared durable job and cross-server logout passed.",
  );
} finally {
  if (pid)
    await contexts[0].request
      .delete(bases[0] + `/api/projects/${pid}`)
      .catch(() => {});
  await Promise.all(contexts.map((context) => context.close()));
  await browser.close();
}

// Hand-typed scope quantities sit in the Estimate tab's Bid settings drawer (the toolbar's "More project actions" →
// Bid settings), in its collapsed "Typed quantities" section: open both before using the Area / Perimeter fields.
async function openTypedQuantities(page) {
  const stage = page.locator('[data-tour="estimate-price"]');
  await stage.getByRole("button", { name: "More project actions", exact: true }).click();
  await page.getByRole("menuitem", { name: /^Bid settings/ }).click();
  const summary = page.locator("summary").filter({ hasText: /^Typed quantities/ }).first();
  await summary.waitFor();
  if (!(await summary.evaluate((el) => el.parentElement.open))) await summary.click();
}
