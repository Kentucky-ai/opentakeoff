// mcp/scripts/engine_cli.mjs — the stdin/stdout contract the Python backend
// depends on (POST /canvas/derive-transitions shells out to this). Pinned by
// piping a fixture through the REAL CLI as a child process and comparing
// against a direct sharedRuns call — if the CLI reshapes, drops a field, or
// gains a dependency the deployed tree doesn't have, this trips.
import { strict as assert } from "node:assert";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { sharedRuns } from "../frontend/src/lib/transitions.js";

const CLI = fileURLToPath(new URL("../mcp/scripts/engine_cli.mjs", import.meta.url));
const OPTS = { step_ft: 0.25, touch_ft: 1 / 12, max_gap_ft: 1.0, min_len_ft: 1.0 };
const A = [[0, 0], [10, 0], [10, 10], [0, 10]];
const B = [[10.04, 0], [20, 0], [20, 10], [10.04, 10]];   // 0.48" gap → butt joint
const C = [[0, 10.5], [10, 10.5], [10, 20], [0, 20]];     // 6" gap → wall-separated

const run = (payload) =>
  JSON.parse(execFileSync(process.execPath, [CLI, "shared-runs"], {
    input: JSON.stringify(payload), encoding: "utf8",
  }));

const out = run({ pairs: [{ key: "ab", a: A, b: B }, { key: "ac", a: A, b: C }], opts: OPTS });
assert.equal(out.ok, true);
assert.deepEqual(
  out.results,
  [
    { key: "ab", runs: sharedRuns(A, B, OPTS).map(({ kind, length_ft, gap_ft, at, path }) => ({ kind, length_ft, gap_ft, at, path })) },
    { key: "ac", runs: sharedRuns(A, C, OPTS).map(({ kind, length_ft, gap_ft, at, path }) => ({ kind, length_ft, gap_ft, at, path })) },
  ],
  "the CLI must return exactly what a direct sharedRuns call returns");
assert.equal(out.results[0].runs[0].kind, "butt");
assert.equal(out.results[1].runs[0].kind, "wall");

// bad input → stderr + exit 1, never a half-written stdout
let failed = false;
try {
  execFileSync(process.execPath, [CLI, "shared-runs"], { input: "not json", encoding: "utf8", stdio: ["pipe", "pipe", "pipe"] });
} catch (e) { failed = true; assert.equal(e.status, 1); }
assert.ok(failed, "unparseable stdin must exit 1");

let badMode = false;
try {
  execFileSync(process.execPath, [CLI, "flood-fill"], { input: "{}", encoding: "utf8", stdio: ["pipe", "pipe", "pipe"] });
} catch (e) { badMode = true; assert.equal(e.status, 1); }
assert.ok(badMode, "unknown mode must exit 1");

console.log("engine_cli ok — shared-runs contract, butt/wall fixture, error paths");
