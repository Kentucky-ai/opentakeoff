// Windows first-run saves (field data 2026-12): the setup flow retries a save the workspace refused for a moment, once and
// quietly, and an API failure report says why it failed (the backend's error code and a scrubbed message), never a path,
// an email or a typed name.
import assert from "node:assert/strict";

globalThis.window ??= { dispatchEvent() {}, addEventListener() {}, removeEventListener() {} };
globalThis.Event ??= class { constructor(type) { this.type = type; } };

const { api, apiFailureReport, scrubErrorMessage } = await import("../frontend/src/api.js");
const { markSheet, isRetryableSaveError } = await import("../frontend/src/pages/Setup/setupStore.js");

const refused = (code, status = 503) => Object.assign(new Error("not saved"), { status, detail: { code, message: "not saved" } });

// ── the quiet retry ──────────────────────────────────────────────────────────────────────────────────────────────────
assert.equal(isRetryableSaveError(refused("workspace_no_permission")), true);
assert.equal(isRetryableSaveError(refused("workspace_busy")), true);
assert.equal(isRetryableSaveError(refused("disk_full", 507)), false);
assert.equal(isRetryableSaveError(refused("workspace_read_only")), false);
assert.equal(isRetryableSaveError(Object.assign(new Error("x"), { status: 503, detail: "internal" })), false);
assert.equal(isRetryableSaveError(null), false);

const real = api.companySetupProgress;
try {
  // refused once, then saved: the caller only sees the saved view
  let calls = 0;
  api.companySetupProgress = async () => { calls += 1; if (calls === 1) throw refused("workspace_no_permission"); return { sheets: [] }; };
  assert.deepEqual(await markSheet("company", "saved", { retryMs: 0 }), { sheets: [] });
  assert.equal(calls, 2);

  // refused twice: the second refusal reaches the caller (the flow shows it), and there is no third try
  calls = 0;
  api.companySetupProgress = async () => { calls += 1; throw refused("workspace_busy"); };
  await assert.rejects(markSheet("company", "saved", { retryMs: 0 }), (e) => e.detail.code === "workspace_busy");
  assert.equal(calls, 2);

  // anything else is not retried
  calls = 0;
  api.companySetupProgress = async () => { calls += 1; throw refused("disk_full", 507); };
  await assert.rejects(markSheet("company", "saved", { retryMs: 0 }), (e) => e.status === 507);
  assert.equal(calls, 1);
} finally {
  api.companySetupProgress = real;
}

// ── what a failure report says ───────────────────────────────────────────────────────────────────────────────────────
const busy = apiFailureReport("/company/setup/progress", "post", 503, "http_5xx",
  { code: "workspace_no_permission", message: "OpenTakeoff has no permission to write in its workspace folder, so this was not saved." });
assert.equal(busy.props.code, "workspace_no_permission");
assert.equal(busy.props.status, 503);
assert.equal(busy.props.method, "POST");
assert.match(busy.message, /^api http_5xx 503 workspace_no_permission: OpenTakeoff has no permission/);

// free text with no code (a string detail, a message without a code) is never sent: it can hold file or project names.
// No detail at all: the status only, as before
const named = apiFailureReport("/x", "GET", 500, "http_5xx", "Could not open Maple Street Clinic bid.pdf");
assert.equal(named.message, "api http_5xx 500");
assert.equal("code" in named.props, false);
assert.ok(!JSON.stringify(named).includes("Maple"));
assert.equal(apiFailureReport("/x", "GET", 500, "http_5xx", { message: "Maple Street Clinic" }).message, "api http_5xx 500");
assert.equal(apiFailureReport("/x", "GET", 500, "http_5xx", ["Maple Street Clinic"]).message, "api http_5xx 500");
assert.equal(apiFailureReport("/x", "GET", 0, "network").message, "api network");
// a code that is not an identifier is not sent
assert.equal("code" in apiFailureReport("/x", "GET", 503, "http_5xx", { code: "C:\\Users\\pat", message: "m" }).props, false);
assert.equal("code" in apiFailureReport("/x", "GET", 503, "http_5xx", { code: "x".repeat(80), message: "m" }).props, false);

// the message: capped at ~200 characters, and no paths, emails or quoted names
assert.ok(apiFailureReport("/x", "GET", 500, "http_5xx", { code: "disk_full", message: "y".repeat(500) }).message.length < 260);
const scrubbed = scrubErrorMessage(`Could not write C:\\Users\\Pat Smith\\OpenTakeoff\\settings.json. Also /home/pat/ws/a.json, ~/x, \\\\server\\share\\b for "Maple Street Clinic" by pat@example.com and 'Oak Bid'`);
for (const leak of ["Pat", "Smith", "settings.json", "home", "server", "share", "Maple", "example.com", "Oak"]) assert.ok(!scrubbed.includes(leak), `${leak} leaked: ${scrubbed}`);
assert.match(scrubbed, /^Could not write <path>\. Also <path>, <path>, <path>.*"…" by <email> and "…"$/);   // a path runs to its clause's end
assert.equal(scrubErrorMessage("read and/or write failed"), "read and/or write failed");   // a slash in prose is not a path

console.log("test_save_retry_and_reports: ok");
