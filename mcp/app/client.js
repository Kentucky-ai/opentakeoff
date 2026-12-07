// The one seam to the local OpenTakeoff app: find it, authenticate with the per-install agent token, call
// /api/mcp/*. A refused connection re-runs discovery once (the app restarted on another port), so a person
// never has to restart their agent after restarting the app.
import { randomUUID } from "node:crypto";
import { discover } from "./discovery.js";
import { localFetch } from "./local-transport.js";
import { readFileSync } from "node:fs";
// "opentakeoff-mcp/<version>": the official connector, always approved by the app (backend/connectors.py)
const CONNECTOR = (() => {
  try { return `opentakeoff-mcp/${JSON.parse(readFileSync(new URL("../package.json", import.meta.url), "utf8")).version}`; }
  catch { return "opentakeoff-mcp"; }
})();

export const API_TIMEOUT_MS = 30_000;
export const LONG_TIMEOUT_MS = 10 * 60_000;   // a tool declares its own ceiling server-side; this only stops a hang

export const OPEN_APP = "Open the OpenTakeoff app on this computer, then in Settings → Account & AI → " +
  "\"Connect your own AI agent\" click Connect. Nothing else is needed: this server finds the app and its token itself.";

export class AppUnavailable extends Error {
  constructor(message) { super(message); this.code = "app_unavailable"; }
}
export class NotConnected extends Error {
  constructor(message) { super(message); this.code = "not_connected"; }
}

const BEFORE_REQUEST = new Set(["ECONNREFUSED", "ENOTFOUND", "EHOSTUNREACH", "ENETUNREACH",
  "ERR_TLS_CERT_ALTNAME_INVALID", "DEPTH_ZERO_SELF_SIGNED_CERT", "UNABLE_TO_VERIFY_LEAF_SIGNATURE"]);
const timedOut = (e) => e && (e.name === "TimeoutError" || e.name === "AbortError");

export class AppClient {
  constructor({ env = process.env, fetchImpl = fetch, localFetchImpl = localFetch, sessionId = randomUUID() } = {}) {
    this.env = env;
    this.fetchImpl = fetchImpl;
    this.localFetchImpl = localFetchImpl;
    this.sessionId = sessionId;
    this.found = null;
    this.finding = null;
  }

  async locate(force = false) {
    if (this.found?.url && !force) return this.found;
    this.finding ??= discover({ env: this.env, fetchImpl: this.fetchImpl, workspace: this.workspace }).finally(() => { this.finding = null; });
    this.found = await this.finding;
    if (this.found.token && this.found.workspace) this.workspace = this.found.workspace;
    return this.found;
  }

  /** What a status tool says about the connection — never the token. */
  async status() {
    const f = await this.locate(true);
    const out = { app_found: !!f.url, url: f.url, found_by: f.source || null, token_present: !!f.token };
    if (!f.url) return { ...out, connected: false, next: OPEN_APP, reason: f.reason };
    if (!f.token) return { ...out, connected: false, next: OPEN_APP };
    try {
      const who = await this.request("GET", "/api/mcp/whoami");
      return { ...out, connected: true, acting_for: who.acting_for, personal: who.personal };
    } catch (e) {
      return { ...out, connected: false, error: e.message, next: OPEN_APP };
    }
  }

  /**
   * One call to the app. `full`: answer { status, etag, data } (a 304 is { status: 304, data: null }); `headers`: extra
   * request headers (If-None-Match).
   */
  async request(method, path, body, { timeoutMs = API_TIMEOUT_MS, raw = false, form = undefined, full = false, headers: extra = {},
    retried = false } = {}) {
    let f = await this.locate();
    // no app or no token last time: look again (the person may have opened the app or clicked Connect since)
    if (!f.url || !f.token) f = await this.locate(true);
    if (!f.url) throw new AppUnavailable(`The OpenTakeoff app isn't running here (${f.reason}). ${OPEN_APP}`);
    if (!f.token) throw new NotConnected(`No agent token for this install yet. ${OPEN_APP}`);
    // the connector names itself: the app only answers Marketplace-approved connectors (backend/connectors.py)
    const headers = { ...extra, "X-Spline-Agent-Token": f.token, "X-OTP-MCP-Session": this.sessionId, "X-OTP-Connector": CONNECTOR, Accept: "application/json" };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const base = f.tls ? `https://127.0.0.1:${f.tls.port}` : f.url;
    if (!path.startsWith("/api/") || new URL(base + path).origin !== new URL(base).origin) throw new Error("Invalid app route");
    let res;
    try {
      const init = {
        method, headers, body: form ?? (body === undefined ? undefined : JSON.stringify(body)), signal: AbortSignal.timeout(timeoutMs), redirect: "manual",
      };
      res = f.tls ? await this.localFetchImpl(base + path, init, f.tls.certificate) : await this.fetchImpl(base + path, init);
    } catch (e) {
      if (timedOut(e)) {
        throw new Error(method === "GET" ? "The OpenTakeoff app did not answer in time — retry the read."
          : "The OpenTakeoff app did not answer in time; the change may have been made. Read the current state before retrying.");
      }
      if (method !== "GET" && !BEFORE_REQUEST.has(e?.code || e?.cause?.code)) {
        throw new Error("The connection ended before the app confirmed the change. Read the current state before retrying.");
      }
      if (!retried) {
        await this.locate(true);           // restarted on another port?
        return this.request(method, path, body, { timeoutMs, raw, form, full, headers: extra, retried: true });
      }
      throw new AppUnavailable(`The OpenTakeoff app stopped answering at ${f.url}. ${OPEN_APP}`);
    }
    if (res.status === 401) {
      await res.body?.cancel();
      if (!retried) {                       // a token re-minted in Settings since this process read it
        await this.locate(true);
        return this.request(method, path, body, { timeoutMs, raw, form, full, headers: extra, retried: true });
      }
      throw new NotConnected(`The app at ${f.url} refused this install's agent token (disconnected or replaced). ${OPEN_APP}`);
    }
    if (full && res.status === 304) return { status: 304, etag: res.headers.get("etag"), data: null };
    if (res.status >= 300 && res.status < 400) {
      await res.body?.cancel();
      throw new Error("The OpenTakeoff app redirected the request");
    }
    if (raw) {
      if (!res.ok) throw new Error(`${method} ${path} → ${res.status}: ${(await res.text()).slice(0, 500)}`);
      return res;
    }
    const text = await res.text();
    let data;
    try { data = text ? JSON.parse(text) : null; } catch { data = { text }; }
    if (!res.ok) {
      let detail = data?.detail ?? data;
      if (detail && typeof detail === "object") detail = detail.message || JSON.stringify(detail);
      const err = new Error(`${res.status}: ${detail}`);
      err.status = res.status;
      err.body = data;
      throw err;
    }
    return full ? { status: res.status, etag: res.headers.get("etag"), data } : data;
  }

  tools() { return this.request("GET", "/api/mcp/tools"); }

  runTool(name, projectId, args) {
    return this.request("POST", `/api/mcp/tools/${encodeURIComponent(name)}`,
      { project_id: projectId ?? null, arguments: args ?? {} }, { timeoutMs: LONG_TIMEOUT_MS });
  }

  async download(path) {
    const res = await this.request("GET", path, undefined, { raw: true, timeoutMs: LONG_TIMEOUT_MS });
    return Buffer.from(await res.arrayBuffer());
  }
}
