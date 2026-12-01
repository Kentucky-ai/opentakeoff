// The open-source server, in process (node --import tsx from its mcp/ folder), on one plan and a list of calls; prints the
// answers as JSON. argv: <os checkout> <plan.pdf> <calls json: [{tool, args}]>. Used by fixes.e2e.test.mjs (side by side).
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const [os, plan, callsJson] = process.argv.slice(2);
const mod = (p) => import(pathToFileURL(join(os, "mcp", p)).href);
const { Client } = await mod("node_modules/@modelcontextprotocol/sdk/dist/esm/client/index.js");
const { InMemoryTransport } = await mod("node_modules/@modelcontextprotocol/sdk/dist/esm/inMemory.js");
const { buildServer } = await mod("server.ts");
const { Session } = await mod("src/session.ts");
const server = buildServer(new Session(), { stagedTools: false });
const client = new Client({ name: "os-side", version: "1" });
const [ct, st] = InMemoryTransport.createLinkedPair();
await server.connect(st);
await client.connect(ct);
const call = async (name, args) => {
  const r = await client.callTool({ name, arguments: args });
  const text = (r.content || []).filter((c) => c.type === "text").map((c) => c.text).join("\n");
  let data; try { data = JSON.parse(text); } catch { data = text; }
  return { isError: !!r.isError, data, text };
};
await call("load_plan", { path: plan });
const out = [];
for (const c of JSON.parse(callsJson)) out.push({ tool: c.tool, ...(await call(c.tool, c.args || {})) });
process.stdout.write(`\n@@RESULT@@${JSON.stringify(out)}`);
process.exit(0);
