// Starting a Kentucky AI sign-in (frontend/src/lib/signInStart.js): the browser opens only with an authorize URL in
// hand. When the server says sign-in is unavailable (503 { code: "unavailable" }: the platform unreachable, its
// discovery 404s, or names another issuer) nothing opens, the message is the in-app one, and Retry knows the intent.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { SIGN_IN_UNAVAILABLE, signInUnavailable, startThenOpen } from "../frontend/src/lib/signInStart.js";

let failed = 0;
async function test(name, fn) {
  try { await fn(); console.log("ok", name); } catch (e) { failed++; console.log("FAIL", name, "\n ", e?.stack || e); }
}

function serverError(status, detail) {
  return Object.assign(new Error(typeof detail === "string" ? detail : detail?.message || `${status}`), { status, detail });
}

await test("a URL from the server opens in the browser", async () => {
  const opened = [];
  const url = await startThenOpen(async (intent) => ({ authorize_url: `https://ka.example.test/oauth/authorize/?i=${intent}` }),
    async (u) => { opened.push(u); }, "create");
  assert.equal(url, "https://ka.example.test/oauth/authorize/?i=create");
  assert.deepEqual(opened, [url]);
});

for (const intent of ["signin", "create"]) {
  await test(`unavailable (${intent}): nothing opens, the in-app message, Retry with the same intent`, async () => {
    const opened = [];
    const start = async () => { throw serverError(503, { code: "unavailable", message: "Kentucky AI sign-in isn't available right now. Everything free still works." }); };
    const e = await startThenOpen(start, async (u) => { opened.push(u); }, intent).then(() => null, (x) => x);
    assert.ok(e, "it throws");
    assert.equal(opened.length, 0, "the browser never opens");
    assert.equal(e.message, SIGN_IN_UNAVAILABLE);
    assert.equal(e.retryIntent, intent);
    assert.ok(signInUnavailable(e));
  });
}

await test("a reply without an authorize URL (an HTML 404 read as {}) opens nothing", async () => {
  const opened = [];
  for (const reply of [{}, null, { authorize_url: "" }, { authorize_url: "javascript:alert(1)" }]) {
    const e = await startThenOpen(async () => reply, async (u) => { opened.push(u); }, "signin").then(() => null, (x) => x);
    assert.ok(e && e.retryIntent === "signin" && e.message === SIGN_IN_UNAVAILABLE);
  }
  assert.equal(opened.length, 0);
});

await test("other refusals keep their own message and offer no Retry", async () => {
  const opened = [];
  const e = await startThenOpen(async () => { throw serverError(403, { code: "not_allowed", message: "Your Kentucky AI account can't use this app yet." }); },
    async (u) => { opened.push(u); }).then(() => null, (x) => x);
  assert.equal(e.message, "Your Kentucky AI account can't use this app yet.");
  assert.equal(e.retryIntent, undefined);
  assert.equal(opened.length, 0);
});

await test("the backend's message and the frontend's are the same words", () => {
  const py = readFileSync(new URL("../backend/ka_account.py", import.meta.url), "utf8");
  assert.ok(py.includes(`SIGNIN_UNAVAILABLE = "${SIGN_IN_UNAVAILABLE}"`));
});

await test("every Sign in / Create an account surface offers Retry", () => {
  for (const f of ["components/FirstRunAccount.jsx", "components/AccountAiTab.jsx", "pages/Marketplace.jsx"]) {
    const src = readFileSync(new URL(`../frontend/src/${f}`, import.meta.url), "utf8");
    assert.match(src, /retryIntent/, f);
    assert.match(src, />\{tx\("Retry"\)\}</, f);
  }
  // signing in happens in the app's own account card (owner decision), never in the pane (launch blocker 2026-11-21: the
  // platform's CSRF check refused its sign-in form in the pane); the browser fallback is top-level. test_signin_top_level.mjs
  const pane = readFileSync(new URL("../frontend/src/pages/Marketplace.jsx", import.meta.url), "utf8");
  assert.match(pane, /openSignIn\(wantIntent/);
  const account = readFileSync(new URL("../frontend/src/lib/account.js", import.meta.url), "utf8");
  const signIn = account.slice(account.indexOf("export async function startSignIn"), account.indexOf("export async function signOut"));
  assert.match(signIn, /openExternal/);
  assert.doesNotMatch(signIn, /openPortal\(/);
});

if (failed) { console.log(`${failed} failed`); process.exit(1); }
console.log("signin start: all passed");
