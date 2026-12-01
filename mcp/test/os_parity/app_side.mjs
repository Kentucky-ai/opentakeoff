// This app's side of the parity run: the steps against this app's MCP server and a FREE account (free_app.mjs).
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { mcpClient, ROOT } from "../harness.mjs";
import { startFreeApp } from "./free_app.mjs";
import { steps } from "./steps.mjs";
import { runSteps } from "./run.mjs";

export const PLANS = {
  plan: join(ROOT, "evals/mcp-workflow-bench/plan-set/control/sample-plan.pdf"),
  finish: join(ROOT, "backend/tests/fixtures/os/sample-finish-plan.pdf"),
};

/** Run every step on a fresh free-account app; resolves { tools, results }. */
export async function runAppSide({ log } = {}) {
  const app = await startFreeApp();
  let m;
  try {
    m = await mcpClient({ home: app.home, staged: false });
    const tools = (await m.client.listTools()).tools.map((t) => ({ name: t.name, inputSchema: t.inputSchema }));
    const out = mkdtempSync(join(tmpdir(), "otp-os-parity-"));
    const call = async (name, args) => {
      const r = await m.call(name, args);
      return { isError: !!r.isError, data: r.structuredContent ?? r.data, text: r.text, image: (r.content || []).some((c) => c.type === "image") };
    };
    // the person keeps every pencil shape (the app's review gate; the open-source session has none)
    const person = async (what, ctx) => {
      if (what !== "keep_all" || !ctx.project) return;
      const listed = await m.call("list_shapes", { project_id: ctx.project });
      const ids = (listed.data?.shapes || []).filter((x) => x.reviewed === false).map((x) => x.id);
      if (ids.length) await app.person("POST", `/api/projects/${ctx.project}/canvas/shape-review`, { op: "keep", shape_ids: ids });
    };
    const results = await runSteps(call, steps(PLANS, out), { log, person });
    return { tools, results, out };
  } finally {
    await m?.close();
    await app.stop();
  }
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const { writeFileSync } = await import("node:fs");
  const res = await runAppSide({ log: (r) => console.error(`app ${r.isError ? "ERR" : "ok "} ${r.tool} ${r.isError ? r.text.slice(0, 220) : JSON.stringify(r.picked)}`) });
  if (process.argv[2]) writeFileSync(process.argv[2], JSON.stringify(res, null, 1));
  process.exit(0);
}
