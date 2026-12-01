// Assistant recovery keeps reading the run through network errors and 5xx until its deadline, a
// 4xx still stops it, and a live stream that goes silent is abandoned for the GET-only recovery.
import assert from "node:assert/strict";
import { assistantApi, assistantTiming } from "../frontend/src/components/assistant/assistantApi.js";

globalThis.localStorage = { getItem: () => null };
Object.defineProperty(globalThis, "navigator", { value: { onLine: true }, configurable: true });
Object.assign(assistantTiming, { recoverMs: 2_000, requestMs: 200, stallMs: 50, retryMs: 5 });
const final = { run_id: "r", turn_id: "t", state: "completed", has_more: false, events: [{ kind: "final", cursor: 3, reply: "Saved." }] };

{
  // two dropped reads and a 502, then the run answers
  const calls = [];
  globalThis.fetch = async (path, init) => {
    calls.push(init.method || "GET");
    if (calls.length <= 2) throw new TypeError("fixture network error");
    if (calls.length === 3) return Response.json({ detail: "bad gateway" }, { status: 502 });
    return Response.json(final);
  };
  assert.equal((await assistantApi.recover("t")).reply, "Saved.");
  assert.equal(calls.length, 4);
  assert.ok(calls.every((method) => method === "GET"));
}

{
  // a refusal is not retried
  let calls = 0;
  globalThis.fetch = async () => { calls++; return Response.json({ detail: "forbidden" }, { status: 403 }); };
  await assert.rejects(assistantApi.recover("t"), (e) => e.code === "forbidden");
  assert.equal(calls, 1);
}

{
  // unreachable until the deadline: the connection message, not a hang
  Object.assign(assistantTiming, { recoverMs: 60 });
  globalThis.fetch = async () => { throw new TypeError("offline"); };
  await assert.rejects(assistantApi.recover("t"), (e) => e.code === "run_interrupted" && /connection is unavailable/.test(e.message));
  Object.assign(assistantTiming, { recoverMs: 2_000 });
}

{
  // a stream that sends its start event and then nothing: abandoned after stallMs, recovered by GET
  const calls = [];
  globalThis.fetch = async (path, init) => {
    calls.push(init.method || "GET");
    if (init.method === "POST") {
      let sent = false;
      return new Response(new ReadableStream({
        pull(controller) {
          if (sent) return new Promise(() => {});   // silent forever
          sent = true;
          controller.enqueue(new TextEncoder().encode(`data: ${JSON.stringify({ kind: "start", cursor: 0 })}\n\n`));
        },
      }));
    }
    assert.match(path, /after=0&limit=200$/);
    return Response.json(final);
  };
  const started = Date.now();
  assert.equal((await assistantApi.stream({ message: "Go.", turn_id: "t" })).reply, "Saved.");
  assert.ok(Date.now() - started < 1_500);
  assert.deepEqual(calls, ["POST", "GET"]);
}

console.log("assistant recovery: retries network errors and 5xx to its deadline, stops on 4xx, abandons a stalled stream");
