import assert from "node:assert/strict";
import { forgetRun, pendingRun, rememberRun, runOwner, tabStorage } from "../frontend/src/lib/assistantRunAnchor.js";
import { assistantApi } from "../frontend/src/components/assistant/assistantApi.js";
import { applyEvent, newTurn } from "../frontend/src/lib/assistantTurns.js";
const data = new Map();
const storage = { getItem: key => data.get(key), setItem: (key, value) => data.set(key, value), removeItem: key => data.delete(key) };
rememberRun(storage, "seat-a", { turn_id: "turn-one", project_id: "p1", conversation_id: "c1", message: "private words", attachments: ["secret"] }, 100);
assert.equal(data.size, 1);
assert.doesNotMatch([...data.values()].join(), /private words|secret|message|attachments/);
assert.equal(pendingRun(storage, "seat-a", "p2", 200), null);
assert.equal(pendingRun(storage, "seat-b", "p1", 200), null);
assert.equal(pendingRun(storage, "seat-a", "p1", 200).turn_id, "turn-one");
forgetRun(storage, "seat-a", "different-run"); assert.equal(data.size, 1);
forgetRun(storage, "seat-a", "turn-one"); assert.equal(data.size, 0);
rememberRun(storage, "seat-a", { turn_id: "turn-one" }, 100);
assert.equal(pendingRun(storage, "seat-a", null, 100 + 24 * 60 * 60 * 1000 + 1), null);
assert.equal(data.size, 0);
rememberRun(storage, "seat-a", { turn_id: "../bad" }, 100);
assert.equal(pendingRun(storage, "seat-a", null, 200), null);
assert.equal(runOwner({ user_id: "stable-seat", name: "Renameable" }), "stable-seat");
assert.doesNotThrow(() => rememberRun({ setItem() { throw new Error("private mode"); } }, "a", { turn_id: "ok" }));
Object.defineProperty(globalThis, "sessionStorage", { get() { throw new Error("disabled"); }, configurable: true });
assert.equal(tabStorage(), null);
globalThis.localStorage = { getItem: () => null };
let calls = [], turn = newTurn({ id: "turn-one", ask: "Recovered request" });
globalThis.fetch = async (path, init) => {
  calls.push({ path, method: init.method || "GET" });
  assert.match(path, /by-turn\/turn-one\/events\?after=0&limit=200$/);
  return Response.json({ run_id: "r1", turn_id: "turn-one", conversation_id: "c1", state: "completed", has_more: false,
    events: [{ kind: "tool", cursor: 1, tool: "verify_takeoff" },
      { kind: "done_tool", cursor: 2, tool: "verify_takeoff", ok: true },
      { kind: "final", cursor: 3, reply: "Saved evidence recovered." }] });
};
const final = await assistantApi.recover("turn-one", ev => { turn = applyEvent(turn, ev); });
turn = applyEvent(turn, final);
assert.equal(turn.steps.length, 1); assert.equal(turn.steps[0].state, "ok");
assert.equal(turn.reply, "Saved evidence recovered.");
assert.deepEqual(calls.map(c => c.method), ["GET"]);
calls = [];
globalThis.fetch = async (path, init) => {
  calls.push({ method: init.method || "GET" });
  return Response.json({ state: "interrupted", has_more: false, events: [], message: "Inspect saved effects." });
};
await assert.rejects(assistantApi.recover("turn-one"), error => error.code === "run_interrupted");
assert.deepEqual(calls.map(c => c.method), ["GET"]);
calls = [];
globalThis.fetch = async (path, init) => {
  calls.push({ method: init.method || "GET" });
  return Response.json({ state: "redacted", has_more: false, events: [], message: "Diagnostic content removed." });
};
await assert.rejects(assistantApi.recover("turn-one"), error => error.code === "run_redacted");
assert.deepEqual(calls.map(c => c.method), ["GET"]);
console.log("assistant reload: owner/project isolation, reference-only TTL, GET-only replay and worker-loss refusal passed");
