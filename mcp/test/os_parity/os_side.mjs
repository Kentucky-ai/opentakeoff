// The open-source server's side of the parity run, in-process (node --import tsx from its mcp/ folder).
// argv: <os checkout> <plans json> <out dir> <result file>
import { writeFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { steps } from "./steps.mjs";
import { runSteps } from "./run.mjs";

const [os, plansJson, out, resultFile] = process.argv.slice(2);
const mod = (p) => import(pathToFileURL(join(os, "mcp", p)).href);
const { Client } = await mod("node_modules/@modelcontextprotocol/sdk/dist/esm/client/index.js");
const { InMemoryTransport } = await mod("node_modules/@modelcontextprotocol/sdk/dist/esm/inMemory.js");
const { buildServer } = await mod("server.ts");
const { Session } = await mod("src/session.ts");
const server = buildServer(new Session(), { oneClick: true, stagedTools: false, suites: "all" });
const client = new Client({ name: "os-parity", version: "1" });
const [ct, st] = InMemoryTransport.createLinkedPair();
await server.connect(st);
await client.connect(ct);
const call = async (name, args) => {
  const r = await client.callTool({ name, arguments: args }, undefined, { timeout: 600_000 });
  const text = (r.content || []).filter((c) => c.type === "text").map((c) => c.text).join("\n");
  let data; try { data = JSON.parse(text); } catch { data = text; }
  return { isError: !!r.isError, data: r.structuredContent ?? data, text, image: (r.content || []).some((c) => c.type === "image") };
};
const tools = (await client.listTools()).tools.map((t) => ({ name: t.name, inputSchema: t.inputSchema }));
const results = await runSteps(call, steps(JSON.parse(plansJson), out), { log: (r) => console.error(`os ${r.isError ? "ERR" : "ok "} ${r.tool} ${r.isError ? r.text.slice(0, 160) : JSON.stringify(r.picked)}`) });
writeFileSync(resultFile, JSON.stringify({ tools, results }, null, 1));
process.exit(0);
