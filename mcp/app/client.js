// The one seam to the local OpenTakeoff app: find it, authenticate with the per-install agent token, call
// /api/mcp/*. A refused connection re-runs discovery once (the app restarted on another port), so a person
// never has to restart their agent after restarting the app.
import { randomUUID } from "node:crypto";
import { discover } from "./discovery.js";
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

const timedOut = (e) => e && (e.name === "TimeoutError" || e.name === "AbortError");

export class AppClient {
  constructor({ env = process.env, fetchImpl = fetch, sessionId = randomUUID() } = {}) {
    this.env = env;
    this.fetchImpl = fetchImpl;
    this.sessionId = sessionId;
    this.found = null;
    this.finding = null;
  }

  async locate(force = false) {
    if (this.found?.url && !force) return this.found;
    this.finding ??= discover({ env: this.env, fetchImpl: this.fetchImpl }).finally(() => { this.finding = null; });
    this.found = await this.finding;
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
    retried = false, reminted = false } = {}) {
    let f = await this.locate();
    // no app or no token last time: look again (the person may have opened the app or clicked Connect since)
    if (!f.url || !f.token) f = await this.locate(true);
    if (!f.url) throw new AppUnavailable(`The OpenTakeoff app isn't running here (${f.reason}). ${OPEN_APP}`);
    if (!f.token) throw new NotConnected(`No agent token for this install yet. ${OPEN_APP}`);
    // the connector names itself: the app only answers Marketplace-approved connectors (backend/connectors.py)
    const headers = { ...extra, "X-Spline-Agent-Token": f.token, "X-OTP-MCP-Session": this.sessionId, "X-OTP-Connector": CONNECTOR, Accept: "application/json" };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    let res;
    try {
      res = await this.fetchImpl(f.url + path, {
        method, headers, body: form ?? (body === undefined ? undefined : JSON.stringify(body)), signal: AbortSignal.timeout(timeoutMs),
      });
    } catch (e) {
      if (timedOut(e)) {
        throw new Error(method === "GET" ? "The OpenTakeoff app did not answer in time — retry the read."
          : "The OpenTakeoff app did not answer in time; the change may have been made. Read the current state before retrying.");
      }
      if (!retried) {
        await this.locate(true);           // restarted on another port?
        return this.request(method, path, body, { timeoutMs, raw, form, full, headers: extra, retried: true });
      }
      throw new AppUnavailable(`The OpenTakeoff app stopped answering at ${f.url}. ${OPEN_APP}`);
    }
    if (res.status === 401) {
      if (!retried) {                       // a token re-minted in Settings since this process read it
        await this.locate(true);
        return this.request(method, path, body, { timeoutMs, raw, form, full, headers: extra, retried: true });
      }
      if (!reminted && await this.remintLocal(f)) {
        return this.request(method, path, body, { timeoutMs, raw, form, full, headers: extra, retried: true, reminted: true });
      }
      throw new NotConnected(`The app at ${f.url} refused this install's agent token (disconnected or replaced). ${OPEN_APP}`);
    }
    if (full && res.status === 304) return { status: 304, etag: res.headers.get("etag"), data: null };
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

  /**
   * Review 2026-12-03: after an app restart the discovery file held a token the app rejected, and only a signed-in
   * person clicking Connect fixed it. When the app is the LOCAL app on this computer (it says local in /api/mcp/hello and
   * answers on loopback) and a token was there but is refused, ask the app for a new one as the local seat: POST
   * /api/mcp/connect with this computer's local seat token (OTP_LOCAL_TOKEN, when the app was started with one). The app
   * itself decides: it answers only loopback callers holding the local seat, and writes the new token to its 0600
   * discovery file. Never when the token came from OPENTAKEOFF_AGENT_TOKEN (the person chose that token) or when no
   * token was ever there (nobody connected this install). Once per refused token.
   */
  async remintLocal(f) {
    if (this.remintTried === f?.token || !f?.url || !f.token || !f.hello?.local) return false;
    if ((this.env.OPENTAKEOFF_AGENT_TOKEN || this.env.SPLINE_AGENT_TOKEN || "").trim()) return false;
    let host;
    try { host = new URL(f.url).hostname; } catch { return false; }
    if (!["127.0.0.1", "localhost", "[::1]", "::1"].includes(host)) return false;
    this.remintTried = f.token;
    const local = (this.env.OTP_LOCAL_TOKEN || "").trim();
    try {
      const r = await this.fetchImpl(`${f.url}/api/mcp/connect`, {
        method: "POST", signal: AbortSignal.timeout(API_TIMEOUT_MS),
        headers: { Accept: "application/json", "X-OTP-Connector": CONNECTOR, ...(local ? { "X-OTP-Local-Token": local } : {}) },
      });
      if (!r.ok) return false;
      const got = await r.json();
      if (typeof got?.token !== "string" || !got.token) return false;
      this.found = { ...f, token: got.token };
      return true;
    } catch {
      return false;
    }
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
