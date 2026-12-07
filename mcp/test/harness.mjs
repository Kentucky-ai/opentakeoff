// Test harness: a real local OpenTakeoff app (OTP_LOCAL=1, backend/local_server.py on a free port, its own temp
// workspace and OPENTAKEOFF_HOME) and the opentakeoff-mcp server over stdio against it. Shared by the stdio e2e test
// and evals/mcp-workflow-bench. Python: $OTP_PYTHON, else backend/.venv, else python3.
import { spawn, spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { createHmac, randomBytes } from "node:crypto";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StdioClientTransport } from "@modelcontextprotocol/sdk/client/stdio.js";

export const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "../..");
export const MCP_ENTRY = join(ROOT, "mcp", "index.js");

export function pythonBin() {
  if (process.env.OTP_PYTHON) return process.env.OTP_PYTHON;
  for (const p of [".venv/bin/python", "venv/bin/python", ".venv/Scripts/python.exe"]) {
    const abs = join(ROOT, "backend", p);
    if (existsSync(abs)) return abs;
  }
  return process.platform === "win32" ? "python" : "python3";
}

/** The app signed in to Kentucky AI as a fictional person, exactly as a finished sign-in leaves it: the sealed account
 * record (backend/ka_account.py) with a current access token and the /app/me/ profile. Nothing secret: the token is
 * the fake platform's. */
function signIn(env, { token, profile = {} }) {
  const code = `import json, os, time, ka_account
ka_account.token_store().save({"access_token": os.environ["E2E_KA_TOKEN"], "refresh_token": "rt-e2e-fictional",
  "access_expires_at": time.time() + 86400, "profile": json.loads(os.environ["E2E_KA_PROFILE"]), "profile_at": time.time()})`;
  const r = spawnSync(pythonBin(), ["-c", code], { cwd: join(ROOT, "backend"), encoding: "utf8",
    env: { ...env, E2E_KA_TOKEN: token, E2E_KA_PROFILE: JSON.stringify(profile) } });
  if (r.status !== 0) throw new Error(`could not sign the test app in: ${r.stderr.slice(-2000)}`);
}

/** Start the local app; resolves { url, port, home, workspace, person, stop, log }. */
export async function startLocalApp({ keep = false, env: extra = {}, kaSignIn = null } = {}) {
  const base = mkdtempSync(join(tmpdir(), "otp-mcp-"));
  const workspace = join(base, "ws");
  const home = join(base, "home");
  const localToken = randomBytes(24).toString("hex");   // the local seat's token: every call to the app as the person carries it
  const handoffKey = randomBytes(32).toString("hex");
  const env = {
    ...process.env,
    OTP_LOCAL_TOKEN: localToken,
    OTP_LOCAL: "1", SPLINE_WORKSPACE: workspace, OPENTAKEOFF_HOME: home,
    SPLINE_SESSION_SECRET: randomBytes(24).toString("hex"), OTP_SECRET_KEY: randomBytes(12).toString("hex"),
    OTP_CHAT_WARM: "0", OTP_FLOOR_AUTO: "0", OTP_TAKEOFF_WARM: "0", OTP_THUMB_PREWARM: "0", OTP_INDEX_PREWARM: "0",
    OTP_SCALE_READ_BACKGROUND: "0", OTP_RETRIEVAL_EMBED: "0", OTP_RETRIEVAL_OCR: "0", OTP_QUERY_REWRITE: "0",
    // nothing in a test reaches a real model, the floor model or Kentucky AI
    ANTHROPIC_API_KEY: "", KENTUCKY_AI_API_KEY: "", OTP_FLOOR_MODEL_URL: "", OTP_FLOOR_MODEL_KEY: "", OTP_CONTROL_URL: "",
    // reading plan content is the Plan Indexer (backend/plan_reading.py): the fictional app reads as an account that
    // has it, the grant backend/tests/conftest.py gives the reader tests
    OTP_PLAN_READING_GRANTED: "1",
    // and its page answers come from the tests' indexer stand-in (backend/tests/served_answers.py: the stand-in's
    // readers, or their recordings in the public build), never the platform
    OTP_TEST_INDEXER_STANDIN: join(ROOT, "backend", "tests", "served_answers.py"),
    ...extra,
    OTP_LOCAL_HANDOFF_KEY: handoffKey,
    OTP_DESKTOP: "0",
  };
  if (kaSignIn) signIn(env, kaSignIn);
  const child = spawn(pythonBin(), ["local_server.py", "--port", "0", "--log-level", "warning"],
    { cwd: join(ROOT, "backend"), env, stdio: ["ignore", "pipe", "pipe"] });
  let log = "";
  const port = await new Promise((res, rej) => {
    const timer = setTimeout(() => rej(new Error(`local app did not start within 120 s:\n${log.slice(-3000)}`)), 120_000);
    const onData = (d) => {
      log += d;
      const m = /OTP_LOCAL_PORT=(\d+)/.exec(log);
      if (m) { clearTimeout(timer); res(Number(m[1])); }
    };
    child.stdout.on("data", onData);
    child.stderr.on("data", (d) => { log += d; });
    child.on("exit", (code) => { clearTimeout(timer); rej(new Error(`local app exited (${code}):\n${log.slice(-3000)}`)); });
  });
  const url = `http://127.0.0.1:${port}`;
  const browserUrl = (next = "/") => {
    const issuedAt = Math.floor(Date.now() / 1000);
    const nonce = randomBytes(16).toString("hex");
    const signature = createHmac("sha256", Buffer.from(handoffKey, "hex"))
      .update(`otp-local-handoff-v1|${port}|${issuedAt}|${nonce}`).digest("hex");
    const code = `1.${issuedAt}.${nonce}.${signature}`;
    return `${url}/api/local/session?code=${code}&next=${encodeURIComponent(next)}`;
  };
  for (let i = 0; i < 240; i++) {
    try { if ((await fetch(`${url}/api/mcp/hello`)).ok) break; } catch { /* still starting */ }
    await new Promise((r) => setTimeout(r, 250));
  }
  /** A call as the local app's own person (the implicit seat): the human half of every workflow. */
  const person = async (method, path, body) => {
    const r = await fetch(url + path, { method, headers: { "X-OTP-Local-Token": localToken, ...(body === undefined ? {} : { "Content-Type": "application/json" }) },
      body: body === undefined ? undefined : JSON.stringify(body) });
    const text = await r.text();
    let data;
    try { data = text ? JSON.parse(text) : null; } catch { data = text; }
    if (!r.ok) throw new Error(`person ${method} ${path} → ${r.status}: ${text.slice(0, 500)}`);
    return data;
  };
  const stop = async () => {
    child.removeAllListeners("exit");
    child.kill("SIGTERM");
    await new Promise((r) => { child.once("exit", r); setTimeout(r, 5000); });
    if (!keep) rmSync(base, { recursive: true, force: true });
  };
  return { url, port, home, workspace, base, person, localToken, browserUrl, stop, log: () => log };
}

/** The MCP server over stdio, as an agent's client sees it. */
export async function mcpClient({ home, staged = true, env: extra = {} } = {}) {
  const stderr = [];
  const transport = new StdioClientTransport({
    command: process.execPath, args: [MCP_ENTRY], cwd: ROOT, stderr: "pipe",
    env: { ...process.env, OPENTAKEOFF_HOME: home, OPENTAKEOFF_MCP_STAGED_TOOLS: staged ? "1" : "0",
      OPENTAKEOFF_NO_BROWSER: "1", OPENTAKEOFF_URL: "", SPLINE_URL: "", OPENTAKEOFF_AGENT_TOKEN: "", SPLINE_AGENT_TOKEN: "",
      OPENTAKEOFF_KA_KEY: "", KENTUCKY_AI_API_KEY: "", ...extra },
  });
  transport.stderr?.on("data", (d) => stderr.push(String(d)));
  const client = new Client({ name: "otp-mcp-test", version: "0" });
  await client.connect(transport);
  const calls = [];
  const call = async (name, args = {}) => {
    const started = Date.now();
    const r = await client.callTool({ name, arguments: args }, undefined, { timeout: 600_000 });
    const text = (r.content || []).filter((c) => c.type === "text").map((c) => c.text).join("\n");
    let data;
    try { data = JSON.parse(text); } catch { data = text; }
    calls.push({ name, ms: Date.now() - started, isError: !!r.isError });
    return { ...r, data, text };
  };
  return { client, call, calls, stderr, close: () => client.close() };
}
