// Where the OpenTakeoff app is, and the agent token it minted for this install.
//
// Order (first that answers wins):
//   1. OPENTAKEOFF_URL (legacy SPLINE_URL) — an app or server named outright;
//   2. the discovery file the app writes when it starts and when a person clicks Connect in Settings
//      (~/.opentakeoff/mcp.json, or $OPENTAKEOFF_HOME/mcp.json): its url, checked with GET /api/mcp/hello;
//   3. the app's usual local ports, each checked the same way.
// The token is never logged and never put in a tool result.
import { open } from "node:fs/promises";
import { constants } from "node:fs";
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
  let file;
  try {
    file = await open(discoveryPath(env), constants.O_RDONLY | (constants.O_NOFOLLOW || 0) | constants.O_NONBLOCK);
    const stat = await file.stat();
    if (!stat.isFile() || (process.platform !== "win32" && (stat.uid !== process.getuid() || (stat.mode & 0o077)))) return {};
    const data = JSON.parse(await file.readFile("utf8"));
    return data && typeof data === "object" ? data : {};
  } catch {
    return {};
  } finally {
    await file?.close();
  }
}

/** GET /api/mcp/hello → the hello body when an OpenTakeoff app answers at `url`, else null. */
export async function probe(url, fetchImpl = fetch, timeoutMs = PROBE_TIMEOUT_MS) {
  try {
    const r = await fetchImpl(`${url.replace(/\/+$/, "")}/api/mcp/hello`, { signal: AbortSignal.timeout(timeoutMs), redirect: "error" });
    if (!r.ok) return null;
    const body = await r.json();
    return body?.app === "opentakeoff" && Number(body.mcp_api) >= 1 ? body : null;
  } catch {
    return null;
  }
}

function localOrigin(url) {
  try {
    const parsed = new URL(url);
    return parsed.protocol === "http:" && ["127.0.0.1", "localhost", "[::1]"].includes(parsed.hostname)
      && !parsed.username && !parsed.password && parsed.origin === url;
  } catch { return false; }
}

// The app writes the port and TLS certificate together, independently of anything a listener says in hello.
function localConnection(file, url) {
  const entry = file.apps?.[url];
  const workspace = entry?.workspace;
  const tls = entry?.tls;
  if (typeof workspace !== "string" || !workspace || !Number.isInteger(tls?.port) || tls.port < 1 || tls.port > 65535 ||
      typeof tls.certificate !== "string" || !tls.certificate.startsWith("-----BEGIN CERTIFICATE-----")) return { token: "" };
  const grant = file.grants?.[workspace];
  return { token: typeof grant === "string" ? grant : "", workspace, tls };
}

/** An explicit HTTPS server uses its own configured credential and normal TLS trust. Local discovery
 * only authenticates through the TLS endpoint in the private file. Port probes carry no credentials. */
export async function discover({ env = process.env, fetchImpl = fetch, workspace } = {}) {
  const file = await readDiscovery(env);
  const explicit = (env.OPENTAKEOFF_URL || env.SPLINE_URL || "").trim().replace(/\/+$/, "");
  if (explicit) {
    if (localOrigin(explicit)) {
      const found = localConnection(file, explicit);
      if (workspace && workspace !== found.workspace) return { url: null, token: "", reason: "the connected workspace moved" };
      return { url: explicit, ...found, source: "env", hello: await probe(explicit, fetchImpl) };
    }
    try {
      const parsed = new URL(explicit);
      if (parsed.protocol === "https:" && !parsed.username && !parsed.password && !parsed.search && !parsed.hash) {
        const token = (env.OPENTAKEOFF_AGENT_TOKEN || env.SPLINE_AGENT_TOKEN || "").trim();
        return { url: explicit, token, source: "env", hello: await probe(explicit, fetchImpl) };
      }
    } catch { /* unsupported URL */ }
    return { url: null, token: "", reason: "configure an HTTPS server or connect the local app in Settings" };
  }

  const urls = workspace
    ? Object.keys(file.apps || {}).filter(url => file.apps[url]?.workspace === workspace)
    : new Set([file.url, ...DEFAULT_PORTS.map(port => `http://127.0.0.1:${port}`)]);
  for (const url of urls) {
    if (!localOrigin(url)) continue;
    const hello = await probe(url, fetchImpl);
    if (hello) return { url, ...localConnection(file, url), source: url === file.url ? "discovery_file" : "port_probe", hello };
  }
  return { url: null, token: "", reason: "no OpenTakeoff app answered on this computer" };
}
