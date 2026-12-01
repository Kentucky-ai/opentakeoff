// Shared fixtures for the unit tests: a temp OPENTAKEOFF_HOME, a scripted app client, and an in-memory MCP pair.
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { InMemoryTransport } from "@modelcontextprotocol/sdk/inMemory.js";
import { buildServer } from "../../app/server.js";
import { snapshot } from "../../app/catalog.js";

export const tempHome = () => mkdtempSync(join(tmpdir(), "otp-mcp-unit-"));

/** A stand-in for AppClient: tools() answers the snapshot, runTool() answers from `answers[name]` (fn or value). */
export function fakeApp({ answers = {}, tools = snapshot().tools, kaConnected = false, downloads = {}, down = false } = {}) {
  // answers.__ka(method, path, body, opts): the app's /api/mcp/ka/tools and /api/mcp/ka/call
  const calls = [];
  return {
    calls,
    async status() { return { app_found: !down, connected: !down, acting_for: "Fictional Estimator" }; },
    async tools() { if (down) throw new Error("The OpenTakeoff app isn't running here"); return { tools }; },
    async runTool(name, projectId, args) {
      calls.push({ name, projectId, args });
      if (down) throw new Error("The OpenTakeoff app isn't running here");
      const a = answers[name];
      return typeof a === "function" ? a(args, projectId) : (a ?? { is_error: false, json: { ok: true, tool: name } });
    },
    async request(method, path, body) {
      calls.push({ method, path, body });
      if (path === "/api/mcp/ka/status") return { connected: kaConnected };
      if (path.startsWith("/api/mcp/ka/") && answers.__ka) return answers.__ka(method, path, body, arguments[3] || {});
      throw new Error(`unexpected request ${method} ${path}`);
    },
    async download(path) { calls.push({ download: path }); return downloads[path] ?? Buffer.from("PK\u0003\u0004fictional"); },
  };
}

export async function connect(opts = {}) {
  const home = opts.home ?? tempHome();
  const env = { OPENTAKEOFF_HOME: home, ...(opts.env || {}) };
  const server = buildServer({ env, client: opts.client ?? fakeApp(), staged: opts.staged ?? true, kentucky: opts.kentucky,
    fetchImpl: opts.fetchImpl, kaPollS: opts.kaPollS ?? 0 });
  const [a, b] = InMemoryTransport.createLinkedPair();
  const client = new Client({ name: "unit", version: "0" });
  const changed = [];
  client.setNotificationHandler?.((await import("@modelcontextprotocol/sdk/types.js")).ToolListChangedNotificationSchema,
    () => { changed.push(Date.now()); });
  await server.connect(a);
  await client.connect(b);
  const call = async (name, args = {}) => {
    const r = await client.callTool({ name, arguments: args });
    const text = (r.content || []).filter((c) => c.type === "text").map((c) => c.text).join("\n");
    let data;
    try { data = JSON.parse(text); } catch { data = text; }
    return { ...r, text, data };
  };
  return { server, client, call, home, env, changed };
}
