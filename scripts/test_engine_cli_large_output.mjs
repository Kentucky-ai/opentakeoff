// engine_cli's conversational modes write their answer and then exit. process.exit() does not wait for a
// pipe's pending writes, and on macOS stdout pipes are asynchronous, so an answer larger than the pipe
// buffer (~64 KB) reached the backend truncated ("trace engine: JSONDecodeError ... Unterminated string").
// A dense sheet's symbol sweep is exactly that: thousands of matches. Pin the whole line arriving intact.
import { strict as assert } from "node:assert";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";

const CLI = fileURLToPath(new URL("../mcp/scripts/engine_cli.mjs", import.meta.url));
const W = 1000, H = 1000, N = 60;            // a 60 x 60 grid of identical unit squares = 3600 sweep matches
const segs = [], widths = [], flags = [];
const side = 0.004, pitch = 0.0155;
for (let i = 0; i < N; i++) for (let j = 0; j < N; j++) {
  const x = 0.02 + i * pitch, y = 0.02 + j * pitch;
  for (const [a, b, c, d] of [[x, y, x + side, y], [x + side, y, x + side, y + side], [x + side, y + side, x, y + side], [x, y + side, x, y]]) {
    segs.push(a, b, c, d); widths.push(0.5); flags.push(0);
  }
}
const reply = { segs, widths, flags, truncated: false, seg_count: flags.length, seg_total: flags.length, page_pt: [W, H], pages: 1, image_frac: 0 };
const seed = { rect: [0.0195, 0.0195, 0.0195 + side + 0.0005, 0.0195 + side + 0.0005] };

const child = spawn(process.execPath, [CLI, "symbol-sweep"], { stdio: ["pipe", "pipe", "pipe"] });
let out = "", err = "";
child.stdout.setEncoding("utf8"); child.stderr.setEncoding("utf8");
child.stderr.on("data", (d) => { err += d; });
let seen = 0;
child.stdout.on("data", (d) => {
  out += d;
  // answer each window fetch line with the whole sheet (never truncated)
  while (out.includes("\n")) {
    const nl = out.indexOf("\n"); const line = out.slice(0, nl); out = out.slice(nl + 1);
    const msg = JSON.parse(line);
    if (msg.fetch) child.stdin.write(JSON.stringify(reply) + "\n");
    else { out = line; seen++; return; }
  }
});
child.stdin.write(JSON.stringify({ seed_key: "big.pdf#1", seed, targets: ["big.pdf#1"], scales: {} }) + "\n");
const code = await new Promise((resolve) => child.on("close", resolve));
assert.equal(code, 0, `engine_cli exited ${code}: ${err}`);
assert.equal(seen, 1, "one done line expected");
assert.ok(out.length > 200_000, `the answer must be larger than a pipe buffer to mean anything (got ${out.length} bytes)`);
const done = JSON.parse(out).done;
assert.ok(!done.error, done.error);
assert.ok(done.totals.matches >= N * N - 1, `expected ~${N * N} matches, got ${done.totals.matches}`);
console.log(`engine_cli symbol-sweep: ${out.length} byte answer arrived whole (${done.totals.matches} matches)`);
