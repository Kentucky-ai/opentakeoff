// api.js request(): reads time out as retryable errors instead of hanging, writes keep no default
// deadline, a caller's own abort is not reported as a timeout, and errorMessage never yields
// "[object Object]".
import assert from "node:assert/strict";
import { errorMessage, openItemsParam, request } from "../frontend/src/api.js";

// the Internal draft's ?open= items: "|"-joined, a "|" inside an item cannot split it, whole items dropped past the cap
assert.equal(openItemsParam(["Every line reviewed::12 of 12 lines not reviewed.", "", "A|B"]), "Every line reviewed::12 of 12 lines not reviewed.|A/B");
assert.equal(openItemsParam(Array.from({ length: 40 }, (_, i) => `Check ${i}::${"x".repeat(80)}`)).split("|").every((x) => x.endsWith("x")), true);

assert.equal(errorMessage("Nope"), "Nope");
assert.equal(errorMessage({ message: "Bid locked", error: "bid_locked" }), "Bid locked");
assert.equal(errorMessage({ error: "field_conflict" }, "409 Conflict"), "409 Conflict");
assert.equal(errorMessage([{ loc: ["body", "qty"], msg: "Input should be a number" }, { msg: "Field required" }]), "Input should be a number; Field required");
assert.equal(errorMessage({ nested: { a: 1 } }, "fallback"), "fallback");
assert.equal(errorMessage(undefined, "fallback"), "fallback");

const seen = [];
// a server that never answers, but honours the abort signal like real fetch
globalThis.fetch = (url, init) => new Promise((resolve, reject) => {
  seen.push(init);
  const abort = () => reject(Object.assign(new Error("aborted"), { name: "AbortError" }));
  if (init.signal?.aborted) abort(); else init.signal?.addEventListener("abort", abort);
});
const hung = await request("/projects/p/state", { timeoutMs: 20 }).then(() => null, (e) => e);
assert.equal(hung.timeout, true);
assert.equal(hung.retryable, true);
assert.equal(hung.status, undefined);
assert.match(hung.message, /did not answer in time/);

// writes carry no default deadline signal
request("/projects/p/ops", { method: "POST", body: "{}" }).catch(() => {});
await new Promise((resolve) => setTimeout(resolve, 0));   // authedFetch awaits the credentials first
assert.equal(seen.at(-1).signal, undefined);
// reads do, by default
request("/projects/p").catch(() => {});
await new Promise((resolve) => setTimeout(resolve, 0));
assert.ok(seen.at(-1).signal);
assert.equal("timeoutMs" in seen.at(-1), false);

// the caller's own abort stays an abort
const own = new AbortController();
const pending = request("/projects/p/state", { signal: own.signal, timeoutMs: 10_000 }).then(() => null, (e) => e);
own.abort();
const aborted = await pending;
assert.equal(aborted.name, "AbortError");
assert.equal(aborted.timeout, undefined);

// a structured 422 reads as words
globalThis.fetch = async () => ({ ok: false, status: 422, statusText: "Unprocessable", headers: new Map(),
  json: async () => ({ detail: [{ msg: "Input should be a number" }] }) });
const invalid = await request("/projects/p/estimate", { method: "PATCH", body: "{}" }).then(() => null, (e) => e);
assert.equal(invalid.status, 422);
assert.equal(invalid.message, "Input should be a number");

console.log("api request ok");
process.exit(0);   // the never-answering fetches above hold no timers, but say so explicitly
