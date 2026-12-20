#!/usr/bin/env node
// One allowed action of the Activepieces QuickBooks Online / Microsoft Excel 365 piece per call (MIT, see
// THIRD-PARTY-NOTICES.md). JSON in on stdin, JSON out on stdout: {ok:true,data} or {ok:false,error}.
// Input: {action:"qb_query"|"excel_list_workbooks"|"excel_download", token, realm_id?, query?, sandbox?, workbook_id?, drive?}
// The URL is always built here, never taken from input; every request must go to an allowlisted host.
import { createRequire } from "node:module";

// The pieces' HTTP client writes NODE_TLS_REJECT_UNAUTHORIZED=0 on each request (turns TLS checks off for the whole
// process). Swallow that write BEFORE the pieces load.
const realEnv = process.env;
process.env = new Proxy(realEnv, {
  set(target, key, value) {
    if (key === "NODE_TLS_REJECT_UNAUTHORIZED") return true;
    target[key] = value;
    return true;
  },
});
delete realEnv.NODE_TLS_REJECT_UNAUTHORIZED;

export const API_HOSTS = new Set(["quickbooks.api.intuit.com", "sandbox-quickbooks.api.intuit.com", "graph.microsoft.com"]);
// Graph answers /content with a 302 to a short-lived pre-signed URL on Microsoft storage hosts; fetched WITHOUT the token.
const DOWNLOAD_SUFFIXES = [".sharepoint.com", ".1drv.com", ".microsoftpersonalcontent.com", ".onedrive.com", ".live.com"];
export const MAX_BYTES = 25 * 1024 * 1024;
const ACTIONS = new Set(["qb_query", "excel_list_workbooks", "excel_download"]);

class Refused extends Error {}
const fail = (message) => { throw new Refused(message); };

function urlOf(input) {
  if (typeof input === "string") return input;
  if (input instanceof URL) return input.href;
  return input && input.url ? String(input.url) : "";
}

const realFetch = globalThis.fetch;
globalThis.fetch = async (input, init) => {
  let u;
  try { u = new URL(urlOf(input)); } catch { fail("blocked request"); }
  if (u.protocol !== "https:" || !API_HOSTS.has(u.hostname)) fail("blocked host");
  return realFetch(input, { ...(init || {}), redirect: "manual" });
};

const require = createRequire(import.meta.url);
const text = (v, max = 4000) => (typeof v === "string" && v.length > 0 && v.length <= max ? v : "");
const pieceError = (e) => {
  if (e instanceof Refused) return e.message;
  const status = Number(e && (e.status || (e.response && e.response.status))) || 0;
  if (status === 401 || status === 403) return `the provider refused the sign-in (HTTP ${status}); connect again`;
  if (status === 429) return "the provider is rate limiting; try again in a minute";
  if (status) return `the provider answered HTTP ${status}`;
  return "the connector call failed";
};

function context(auth, propsValue, files) {
  return { auth: { type: "OAUTH2", ...auth }, propsValue, store: {}, server: {}, run: {}, project: { id: "otp", externalId: "" },
           files: files || { write: async () => "" } };
}

async function qbQuery(i) {
  const realm = text(i.realm_id, 40);
  if (!/^\d{3,30}$/.test(realm)) fail("realm_id is required");
  const query = text(i.query, 2000);
  if (!/^select\s/i.test(query)) fail("only select queries are allowed");
  const host = i.sandbox ? "sandbox-quickbooks.api.intuit.com" : "quickbooks.api.intuit.com";
  const { quickbooks } = require("@activepieces/piece-quickbooks");
  const out = await quickbooks.actions().custom_api_call.run(context(
    { access_token: i.token, props: { companyId: realm } },
    { method: "GET", url: { url: `https://${host}/v3/company/${realm}/query` },
      queryParams: { query, minorversion: "75" }, headers: { Accept: "application/json" } }));
  return out && out.body !== undefined ? out.body : out;
}

function drivePath(drive) {
  if (!drive) return "me/drive";
  const m = /^(?:(sites)\/([\w.,-]+)\/)?drives\/([\w!.-]+)$/.exec(String(drive));
  if (!m) fail("invalid drive");
  return `${m[1] ? `sites/${m[2]}/` : ""}drives/${m[3]}`;
}

async function excelList(i) {
  const { microsoftExcel } = require("@activepieces/piece-microsoft-excel-365");
  if (i.drive) {
    // a SharePoint library or another drive: same search the piece runs, through its own custom call
    const out = await microsoftExcel.actions().custom_api_call.run(context(
      { access_token: i.token, props: { cloud: "login.microsoftonline.com" } },
      { method: "GET", url: { url: `https://graph.microsoft.com/v1.0/${drivePath(i.drive)}/root/search(q='.xlsx')` },
        queryParams: { $select: "id,name,webUrl,size,lastModifiedDateTime" }, headers: {} }));
    return ((out.body && out.body.value) || []).map(({ id, name, webUrl }) => ({ id, name, webUrl }));
  }
  return microsoftExcel.actions().get_workbooks.run(context(
    { access_token: i.token, props: { cloud: "login.microsoftonline.com" } }, { storageSource: "onedrive", limit: 200 }));
}

async function excelDownload(i) {
  const id = text(i.workbook_id, 200);
  if (!/^[\w!.-]+$/.test(id)) fail("workbook_id is required");
  const { microsoftExcel } = require("@activepieces/piece-microsoft-excel-365");
  const out = await microsoftExcel.actions().custom_api_call.run(context(
    { access_token: i.token, props: { cloud: "login.microsoftonline.com" } },
    { method: "GET", url: { url: `https://graph.microsoft.com/v1.0/${drivePath(i.drive)}/items/${id}/content` },
      headers: {}, response_is_binary: false, followRedirects: false }));
  const location = out && out.headers && (out.headers.location || out.headers.Location);
  if (!location) fail("the file could not be downloaded");
  const target = new URL(Array.isArray(location) ? location[0] : location);
  if (target.protocol !== "https:" || !DOWNLOAD_SUFFIXES.some((s) => target.hostname.endsWith(s))) fail("blocked download host");
  const r = await realFetch(target.href, { redirect: "error" });   // pre-signed: no Authorization header
  if (!r.ok) fail(`the file could not be downloaded (HTTP ${r.status})`);
  const declared = Number(r.headers.get("content-length") || 0);
  if (declared > MAX_BYTES) fail("the file is over 25 MB");
  const bytes = Buffer.from(await r.arrayBuffer());
  if (bytes.length > MAX_BYTES) fail("the file is over 25 MB");
  return { size: bytes.length, data_b64: bytes.toString("base64") };
}

export async function run(input) {
  const action = input && input.action;
  if (!ACTIONS.has(action)) fail("action not allowed");
  if (!text(input.token, 8000)) fail("token is required");
  if (action === "qb_query") return qbQuery(input);
  if (action === "excel_list_workbooks") return excelList(input);
  return excelDownload(input);
}

async function main() {
  const chunks = [];
  for await (const c of process.stdin) chunks.push(c);
  let out;
  try {
    out = { ok: true, data: await run(JSON.parse(Buffer.concat(chunks).toString("utf8") || "{}")) };
  } catch (e) {
    out = { ok: false, error: pieceError(e) };
  }
  process.stdout.write(JSON.stringify(out) + "\n");
}

import { fileURLToPath } from "node:url";
if (process.argv[1] && fileURLToPath(import.meta.url) === process.argv[1]) {
  // the pieces log full error bodies with console.error: keep stderr empty
  console.error = () => {};
  console.warn = () => {};
  main().then(() => process.exit(0));
}
