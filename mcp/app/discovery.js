// Where the OpenTakeoff app is, and the agent token it minted for this install.
//
// Order (first that answers wins):
//   1. OPENTAKEOFF_URL (legacy SPLINE_URL) — an app or server named outright;
//   2. the discovery file the app writes when it starts and when a person clicks Connect in Settings
//      (~/.opentakeoff/mcp.json, or $OPENTAKEOFF_HOME/mcp.json): its url, checked with GET /api/mcp/hello;
//   3. the app's usual local ports, each checked the same way.
// The token: OPENTAKEOFF_AGENT_TOKEN (legacy SPLINE_AGENT_TOKEN), else the discovery file's agent_token.
// The token is never logged and never put in a tool result.
import { readFile } from "node:fs/promises";
import { homedir } from "node:os";
import { join } from "node:path";

export const DEFAULT_PORTS = [8765, 8000, 8010];
export const DISCOVERY_FILE = "mcp.json";
const PROBE_TIMEOUT_MS = 1500;

export function homeDir(env = process.env) {
  return env.OPENTAKEOFF_HOME?.trim() || join(homedir(), ".opentakeoff");
}

export function discoveryPath(env = process.env) {
  return join(homeDir(env), DISCOVERY_FILE);
}

export async function readDiscovery(env = process.env) {
  try {
    const data = JSON.parse(await readFile(discoveryPath(env), "utf8"));
    return data && typeof data === "object" ? data : {};
  } catch {
    return {};
  }
}

/** GET /api/mcp/hello → the hello body when an OpenTakeoff app answers at `url`, else null. */
export async function probe(url, fetchImpl = fetch, timeoutMs = PROBE_TIMEOUT_MS) {
  try {
    const r = await fetchImpl(`${url.replace(/\/+$/, "")}/api/mcp/hello`, { signal: AbortSignal.timeout(timeoutMs) });
    if (!r.ok) return null;
    const body = await r.json();
    return body?.app === "opentakeoff" && Number(body.mcp_api) >= 1 ? body : null;
  } catch {
    return null;
  }
}

/** The agent token the discovery file holds for the app at `url` (apps[url]); a file from before apps{} only when its
 * own url is this one. Never another app's token: two apps on one computer each keep their own (2026-11-21). */
export function tokenFor(file, url) {
  const norm = (u) => (typeof u === "string" ? u.replace(/\/+$/, "") : "");
  const apps = file && typeof file.apps === "object" && file.apps ? file.apps : null;
  if (apps && Object.keys(apps).length) {
    const hit = Object.entries(apps).find(([k]) => norm(k) === norm(url));
    return (hit && typeof hit[1]?.agent_token === "string" && hit[1].agent_token) || "";
  }
  return norm(file?.url) === norm(url) ? file?.agent_token || "" : "";
}

/**
 * Find the app. Returns { url, token, source, hello } or { url: null, token, reason }.
 * `explicit` urls are trusted without a probe only when the probe cannot be made (an older backend
 * without /api/mcp/hello still answers its tools; the call then says what went wrong).
 */
export async function discover({ env = process.env, fetchImpl = fetch } = {}) {
  const file = await readDiscovery(env);
  const envToken = (env.OPENTAKEOFF_AGENT_TOKEN || env.SPLINE_AGENT_TOKEN || "").trim();
  const token = (url) => envToken || tokenFor(file, url);
  const explicit = (env.OPENTAKEOFF_URL || env.SPLINE_URL || "").trim().replace(/\/+$/, "");
  if (explicit) {
    const hello = await probe(explicit, fetchImpl);
    return { url: explicit, token: token(explicit), source: "env", hello };
  }
  const tried = [];
  if (typeof file.url === "string" && file.url) {
    tried.push(file.url);
    const hello = await probe(file.url, fetchImpl);
    const url = file.url.replace(/\/+$/, "");
    if (hello) return { url, token: token(url), source: "discovery_file", hello };
  }
  for (const port of DEFAULT_PORTS) {
    const url = `http://127.0.0.1:${port}`;
    if (tried.includes(url)) continue;
    tried.push(url);
    const hello = await probe(url, fetchImpl);
    if (hello) return { url, token: token(url), source: "port_probe", hello };
  }
  return { url: null, token: envToken, reason: `no OpenTakeoff app answered (tried ${tried.join(", ")})` };
}
