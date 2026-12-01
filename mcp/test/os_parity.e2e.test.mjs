// OS parity on a FREE account, live: every tool of the open-source OpenTakeoff MCP server (app/os_tools.json), called
// with the open-source arguments on the open-source demo plans (os_parity/steps.mjs), against this app's MCP server and
// the local app signed in to a Kentucky AI account with no Plan Indexer (os_parity/free_app.mjs). Fails when a tool is
// missing from tools/list, or refuses where the open-source server answered (os_parity/os_baseline.json, recorded from
// Kentucky-ai/opentakeoff by scripts/os_parity.mjs), or answers that it is a paid feature. docs/MCP_PARITY.md is the table.
import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { ROOT, pythonBin } from "./harness.mjs";
import { runAppSide } from "./os_parity/app_side.mjs";
import { OS_NAMES, GATED_TOOLS, GATE_MESSAGE } from "../app/oscompat.js";

const ready = spawnSync(pythonBin(), ["-c", "import fastapi, uvicorn, pypdfium2"], { cwd: join(ROOT, "backend") }).status === 0;
const skip = ready ? false : `backend Python packages not importable with ${pythonBin()} (set OTP_PYTHON)`;
const baseline = JSON.parse(readFileSync(new URL("./os_parity/os_baseline.json", import.meta.url), "utf8"));

test("every open-source MCP tool works on a free account the way it does on the open-source server", { skip, timeout: 1_800_000 }, async () => {
  const { tools, results } = await runAppSide();
  const listed = new Set(tools.map((t) => t.name));
  for (const g of GATED_TOOLS) assert.ok(!listed.has(g), `${g} is gated off the agent surface, as on the open-source server`);
  const missing = OS_NAMES.filter((n) => !GATED_TOOLS.includes(n) && !listed.has(n));
  assert.deepEqual(missing, [], `open-source tools missing: ${missing.join(", ")}`);
  assert.equal(results.length, baseline.results.length, "the steps and the recorded open-source run differ: refresh os_baseline.json (scripts/os_parity.mjs)");
  const gaps = [];
  const tested = new Set();
  results.forEach((r, i) => {
    const os = baseline.results[i];
    assert.equal(r.tool, os.tool, `step ${i}: ${r.tool} vs recorded ${os.tool}`);
    tested.add(r.tool);
    if (GATED_TOOLS.includes(r.tool)) {   // the open-source baseline was recorded with its gate lifted; here the call is refused, with the tools that work
      if (!(r.isError && r.text === GATE_MESSAGE)) gaps.push(`${r.tool} should be refused with the gate message, got: ${r.text.slice(0, 200)}`);
      return;
    }
    if (r.isError && /paid_feature_locked|Plan Indexer|Marketplace|402|Unknown tool|no mapping/i.test(r.text)) gaps.push(`${r.tool}: ${r.text.slice(0, 200)}`);
    else if (r.isError && !os.isError) gaps.push(`${r.tool} refused where the open-source server answered: ${r.text.slice(0, 200)}`);
  });
  assert.deepEqual(gaps, [], `free-account gaps:\n${gaps.join("\n")}`);
  const untested = OS_NAMES.filter((n) => !tested.has(n));
  assert.deepEqual(untested, [], `open-source tools the parity script never calls: ${untested.join(", ")}`);
});
