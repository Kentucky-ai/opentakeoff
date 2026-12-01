// Kentucky AI tools that work even when the desktop app is closed — built from the platform's own catalogue.
//
// The platform describes its tools (GET /api/ka/v1/tools, kentuck-ai-train 845ab63): one per model in the company's
// My models (<slug>_predict / _job / _batch), the builtins (list_models, usage) and, once added, the Plan Indexer, each
// with its JSON Schema input and the route it maps to, under a content-hash version and ETag. This module fetches it
// (If-None-Match), calls a tool exactly as its entry says, and has NO per-model code: a model the company adds
// tomorrow is a tool here tomorrow, without an update.
//
// The person's own AI subscription runs the agent (we charge nothing for that LLM). Computer-vision models and the
// Plan Indexer are billed per use to the company, exactly as in the app. Every member may USE what the company added;
// only someone who can add paid features adds them (on the Marketplace) — a 402/403 says whom to ask.
//
// Credential, first that works:
//   1. a pasted Kentucky AI Marketplace key: OPENTAKEOFF_KA_KEY or KENTUCKY_AI_API_KEY;
//   2. the running app's own sign-in (POST /api/mcp/ka/forward — the token never leaves the app);
//   3. this server's own sign-in (kentucky_sign_in: the same loopback PKCE flow as the app, client "opentakeoff"),
//      kept in ~/.opentakeoff/ka-account.json (0600) and refreshed as needed.
// With none, the core tools answer how to sign in instead of failing (and no catalogue tools are listed).
import { createHash, randomBytes } from "node:crypto";
import { createServer } from "node:http";
import { mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { homeDir } from "./discovery.js";

export const DEFAULT_PLATFORM = "https://app.kentucky-ai.com";
export const CLIENT_ID = "opentakeoff";
export const SCOPES = "openid profile org marketplace api";
const ACCOUNT_FILE = "ka-account.json";
const TIMEOUT_MS = 30_000;
const CALL_MS = 180_000;
export const SIGN_IN_WAIT_MS = 5 * 60_000;

export const CATALOGUE_SCHEMA = "kentucky.tools.v1";
const SEGMENT = /^[A-Za-z0-9_.:~-]{1,200}$/;

export const SIGN_IN_HELP = "No Kentucky AI account is connected. Either (a) open the OpenTakeoff app and sign in under " +
  "Settings → Account & AI (this server then uses that sign-in), (b) call kentucky_sign_in here to sign in from your " +
  "browser, or (c) set OPENTAKEOFF_KA_KEY to a Kentucky AI Marketplace API key in this server's config. " +
  "Your own AI agent's model costs nothing extra; computer-vision models and the Plan Indexer are billed per use to your company.";

export function platformUrl(env = process.env) {
  return (env.KENTUCKY_AI_URL || DEFAULT_PLATFORM).replace(/\/+$/, "");
}
export function apiBase(env = process.env) {
  return (env.KENTUCKY_AI_API_BASE || `${platformUrl(env)}/api/ka`).replace(/\/+$/, "");
}

export const SIGN_IN_UNAVAILABLE = "Kentucky AI sign-in isn't available right now. Everything free still works.";

/** scheme://host[:port] of a URL (default ports dropped), its path dropped; "" for anything but http(s). */
export function originOf(url) {
  try {
    const u = new URL(String(url).trim());
    return /^https?:$/.test(u.protocol) && u.hostname ? `${u.protocol}//${u.host}` : "";
  } catch { return ""; }
}

/** The OAuth issuer, as the app (backend/ka_account.py oauth_issuer): KENTUCKY_AI_OAUTH_ISSUER when set, otherwise
 *  <origin of the API base>/oauth. The platform serves OAuth at the site root, not under /api/ka. */
export function oauthIssuer(env = process.env) {
  const explicit = String(env.KENTUCKY_AI_OAUTH_ISSUER || "").trim().replace(/\/+$/, "");
  if (explicit) return explicit;
  const origin = originOf(apiBase(env)) || originOf(platformUrl(env));
  return origin ? `${origin}/oauth` : "";
}

const ENDPOINT_KEYS = ["authorization_endpoint", "token_endpoint", "revocation_endpoint", "userinfo_endpoint"];

/** The endpoints of <issuer>/.well-known/openid-configuration, trusted only when its issuer is exactly the one asked
 *  for and every endpoint it names is on the issuer's origin. { doc } or { problem }. */
export async function discoverOAuth(issuer, fetchImpl = fetch, timeoutMs = 8_000) {
  let r;
  try { r = await fetchImpl(`${issuer}/.well-known/openid-configuration`, { signal: AbortSignal.timeout(timeoutMs) }); }
  catch { return { problem: "unreachable" }; }
  if (!r.ok) return { problem: `discovery answered ${r.status}` };
  const found = await r.json().catch(() => null);
  if (!found || typeof found !== "object") return { problem: "discovery is not JSON" };
  if (String(found.issuer || "").replace(/\/+$/, "") !== issuer) return { problem: `issuer mismatch: ${String(found.issuer).slice(0, 200)} is not ${issuer}` };
  const origin = originOf(issuer);
  const doc = { issuer };
  for (const key of ENDPOINT_KEYS) {
    if (found[key] == null) continue;
    if (typeof found[key] !== "string" || originOf(found[key]) !== origin) return { problem: `${key} is not on ${origin}` };
    doc[key] = found[key];
  }
  return { doc };
}

const b64url = (buf) => Buffer.from(buf).toString("base64url");

export function pkcePair() {
  const verifier = b64url(randomBytes(32));
  return { verifier, challenge: b64url(createHash("sha256").update(verifier).digest()) };
}

export class KentuckyError extends Error {
  constructor(code, message, status) { super(message); this.code = code; this.status = status; }
}

export class Kentucky {
  constructor({ env = process.env, fetchImpl = fetch, app = null, openUrl = null } = {}) {
    this.env = env;
    this.fetchImpl = fetchImpl;
    this.app = app;               // AppClient, or null
    this.openUrl = openUrl;       // optional (url) => void — tries to open the person's browser
    this.refreshing = null;
  }

  get accountPath() { return join(homeDir(this.env), ACCOUNT_FILE); }

  pastedKey() { return (this.env.OPENTAKEOFF_KA_KEY || this.env.KENTUCKY_AI_API_KEY || "").trim(); }

  async account() {
    try { return JSON.parse(await readFile(this.accountPath, "utf8")); } catch { return null; }
  }

  async saveAccount(record) {
    await mkdir(homeDir(this.env), { recursive: true, mode: 0o700 });
    await writeFile(this.accountPath, JSON.stringify(record) + "\n", { mode: 0o600 });
  }

  async appConnected() {
    if (!this.app) return false;
    try { return !!(await this.app.request("GET", "/api/mcp/ka/status", undefined, { timeoutMs: 4000 }))?.connected; }
    catch { return false; }
  }

  /** Which credential would be used now — never the credential itself. */
  async status() {
    if (this.pastedKey()) return { connected: true, via: "pasted_key" };
    if (await this.appConnected()) return { connected: true, via: "app_sign_in" };
    const acct = await this.account();
    if (acct?.refresh_token) return { connected: true, via: "mcp_sign_in", profile: acct.profile || null };
    return { connected: false, next: SIGN_IN_HELP };
  }

  /** The provider's endpoints (discovery, cached an hour), the documented paths under the issuer for any it leaves
   *  out. required: before a browser sign-in: without a trusted document throw "unavailable" rather than hand out a
   *  link that 404s. Otherwise (a token refresh) the documented paths serve when discovery fails. */
  async endpoints({ required = false } = {}) {
    const issuer = oauthIssuer(this.env);
    if (!issuer) throw new KentuckyError(required ? "unavailable" : "offline", required ? SIGN_IN_UNAVAILABLE : "Kentucky AI can't be reached right now.");
    if (this.oauth?.issuer === issuer && Date.now() - this.oauth.at < 3_600_000) return this.oauth.endpoints;
    const fallback = { authorize: `${issuer}/authorize/`, token: `${issuer}/token/` };
    const { doc, problem } = await discoverOAuth(issuer, this.fetchImpl);
    if (!doc) {
      this.oauthProblem = problem;
      if (required) throw new KentuckyError("unavailable", SIGN_IN_UNAVAILABLE);
      return fallback;
    }
    const endpoints = { authorize: doc.authorization_endpoint || fallback.authorize, token: doc.token_endpoint || fallback.token };
    this.oauth = { issuer, at: Date.now(), endpoints };
    return endpoints;
  }

  async tokenRequest(form) {
    const { token } = await this.endpoints();
    const r = await this.fetchImpl(token, {
      method: "POST", headers: { "Content-Type": "application/x-www-form-urlencoded", Accept: "application/json" },
      body: new URLSearchParams(form).toString(), signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    const body = await r.json().catch(() => ({}));
    if (!r.ok) throw new KentuckyError("refused", body.error_description || body.error || `sign-in refused (${r.status})`, r.status);
    return body;
  }

  /** A valid access token from this server's own sign-in (refreshing it; rotation saved before use), or "". */
  async ownAccessToken() {
    const acct = await this.account();
    if (!acct?.refresh_token) return "";
    if (acct.access_token && acct.expires_at && acct.expires_at - 60_000 > Date.now()) return acct.access_token;
    this.refreshing ??= (async () => {
      try {
        const body = await this.tokenRequest({ grant_type: "refresh_token", refresh_token: acct.refresh_token, client_id: CLIENT_ID });
        const next = { ...acct, access_token: body.access_token, refresh_token: body.refresh_token || acct.refresh_token,
          expires_at: Date.now() + (Number(body.expires_in) || 900) * 1000 };
        await this.saveAccount(next);
        return next.access_token;
      } catch (e) {
        if (e.status === 400 || e.status === 401) await rm(this.accountPath, { force: true });   // family killed / expired
        throw e;
      } finally {
        this.refreshing = null;
      }
    })();
    return this.refreshing;
  }

  /** Which way calls go now: { via: "pasted_key" | "mcp_sign_in", bearer } or { via: "app_sign_in" }; throws signed_out. */
  async route() {
    const key = this.pastedKey();
    if (key) return { via: "pasted_key", bearer: key };
    if (await this.appConnected()) return { via: "app_sign_in" };
    let bearer = "";
    try { bearer = await this.ownAccessToken(); } catch (e) {
      throw new KentuckyError("session_ended", `Your Kentucky AI sign-in ended (${e.message}). ${SIGN_IN_HELP}`);
    }
    if (!bearer) throw new KentuckyError("signed_out", SIGN_IN_HELP);
    return { via: "mcp_sign_in", bearer };
  }

  /** One request to the platform with a bearer: { status, etag, data }. `path` starts at the host (/api/ka/...). */
  async direct(bearer, method, path, { body, headers = {}, timeoutMs = TIMEOUT_MS } = {}) {
    let r;
    try {
      r = await this.fetchImpl(platformUrl(this.env) + path, {
        method, headers: { Authorization: `Bearer ${bearer}`, Accept: "application/json", "User-Agent": "opentakeoff-mcp",
          ...(body !== undefined ? { "Content-Type": "application/json" } : {}), ...headers },
        body: body === undefined ? undefined : JSON.stringify(body), signal: AbortSignal.timeout(timeoutMs),
      });
    } catch (e) {
      throw new KentuckyError("offline", `Kentucky AI can't be reached right now (${e.name}). Try again in a minute.`);
    }
    const etag = r.headers.get("etag");
    if (r.status === 304) return { status: 304, etag, data: null };
    const text = await r.text();
    let data;
    try { data = text ? JSON.parse(text) : null; } catch { data = { text: text.slice(0, 4000) }; }
    if (!r.ok) {
      const err = data?.error && typeof data.error === "object" ? data.error : {};
      throw await this.refusal(r.status, err.code || "", err.message || data?.detail || data?.message || `Kentucky AI answered ${r.status}`, bearer);
    }
    return { status: r.status, etag, data };
  }

  /** The company owner's name, for "Ask <owner> to add this" (GET /api/ka/app/me/, once per process). */
  async owner(bearer) {
    if (this.ownerName !== undefined) return this.ownerName;
    try {
      const r = await this.fetchImpl(platformUrl(this.env) + "/api/ka/app/me/", {
        headers: { Authorization: `Bearer ${bearer}`, Accept: "application/json" }, signal: AbortSignal.timeout(8000) });
      const me = r.ok ? await r.json() : {};
      this.ownerName = me?.company?.owner_name || me?.owner_name || "";
    } catch { this.ownerName = ""; }
    return this.ownerName;
  }

  /** A 402/403 names who can fix it: every member may use what the company added; the owner adds and pays. */
  async refusal(status, code, message, bearer) {
    if ((status === 402 || status === 403) && !["unauthorized", "insufficient_scope"].includes(code)) {
      const who = bearer ? await this.owner(bearer) : "";
      const ask = who ? `Ask ${who} to add this` : "Ask whoever manages your company's Kentucky AI account to add this";
      const fix = code === "spend_limit" ? "raise the spending limit" : "add it on the Marketplace";
      return new KentuckyError(code || (status === 402 ? "payment_required" : "forbidden"),
        `${message} ${ask} (${fix}); every member can use it once it is added.`, status);
    }
    if (status === 401 || status === 403) return new KentuckyError("signed_out", `${message} ${SIGN_IN_HELP}`, status);
    return new KentuckyError(code || "refused", message, status);
  }

  /**
   * The company's tool catalogue: { tools, version, via, changed }. Asked with If-None-Match, so an unchanged
   * catalogue is a 304; `changed` is true when the version differs from the last one seen (the first read included).
   */
  async catalogue() {
    const route = await this.route();
    const prev = this.held && this.held.via === route.via ? this.held : null;
    let status, etag, data;
    if (route.via === "app_sign_in") {
      try {
        ({ status, etag, data } = await this.app.request("GET", "/api/mcp/ka/tools", undefined,
          { full: true, headers: prev?.etag ? { "If-None-Match": prev.etag } : {} }));
      } catch (e) {
        throw new KentuckyError(e.status === 401 ? "signed_out" : e.body?.detail?.code || "refused",
          e.body?.detail?.message || e.message, e.status);
      }
    } else {
      ({ status, etag, data } = await this.direct(route.bearer, "GET", "/api/ka/v1/tools",
        { headers: prev?.etag ? { "If-None-Match": prev.etag } : {} }));
    }
    if (status === 304 && prev) return { tools: prev.tools, version: prev.version, via: route.via, changed: false };
    if (data?.schema !== CATALOGUE_SCHEMA || !Array.isArray(data?.tools)) {
      throw new KentuckyError("bad_catalogue", `Kentucky AI answered an unknown tool catalogue (${data?.schema}).`);
    }
    const tools = data.tools.filter((t) => (t.access ?? "use") === "use" && /^[a-z0-9_]{1,64}$/.test(t.name || ""));
    const changed = !this.held || this.held.version !== data.version;
    this.held = { via: route.via, etag: etag || `"${data.version}"`, version: data.version, tools };
    return { tools, version: data.version, via: route.via, changed };
  }

  /** Run one catalogue tool by name, exactly as its entry says: { via, data }. */
  async callTool(name, args) {
    const route = await this.route();
    if (route.via === "app_sign_in") {
      try {
        const r = await this.app.request("POST", "/api/mcp/ka/call", { name, arguments: args ?? {} }, { timeoutMs: CALL_MS });
        if (r?.status === "needs_confirmation") return { via: route.via, quote: r.quote };
        return { via: route.via, data: r.data };
      } catch (e) {
        const d = e.body?.detail;
        throw new KentuckyError(d?.code || "refused", d?.message || e.message, e.status);
      }
    }
    if (!this.held || this.held.via !== route.via) await this.catalogue();
    const tool = this.held.tools.find((t) => t.name === name);
    if (!tool) throw new KentuckyError("unknown_tool", `${name} is not in your company's Kentucky AI tools (list_kentucky_tools shows them).`);
    const { confirmed, ...rest } = args ?? {};
    // App closed: the owner's auto-approve setting lives in the app, so the default applies ($0: every priced call is
    // quoted first and runs only with confirmed: true after the person's yes)
    const quote = directQuote(tool);
    if (quote && confirmed !== true) return { via: route.via, quote };
    const { method, path, body } = buildRequest(tool, rest);
    const r = await this.direct(route.bearer, method, path, { body, timeoutMs: CALL_MS });
    return { via: route.via, data: r.data };
  }

  /** The browser sign-in (RFC 8252 loopback + PKCE S256), the same client as the app. Waits for the redirect. */
  async signIn({ waitMs = SIGN_IN_WAIT_MS, onUrl } = {}) {
    const { authorize } = await this.endpoints({ required: true });   // before the loopback listener: no link to a 404
    const { verifier, challenge } = pkcePair();
    const state = b64url(randomBytes(16));
    let resolveCode, rejectCode;
    const got = new Promise((res, rej) => { resolveCode = res; rejectCode = rej; });
    const srv = createServer((req, res) => {
      const u = new URL(req.url, "http://127.0.0.1");
      if (u.pathname !== "/auth/callback") { res.writeHead(404).end(); return; }
      const ok = u.searchParams.get("state") === state && u.searchParams.get("code");
      res.writeHead(ok ? 200 : 400, { "Content-Type": "text/html; charset=utf-8" })
        .end(ok ? "<p>Signed in to Kentucky AI. You can close this tab and go back to your AI agent.</p>"
          : "<p>Sign-in did not complete. Go back to your AI agent and try again.</p>");
      if (ok) resolveCode(u.searchParams.get("code"));
      else rejectCode(new KentuckyError("refused", u.searchParams.get("error_description") || u.searchParams.get("error") || "sign-in refused"));
    });
    await new Promise((res) => srv.listen(0, "127.0.0.1", res));
    const redirect = `http://127.0.0.1:${srv.address().port}/auth/callback`;
    const url = `${authorize}?${new URLSearchParams({ response_type: "code", client_id: CLIENT_ID, redirect_uri: redirect,
      scope: SCOPES, state, code_challenge: challenge, code_challenge_method: "S256" })}`;
    onUrl?.(url);
    try { this.openUrl?.(url); } catch { /* the person opens the link themselves */ }
    const timer = setTimeout(() => rejectCode(new KentuckyError("timeout", "No sign-in came back within the wait. Call kentucky_sign_in again.")), waitMs);
    try {
      const code = await got;
      const body = await this.tokenRequest({ grant_type: "authorization_code", code, redirect_uri: redirect,
        client_id: CLIENT_ID, code_verifier: verifier });
      const record = { access_token: body.access_token, refresh_token: body.refresh_token,
        expires_at: Date.now() + (Number(body.expires_in) || 900) * 1000, signed_in_at: new Date().toISOString() };
      await this.saveAccount(record);
      try {
        const { data: me } = await this.direct(record.access_token, "GET", "/api/ka/app/me/");
        record.profile = { name: me?.user?.name || me?.name || "", company: me?.company?.name || "",
          can_add_paid: !!me?.company?.can_add_paid, owner_name: me?.company?.owner_name || me?.owner_name || "" };
        await this.saveAccount(record);
      } catch { /* the sign-in stands without a profile */ }
      return { signed_in: true, url, profile: record.profile || null };
    } finally {
      clearTimeout(timer);
      srv.close();
    }
  }

  async signOut() {
    await rm(this.accountPath, { force: true });
    return { signed_out: true, note: "This server's own sign-in was removed. A pasted key or the app's sign-in are unchanged." };
  }
}


/** (method, path with query, json body) exactly as a catalogue entry describes the call (http.body json|query|none). */
export function buildRequest(tool, args) {
  const http = tool.http || {};
  const method = String(http.method || "GET").toUpperCase();
  let path = String(http.path || "");
  if (!["GET", "POST"].includes(method) || !path.startsWith("/api/ka/")) {
    throw new KentuckyError("bad_tool", `${tool.name}: the catalogue entry has no callable route`);
  }
  const rest = { ...args };
  for (const p of http.path_params || []) {
    const v = rest[p];
    delete rest[p];
    if (v === undefined || v === null || !SEGMENT.test(String(v))) throw new KentuckyError("bad_argument", `${tool.name}: ${p} is required (letters, digits, - _ . : ~)`);
    path = path.replace(`{${p}}`, encodeURIComponent(String(v)));
  }
  if (path.includes("{")) throw new KentuckyError("bad_tool", `${tool.name}: the route has a parameter the catalogue does not name`);
  const kind = http.body || (method === "POST" ? "json" : "query");
  if (kind === "json") return { method, path, body: rest };
  if (kind === "query") {
    const q = new URLSearchParams(Object.entries(rest).filter(([, v]) => v !== undefined)
      .map(([k, v]) => [k, typeof v === "object" ? JSON.stringify(v) : String(v)]));
    return { method, path: q.size ? `${path}?${q}` : path, body: undefined };
  }
  return { method, path, body: undefined };
}

/** The quote for a priced tool when the app (and its owner setting) is not reachable: the $0 default. */
export function directQuote(tool) {
  const usd = Number(tool?.model?.price_per_call_usd);
  if (!(usd > 0)) return null;
  const name = tool.title || tool.model?.name || tool.name;
  const price = usd < 1 ? `${+(usd * 100).toFixed(4)}¢ per call` : `$${usd.toFixed(2)} per call`;
  return { model: name, price, units: 1, estimate_usd: usd, auto_approve_usd_per_call: 0,
    message: `Running ${name} costs ${price}, billed to your company. The OpenTakeoff app is not open, so its owner's ` +
      "auto-approve setting cannot be read and every priced call is confirmed first. Ask the person to confirm; if they " +
      "agree, call this tool again with the same arguments and confirmed: true. Do not retry without their yes." };
}
