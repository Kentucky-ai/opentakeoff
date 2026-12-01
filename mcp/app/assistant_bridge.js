// The Assistant window bridge of the open-source OpenTakeoff MCP server (Kentucky-ai/opentakeoff mcp/src/assistantBridge.ts @
// 2950ae40, AGPL-3.0), compiled to JavaScript unchanged: assistant_open / assistant_listen / assistant_say (oscompat.js).
// It lets the person talk to their own AI from the OpenTakeoff canvas window over a private link on 127.0.0.1.
import { createServer } from "node:http";
import { randomBytes } from "node:crypto";
const ASSISTANT_APP_URL = "https://opentakeoff.kentucky-ai.com/";
const PORTS = [47615, 47616, 47617, 47618, 47619];
const IDLE_SLEEP_MS = 10 * 60 * 1e3;
const LISTEN_DEFAULT_S = 45;
const LISTEN_MAX_S = 240;
const MAX_TEXT = 2e4;
const DEFAULT_ORIGINS = ["https://opentakeoff.kentucky-ai.com"];
function originAllowed(origin, extra = []) {
  if (!origin) return false;
  if (DEFAULT_ORIGINS.includes(origin) || extra.includes(origin)) return true;
  return /^https?:\/\/(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$/.test(origin) || /^https:\/\/deploy-preview-\d+--opentakeoff\.netlify\.app$/.test(origin);
}
class AssistantBridge {
  constructor(client, extraOrigins = (process.env.OPENTAKEOFF_ASSISTANT_ORIGINS || "").split(",").map((s) => s.trim()).filter(Boolean)) {
    this.client = client;
    this.extraOrigins = extraOrigins;
  }
  server = null;
  port = 0;
  code = "";
  token = "";
  paired = false;
  state = "paused";
  inbox = [];
  waiter = null;
  clients = /* @__PURE__ */ new Set();
  history = [];
  lastUserAt = Date.now();
  seq = 0;
  get active() {
    return !!this.server;
  }
  /** Start (or restart pairing on) the local server. Returns where the window should connect. */
  async open() {
    if (!this.server) await this.listen();
    if (!this.paired) {
      this.code = randomCode();
      this.token = randomBytes(18).toString("base64url");
    }
    this.lastUserAt = Date.now();
    this.setState("listening");
    return { port: this.port, code: this.code, link: `${ASSISTANT_APP_URL}#assistant=${this.port}.${this.code}`, powered_by: this.client(), already_paired: this.paired };
  }
  listen() {
    return new Promise((resolve, reject) => {
      const tryPort = (i) => {
        if (i >= PORTS.length) {
          reject(new Error(`ports ${PORTS[0]}\u2013${PORTS.at(-1)} on 127.0.0.1 are all in use \u2014 close another OpenTakeoff assistant and retry`));
          return;
        }
        const srv = createServer((req, res) => this.handle(req, res));
        srv.once("error", () => tryPort(i + 1));
        srv.listen(PORTS[i], "127.0.0.1", () => {
          this.server = srv;
          this.port = PORTS[i];
          srv.unref();
          resolve();
        });
      };
      tryPort(0);
    });
  }
  close() {
    for (const c of this.clients) c.end();
    this.clients.clear();
    this.server?.close();
    this.server = null;
    this.paired = false;
    if (this.waiter) {
      clearTimeout(this.waiter.timer);
      this.waiter.resolve(null);
      this.waiter = null;
    }
  }
  /** Wait for the person's next message. null = nothing yet (timeout); "sleep" when idle too long. */
  async waitForMessage(waitS, onTick) {
    if (!this.active) throw new Error("the Assistant window is not open \u2014 call assistant_open first");
    const idle = () => Math.round((Date.now() - this.lastUserAt) / 1e3);
    if (this.inbox.length) return this.deliver();
    if (Date.now() - this.lastUserAt >= IDLE_SLEEP_MS) {
      this.setState("paused");
      return { status: "sleep", message: null, idle_s: idle() };
    }
    this.setState("listening");
    const ms = Math.max(1, Math.min(LISTEN_MAX_S, waitS)) * 1e3;
    const started = Date.now();
    const tick = onTick ? setInterval(() => onTick(Math.round((Date.now() - started) / 1e3)), 1e4) : null;
    const got = await new Promise((resolve) => {
      if (this.waiter) {
        clearTimeout(this.waiter.timer);
        this.waiter.resolve(null);
      }
      this.waiter = { resolve, timer: setTimeout(() => {
        this.waiter = null;
        resolve(null);
      }, ms) };
    });
    if (tick) clearInterval(tick);
    if (got !== null) return this.deliver();
    if (Date.now() - this.lastUserAt >= IDLE_SLEEP_MS) {
      this.setState("paused");
      return { status: "sleep", message: null, idle_s: idle() };
    }
    return { status: "timeout", message: null, idle_s: idle() };
  }
  deliver() {
    const message = this.inbox.splice(0).join("\n\n");
    this.setState("working");
    return { status: "message", message, idle_s: 0 };
  }
  say(text) {
    if (!this.active) throw new Error("the Assistant window is not open \u2014 call assistant_open first");
    const t = String(text).slice(0, MAX_TEXT);
    this.push({ type: "say", id: this.id(), text: t, at: Date.now() });
    return { delivered_to: this.clients.size };
  }
  /** Mirror a tool call into the window (and keep the star pulsing while the agent works). */
  activity(tool, ok, ms) {
    if (!this.active || !this.paired) return;
    if (this.state !== "working") this.setState("working");
    this.push({ type: "activity", id: this.id(), tool, ok, ms: Math.round(ms), at: Date.now() });
  }
  setState(state) {
    if (this.state === state) return;
    this.state = state;
    this.broadcast({ type: "state", state });
  }
  id() {
    this.seq += 1;
    return `e${this.seq}`;
  }
  push(ev) {
    this.history.push(ev);
    if (this.history.length > 400) this.history.splice(0, this.history.length - 400);
    this.broadcast(ev);
  }
  broadcast(ev) {
    const line = `data: ${JSON.stringify(ev)}

`;
    for (const c of this.clients) c.write(line);
  }
  // ── HTTP ────────────────────────────────────────────────────────────────
  cors(req, res) {
    const origin = req.headers.origin;
    if (!originAllowed(origin, this.extraOrigins)) {
      res.writeHead(403).end();
      return false;
    }
    res.setHeader("Access-Control-Allow-Origin", origin);
    res.setHeader("Vary", "Origin");
    res.setHeader("Access-Control-Allow-Headers", "content-type, authorization");
    res.setHeader("Access-Control-Allow-Methods", "GET, POST, OPTIONS");
    if (req.headers["access-control-request-private-network"]) res.setHeader("Access-Control-Allow-Private-Network", "true");
    return true;
  }
  handle(req, res) {
    if (!this.cors(req, res)) return;
    if (req.method === "OPTIONS") {
      res.writeHead(204).end();
      return;
    }
    const url = new URL(req.url || "/", "http://127.0.0.1");
    const authed = () => {
      const bearer = (req.headers.authorization || "").replace(/^Bearer\s+/i, "") || url.searchParams.get("token") || "";
      return !!this.token && bearer === this.token;
    };
    const json = (code, body) => {
      res.writeHead(code, { "content-type": "application/json" }).end(JSON.stringify(body));
    };
    if (url.pathname === "/pair" && req.method === "POST") {
      return readBody(req).then((raw) => {
        let code = "";
        try {
          code = String(JSON.parse(raw).code || "").trim().toUpperCase();
        } catch {
        }
        if (!this.code || code !== this.code) {
          json(401, { error: "That code doesn't match \u2014 ask your AI for a fresh one (assistant_open)." });
          return;
        }
        this.paired = true;
        this.code = "";
        json(200, { token: this.token, powered_by: this.client(), state: this.state });
      });
    }
    if (url.pathname === "/events" && req.method === "GET") {
      if (!authed()) {
        json(401, { error: "not paired" });
        return;
      }
      res.writeHead(200, { "content-type": "text/event-stream", "cache-control": "no-cache", connection: "keep-alive" });
      res.write(`data: ${JSON.stringify({ type: "hello", powered_by: this.client(), state: this.state })}

`);
      for (const ev of this.history) res.write(`data: ${JSON.stringify(ev)}

`);
      this.clients.add(res);
      const ping = setInterval(() => res.write(": ping\n\n"), 2e4);
      req.on("close", () => {
        clearInterval(ping);
        this.clients.delete(res);
      });
      return;
    }
    if (url.pathname === "/send" && req.method === "POST") {
      if (!authed()) {
        json(401, { error: "not paired" });
        return;
      }
      return readBody(req).then((raw) => {
        let text = "";
        try {
          text = String(JSON.parse(raw).text || "").trim().slice(0, MAX_TEXT);
        } catch {
        }
        if (!text) {
          json(400, { error: "empty message" });
          return;
        }
        const ev = { type: "user", id: this.id(), text, at: Date.now() };
        this.push(ev);
        this.lastUserAt = Date.now();
        this.inbox.push(text);
        if (this.waiter) {
          clearTimeout(this.waiter.timer);
          const w = this.waiter;
          this.waiter = null;
          w.resolve(text);
        }
        json(200, { ok: true, id: ev.id, listening: this.state !== "paused" });
      });
    }
    json(404, { error: "not found" });
  }
}
function randomCode() {
  const A = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
  const b = randomBytes(6);
  return [...b].map((x) => A[x % A.length]).join("");
}
function readBody(req) {
  return new Promise((resolve) => {
    let raw = "";
    req.setEncoding("utf8");
    req.on("data", (c) => {
      raw += c;
      if (raw.length > MAX_TEXT * 2) req.destroy();
    });
    req.on("end", () => resolve(raw));
    req.on("error", () => resolve(""));
  });
}
export {
  ASSISTANT_APP_URL,
  AssistantBridge,
  IDLE_SLEEP_MS,
  LISTEN_DEFAULT_S,
  LISTEN_MAX_S,
  PORTS,
  originAllowed
};
