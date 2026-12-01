// Smoke test for the opentakeoff-mcp server bundled with the desktop app: an MCP client starts the bundled copy
// over stdio, initializes and lists its tools. Run it with the bundled Node and no network, e.g.
//   unshare -rn desktop/build/resources/node/bin/node desktop/scripts/smoke-mcp-bundle.mjs desktop/build/resources
// (desktop/scripts/smoke-mcp-bundle.sh does exactly that). It uses the MCP SDK inside the bundle, so nothing is
// downloaded. With the app closed the server lists the tools from its shipped catalog snapshot.
import { pathToFileURL } from "node:url";
import { existsSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

// --live: keep the real home folder, so the server finds the running app through ~/.opentakeoff/mcp.json, and ask
// it for connection_status (needs the app running; no network sandbox, the app is on loopback).
const live = process.argv.includes("--live");
const resources = resolve(process.argv.slice(2).find((a) => !a.startsWith("--")) || "desktop/build/resources");
const bundle = join(resources, "mcp-server");
const entry = join(bundle, "index.js");
if (!existsSync(entry)) {
  console.error(`no bundled MCP server at ${entry}`);
  process.exit(2);
}
const sdk = (p) => pathToFileURL(join(bundle, "node_modules/@modelcontextprotocol/sdk/dist/esm", p)).href;
const { Client } = await import(sdk("client/index.js"));
const { StdioClientTransport } = await import(sdk("client/stdio.js"));

const home = mkdtempSync(join(tmpdir(), "otp-mcp-smoke-"));
const transport = new StdioClientTransport({
  command: process.execPath,                  // the bundled Node when run as documented
  args: [entry],
  env: { PATH: process.env.PATH || "", HOME: live ? (process.env.HOME || home) : home, OPENTAKEOFF_NO_BROWSER: "1" },
  stderr: "pipe",
});
let stderr = "";
transport.stderr?.on("data", (d) => { stderr += d; });
const client = new Client({ name: "otp-desktop-smoke", version: "1.0.0" });
const failures = [];
const check = (ok, what) => { console.log(`${ok ? "ok  " : "FAIL"} ${what}`); if (!ok) failures.push(what); };

const timer = setTimeout(() => { console.error("timed out\n" + stderr); process.exit(1); }, 60_000);
try {
  await client.connect(transport);
  const info = client.getServerVersion();
  check(info?.name?.includes("opentakeoff"), `initialize: server ${info?.name} ${info?.version}`);
  const { tools } = await client.listTools();
  check(tools.length > 0, `tools/list: ${tools.length} tools (${tools.slice(0, 5).map((t) => t.name).join(", ")}, …)`);
  check(tools.every((t) => t.name && t.inputSchema), "every tool has a name and an input schema");
  if (live) {
    const status = await client.callTool({ name: "connection_status", arguments: {} });
    const text = (status.content || []).map((c) => c.text || "").join(" ");
    check(!status.isError && /127\.0\.0\.1|connected/i.test(text), `connection_status: ${text.replace(/\s+/g, " ").slice(0, 240)}`);
  }
} catch (e) {
  check(false, `MCP session: ${e.message}`);
} finally {
  clearTimeout(timer);
  await client.close().catch(() => {});
}
if (failures.length) {
  console.error(stderr.slice(-2000));
  process.exit(1);
}
console.log("bundled MCP server smoke passed");
