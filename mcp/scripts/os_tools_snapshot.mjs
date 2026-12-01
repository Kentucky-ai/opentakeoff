#!/usr/bin/env node
// Pin the open-source OpenTakeoff MCP server's tool list (Kentucky-ai/opentakeoff, mcp/) into app/os_tools.json: every
// tool a person can call there — the default build, the One-Click verbs and every trade suite's tools — with its
// input schema. app/oscompat.js serves each one with these inputs; test/unit/os_parity.test.mjs fails when one is
// missing. Run from a checkout of the open-source repo with its mcp/ and web/ packages installed:
//
//   node --import <os>/mcp/node_modules/tsx/dist/esm/index.mjs scripts/os_tools_snapshot.mjs <os checkout> [rev]
import { writeFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const [os, rev = "unknown"] = process.argv.slice(2);
if (!os) { console.error("usage: os_tools_snapshot.mjs <open-source checkout> [rev]"); process.exit(2); }
const mod = (p) => import(pathToFileURL(join(os, "mcp", p)).href);
const { Client } = await mod("node_modules/@modelcontextprotocol/sdk/dist/esm/client/index.js");
const { InMemoryTransport } = await mod("node_modules/@modelcontextprotocol/sdk/dist/esm/inMemory.js");
const { buildServer } = await mod("server.ts");
const { Session } = await mod("src/session.ts");
const server = buildServer(new Session(), { oneClick: true, stagedTools: false, suites: "all" });
const client = new Client({ name: "os-tools-snapshot", version: "1" });
const [ct, st] = InMemoryTransport.createLinkedPair();
await server.connect(st);
await client.connect(ct);
const { tools } = await client.listTools();
const out = { source: `Kentucky-ai/opentakeoff@${rev} mcp/ (default build + One-Click + every trade suite)`,
  tools: tools.map((t) => ({ name: t.name, description: t.description, inputSchema: t.inputSchema })).sort((a, b) => a.name.localeCompare(b.name)) };
writeFileSync(new URL("../app/os_tools.json", import.meta.url), JSON.stringify(out, null, 1) + "\n");
console.log(`app/os_tools.json: ${out.tools.length} tools from ${out.source}`);
process.exit(0);
