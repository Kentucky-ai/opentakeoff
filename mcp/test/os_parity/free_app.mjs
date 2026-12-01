// A FREE account for the OS-parity checks: the local app (OTP_LOCAL=1) signed in to Kentucky AI as a fictional person
// whose company has no paid extension (no Plan Indexer, no Teams), against a fictional platform that answers the sign-in
// checks and nothing else. Nothing reaches the real platform, a model or the Plan Indexer.
import { createServer } from "node:http";
import { startLocalApp } from "../harness.mjs";

export const FREE_TOKEN = "ka_free_fictional";

export async function freePlatform() {
  const srv = createServer(async (req, res) => {
    for await (const _ of req) { /* drain */ }
    const u = new URL(req.url, "http://x");
    const send = (status, obj) => { res.writeHead(status, { "Content-Type": "application/json" }); res.end(JSON.stringify(obj)); };
    if (req.headers.authorization !== `Bearer ${FREE_TOKEN}`) return send(401, { error: { code: "unauthorized", message: "no credentials" } });
    if (u.pathname === "/api/ka/v1/models") return send(200, { data: [] });          // the company's extensions: none
    if (u.pathname === "/api/ka/v1/tools") return send(200, { schema: "kentucky.tools.v1", version: "free", company_id: "c-free", tools: [] });
    return send(404, { error: { code: "not_found", message: "not on a free account (fictional platform)" } });
  });
  await new Promise((r) => srv.listen(0, "127.0.0.1", r));
  return { url: `http://127.0.0.1:${srv.address().port}`, close: () => srv.close() };
}

/** The app as a free account sees it; resolves the harness app plus `platform`. */
export async function startFreeApp({ keep = false, env = {} } = {}) {
  const platform = await freePlatform();
  const app = await startLocalApp({ keep, env: { ...env, KENTUCKY_AI_URL: platform.url, OTP_PLAN_READING_GRANTED: "0", OTP_TEST_INDEXER_STANDIN: "" },
    kaSignIn: { token: FREE_TOKEN, profile: { name: "Pat Free", owner_name: "Pat Free", can_add_paid: false } } });
  await app.person("POST", "/api/mcp/connect");
  const stop = app.stop;
  return { ...app, platform, stop: async () => { await stop(); platform.close(); } };
}
