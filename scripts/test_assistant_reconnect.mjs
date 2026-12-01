// The real browser API adapter recovers by reading the same run, never reposting.
import assert from "node:assert/strict";
import { assistantApi } from "../frontend/src/components/assistant/assistantApi.js";
import { errorView } from "../frontend/src/lib/assistantTurns.js";

globalThis.localStorage = { getItem: () => null };
Object.defineProperty(globalThis, "navigator", { value: { onLine: true }, configurable: true });
const calls = [];
const line = event => `data: ${JSON.stringify(event)}\n\n`;
const chunks = [line({ kind: "start", cursor: 0, turn_id: "durable-turn", run_id: "run_fixture" }),
  line({ kind: "tool", cursor: 1, tool: "propose_candidates" }) + line({ kind: "delta", cursor: 2, text: "Working." })];
let next = 0;
globalThis.fetch = async (path, init) => {
  calls.push({ path, method: init.method || "GET" });
  if (init.method === "POST") return new Response(new ReadableStream({
    async pull(controller) {
      await new Promise(resolve => setTimeout(resolve, 2));
      if (next < chunks.length) controller.enqueue(new TextEncoder().encode(chunks[next++]));
      else controller.error(new TypeError("fixture connection lost"));
    },
  }), { headers: { "content-type": "text/event-stream" } });
  assert.match(path, /after=2&limit=200$/);
  return Response.json({ run_id: "run_fixture", turn_id: "durable-turn", state: "completed", has_more: false,
    events: [{ kind: "done_tool", cursor: 3, tool: "propose_candidates", ok: true },
      { kind: "final", cursor: 4, reply: "One proposal is saved.", stopped: false }] });
};
const observed = [];
const final = await assistantApi.stream({ message: "Propose the room.", turn_id: "durable-turn" }, ev => observed.push(ev));
assert.equal(final.reply, "One proposal is saved.");
assert.equal(calls.filter(c => c.method === "POST").length, 1);
assert.equal(calls.filter(c => c.method === "GET").length, 1);
assert.equal(observed.filter(e => e.kind === "tool").length, 1);
assert.equal(observed.filter(e => e.kind === "delta").length, 1);
assert.equal(observed.filter(e => e.kind === "done_tool").length, 1);

calls.length = 0;
let sentFinal = false;
globalThis.fetch = async (path, init) => {
  calls.push({ path, method: init.method || "GET" });
  return new Response(new ReadableStream({
    async pull(output) {
      await new Promise(resolve => setTimeout(resolve, 2));
      if (!sentFinal) {
        sentFinal = true;
        output.enqueue(new TextEncoder().encode(line({ kind: "final", cursor: 4, reply: "Saved before teardown." })));
      } else output.error(new TypeError("fixture teardown failure"));
    },
  }));
};
assert.equal((await assistantApi.stream({ turn_id: "durable-turn" })).reply, "Saved before teardown.");
assert.equal(calls.length, 1);

calls.length = 0;
globalThis.fetch = async (path, init) => {
  calls.push({ path, method: init.method || "GET" });
  if (init.method === "POST") throw new TypeError("fixture response lost before start event");
  return Response.json({ run_id: "run_fixture", turn_id: "durable-turn", state: "interrupted", has_more: false, events: [],
    message: "Worker stopped; inspect saved effects." });
};
await assert.rejects(assistantApi.stream({ message: "Propose.", turn_id: "durable-turn" }), e => e.code === "run_interrupted");
assert.equal(calls.filter(c => c.method === "POST").length, 1);
assert.equal(errorView({ code: "run_interrupted" }).retry, undefined);

const controller = new AbortController();
controller.abort();
calls.length = 0;
globalThis.fetch = async () => { throw new DOMException("aborted", "AbortError"); };
await assert.rejects(assistantApi.stream({ message: "Stop.", turn_id: "durable-turn" }, null, controller.signal), e => e.code === "aborted");
assert.equal(calls.length, 0);
console.log("assistant reconnect: dropped streams, missing start, uncertain worker and Stop passed; no duplicate POST");
