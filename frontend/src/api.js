// Thin API client. Credentials come from authToken.js (the session cookie).
import { downloadFilename, safeFilename } from "./lib/downloadFilename.js";
import { authHeaders, authedFetch } from "./authToken.js";
import { parseWriters } from "./lib/ownWrites.js";
import { keepaliveFits } from "./lib/unloadFlush.js";
import { withLockedConfirm } from "./lib/lockedRetry.js";
import { tx } from "./i18n/index.js";
import { keepAcronyms } from "./lib/projectName.js";
import { apiDone, apiStart, appAction } from "./lib/appActivity.js";
import { captureException, cleanPath, track } from "./lib/track.js";
import { createUploadBatch } from "./lib/uploadEvents.js";
import { estimateWriteArgs, tabModelWrites } from "./lib/modelSync.js";

// Error tracking: a 5xx or a network failure is reported (status, method, route template, and the backend's error code
// with its message when it sent a code: never free text, a body, a query, a path or a name). Field data 2026-12: "503" alone did not say
// whether a save failed on a busy file, a full disk or permissions.
const API_ERROR_CODE = /^[a-z][a-z0-9_]{0,63}$/;
export function scrubErrorMessage(text) {
  let out = String(text ?? "")
    .replace(/[\w.+-]+@[\w-]+(?:\.[\w-]+)+/g, "<email>")
    // C:\..., \\server\..., /home/..., ~/...: to the end of the clause, since a Windows path often holds spaces
    .replace(/(?<![\w.])(?:[A-Za-z]:[\\/]|\\\\|~?\/)(?:[^"'“”‘’()[\]\n.,;]|[.,;](?!\s|$))*/g, "<path>")
    .replace(/"[^"]*"|“[^”]*”|'[^'\s][^']*'|‘[^’]*’/g, "\"…\"")                 // quoted text is usually a name the person typed
    .replace(/\s+/g, " ").trim();
  if (out.length > 200) out = `${out.slice(0, 199)}…`;
  return out;
}
export function apiFailureReport(path, method, status, kind, detail) {
  const raw = detail && typeof detail === "object" && !Array.isArray(detail) ? detail.code : undefined;
  const code = typeof raw === "string" && API_ERROR_CODE.test(raw) ? raw : "";
  // only a detail that names its code is one of the backend's own fixed messages; free text (a bare string, a message with
  // no code) can carry file or project names, so it is never sent: the status, route and code say enough
  const why = code ? scrubErrorMessage(errorMessage(detail, "")) : "";
  const head = `api ${kind}${status ? ` ${status}` : ""}${code ? ` ${code}` : ""}`;
  return {
    message: why ? `${head}: ${why}` : head,
    props: { kind, status: status || 0, method: String(method || "GET").toUpperCase(), route: cleanPath(`/api${path}`), ...(code ? { code } : {}) },
  };
}
function reportApiFailure(path, method, status, kind, detail) {
  try {
    const { message, props } = apiFailureReport(path, method, status, kind, detail);
    captureException(new Error(message), props);
  } catch { /* never in the way */ }
}

// Estimate revisions this tab's own requests produced: the backend names them in an
// X-Model-Revs header ("<project>:<rev>,..."). The project page advances its baseline across
// them (lib/modelSync.ownRevisions), so its next write is never refused as stale because of
// its own previous save.
const revisionListeners = new Set();
export function onModelRevisions(listener) {
  revisionListeners.add(listener);
  return () => { revisionListeners.delete(listener); };
}
function noteModelRevisions(res) {
  const raw = res.headers?.get?.("x-model-revs");
  if (!raw) return;
  for (const item of raw.split(",")) {
    const at = item.lastIndexOf(":");
    const projectId = item.slice(0, at), rev = Number(item.slice(at + 1));
    if (at > 0 && Number.isInteger(rev)) for (const listener of revisionListeners) listener(projectId, rev);
  }
}

/** A readable message from a FastAPI `detail` — a string, a { message } object or a 422
 *  validation list — so no caller ever shows "[object Object]". */
export function errorMessage(detail, fallback = "Request failed") {
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail)) {
    const parts = detail.map((item) => (typeof item === "string" ? item : item?.msg || item?.message)).filter((text) => typeof text === "string" && text);
    if (parts.length) return parts.join("; ");
  }
  if (detail && typeof detail.message === "string" && detail.message) return detail.message;
  return fallback;
}

// A request the server never answers used to hang its caller forever (a live-sync resync stayed
// paused, a page sat on its skeleton). Reads get a default deadline; the timeout error carries no
// status, so every "no status or 5xx = retry" caller already treats it as retryable. Writes keep no
// default: a slow save that lands is better than an abort that leaves its outcome unknown.
// opts.timeoutMs overrides (0 = none).
export const GET_TIMEOUT_MS = 60_000;

// The paid features Kentucky AI serves (backend contract): a locked one answers 402 with
// { detail: { code: "paid_feature_locked", feature, title, message, signed_in, add_url, sign_in_url } }.
export const PAID_FEATURES = ["plan_indexer", "hosted_models", "mail_ingestion", "teams", "cloud_backup"];
export function paidFeatureDetail(status, detail) {
  if (status !== 402 || !detail || typeof detail !== "object" || detail.code !== "paid_feature_locked") return null;
  return { ...detail };
}

async function req(path, opts = {}) {
  const { timeoutMs = String(opts.method || "GET").toUpperCase() === "GET" ? GET_TIMEOUT_MS : 0, ...init } = opts;
  const deadline = timeoutMs > 0 ? new AbortController() : null;
  const timer = deadline ? setTimeout(() => deadline.abort(), timeoutMs) : null;
  const signal = deadline && init.signal && AbortSignal.any ? AbortSignal.any([init.signal, deadline.signal]) : (init.signal || deadline?.signal);
  try {
    const res = await authedFetch(`/api${path}`, {
      ...init, ...(signal ? { signal } : {}),
      headers: { "Content-Type": "application/json", ...(init.headers || {}) },
    });
    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      const d = body.detail;
      const err = new Error(errorMessage(d, `${res.status} ${res.statusText}`));
      err.status = res.status;
      err.detail = d;   // structured detail (e.g. the parse cost estimate on a 409)
      if (res.status >= 500) reportApiFailure(path, init.method, res.status, "http_5xx", d);
      // A paid feature this workspace has not added (402 paid_feature_locked): callers render PaidFeatureLocked
      // from err.paidFeature instead of a generic failure.
      const locked = paidFeatureDetail(res.status, d);
      if (locked) err.paidFeature = locked;
      throw err;
    }
    noteModelRevisions(res);
    const body = await res.json();
    const receipt = res.headers?.get("x-otp-sequence");
    const sequence = Number(receipt);
    if (receipt != null && Number.isSafeInteger(sequence) && body && typeof body === "object") Object.defineProperty(body, "_syncReceipt", { value: { seq: sequence } });
    // GET annotations: which tab made each recent rev (backend writer_sessions.py), off the document's own keys
    const writers = res.headers?.get("x-otp-writers");
    if (writers != null && body && typeof body === "object") Object.defineProperty(body, "_writers", { value: parseWriters(writers) });
    return body;
  } catch (error) {
    if (!error?.status && !init.signal?.aborted && !error?.cancelled && !error?.paidFeature && (error instanceof TypeError || deadline?.signal.aborted)) {
      reportApiFailure(path, init.method, 0, deadline?.signal.aborted ? "timeout" : "network");
    }
    if (!deadline?.signal.aborted || init.signal?.aborted || error?.status) throw error;
    throw Object.assign(new Error("The server did not answer in time. Check your connection and retry."), { timeout: true, retryable: true });
  } finally { clearTimeout(timer); }
}

// X-OT-Sheet: the sheet an AI call works on (URI-encoded: a sheet key is a file name and may hold
// characters a header cannot).
export const sheetHeader = (sheet) => (sheet ? { headers: { "X-OT-Sheet": encodeURIComponent(String(sheet).slice(0, 300)) } } : {});

const modelBody = (body, baseRev) => JSON.stringify({ ...body, ...(baseRev === undefined ? {} : { base_rev: baseRev }) });
const modelHeaders = (baseRev) => baseRev === undefined ? {} : { headers: { "If-Match": String(baseRev) } };

// Every estimate write goes through here: the bid-lock confirmation (main) plus the optional
// model revision (P1). locked_ok is only ever sent as the literal `true`; the revision is its own
// base_rev field / If-Match header and is never read as a confirmation.
async function estimateReqWith(send, path, body = {}, method = "POST", baseRev) {
  const call = (ok) => send(path + (method === "DELETE" && ok === true ? "?locked_ok=1" : ""), {
    method, ...modelHeaders(baseRev),
    ...(method === "DELETE" ? {} : { body: modelBody({ ...body, ...(ok === true ? { locked_ok: true } : {}) }, baseRev) }),
  });
  const result = body.locked_ok === true ? await call(true) : await withLockedConfirm(call, (message) => window.confirm(message));
  if (result === null) {
    const error = new Error("Estimate change cancelled."); error.cancelled = true; throw error;
  }
  return result;
}

// POST a FormData via XHR so we get real upload-byte progress — fetch() does not
// expose request-body upload progress. onBytes(loaded) fires as bytes leave the
// browser. Resolves { ok, status, json } (json is null for non-JSON responses).
//
// ALWAYS settles. A stalled upload used to hang this promise forever (no timeout,
// no ontimeout/onabort handler), which left the caller's `uploading` flag stuck on
// and the whole drop zone dead — "Uploading…" with no error and no way back but a
// page reload. Two watchdogs close that hole: STALL_MS while bytes should be
// moving (rearmed by every progress event), then SERVER_MS once the last byte is
// out and we are only waiting on the response.
const STALL_MS = 90_000;    // no byte has moved in this long → the connection is dead
const SERVER_MS = 600_000;  // all bytes sent; origin has this long to answer

function xhrUpload(url, form, onBytes, signal = null) {
  return xhrUploadOnce(url, form, onBytes, signal);
}

// The person pressed Cancel (an AbortSignal the caller owns): not a failure, so callers can say "stopped".
const cancelled = () => { const e = new Error("Upload cancelled."); e.reason = "cancelled"; e.name = "AbortError"; return e; };

// While any upload runs, closing or reloading the tab asks first.
let uploadsRunning = 0;
const warnUnload = (event) => { event.preventDefault(); event.returnValue = ""; };
function guardUnload() {
  if (typeof window === "undefined") return () => {};
  if (uploadsRunning++ === 0) window.addEventListener("beforeunload", warnUnload);
  let released = false;
  return () => {
    if (released) return;
    released = true;
    if (--uploadsRunning === 0) window.removeEventListener("beforeunload", warnUnload);
  };
}

async function xhrUploadOnce(url, form, onBytes, signal = null) {
  const h = await authHeaders();
  if (signal?.aborted) throw cancelled();
  const started = apiStart();
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    let timer = null, why = "";
    const arm = (ms, reason) => {
      clearTimeout(timer);
      why = reason;
      timer = setTimeout(() => xhr.abort(), ms);   // → onabort → reject
    };
    const settle = (fn) => (arg) => { clearTimeout(timer); fn(arg); };
    const fail = (reason, msg) => { const e = new Error(msg); e.reason = reason; return e; };
    xhr.open("POST", url, true);
    xhr.withCredentials = true;
    if (h.Authorization) xhr.setRequestHeader("Authorization", h.Authorization);
    xhr.upload.onprogress = (e) => {
      arm(STALL_MS, "stalled");
      if (e.lengthComputable) onBytes?.(e.loaded);
    };
    // Last byte is out — from here the wait is on the server, not the wire.
    xhr.upload.onload = () => arm(SERVER_MS, "no-response");
    xhr.onload = settle(() => {
      apiDone("POST", url, xhr.status, started);   // lib/appActivity.js
      let json = null;
      try { json = JSON.parse(xhr.responseText); } catch { /* non-JSON (proxy error page) */ }
      resolve({ ok: xhr.status >= 200 && xhr.status < 300, status: xhr.status, json });
    });
    xhr.onerror = settle(() => reject(fail("network", tx("network error — check your connection and retry."))));
    if (signal) signal.addEventListener("abort", () => { why = "cancelled"; xhr.abort(); }, { once: true });
    xhr.onabort = settle(() => reject(why === "cancelled" ? cancelled() : why === "no-response"
      ? fail("no-response", tx("the file finished sending but the server never answered. Reload the page — it may already be stored."))
      : fail("stalled", tx("the upload stalled — nothing moved for 90s. Check your connection and retry."))));
    arm(STALL_MS, "stalled");   // covers a send that never produces a first progress event
    xhr.send(form);
  });
}

// Authed binary download → browser save. req() returns JSON, so file endpoints use this. A failure throws with its
// status and detail and never opens the server's error page (a 503 used to land as raw HTML in a new tab, audit #72).
// `opts.name` replaces the file name, `opts.prefix` goes in front of it (an Internal draft of a spreadsheet is named
// as one: "INTERNAL DRAFT - …"); resolves to
// { name, document } — document is the proposal endpoint's X-OTP-Document ("client" | "internal-draft").
async function fetchFile(path) {
  const res = await authedFetch(`/api${path}`);
  if (!res.ok) {
    const b = await res.json().catch(() => ({}));
    const locked = paidFeatureDetail(res.status, b.detail);
    throw Object.assign(new Error(errorMessage(b.detail, `${res.status} ${res.statusText}`)), { status: res.status, detail: b.detail, ...(locked ? { paidFeature: locked } : {}) });
  }
  return res;
}
async function download(path, fallbackName, opts = {}) {
  const res = await fetchFile(path);
  const blob = await res.blob();
  const cd = res.headers.get("Content-Disposition") || "";
  const name = opts.name || (opts.prefix || "") + downloadFilename(cd, fallbackName);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = safeFilename(name);
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);   // revoking at once can cancel the save before the browser reads the blob (Safari, Firefox)
  return { name, document: res.headers.get("X-OTP-Document") || "" };
}
// A file to show in the page (the proposal preview, the send step's attachment): an object URL the caller revokes.
async function fileUrl(path) {
  const res = await fetchFile(path);
  const blob = await res.blob();
  return { url: URL.createObjectURL(blob), type: blob.type, name: downloadFilename(res.headers.get("Content-Disposition") || "", "document"),
    document: res.headers.get("X-OTP-Document") || "" };
}

// The canvas saved quantities to the estimate: anything showing the estimate's total (the canvas's Estimate chip)
// re-reads it now instead of on its next poll (e2e 2026-10-31: the chip showed $24,263.85 against $25,313.82). A send
// answers with the estimate it left, priced (`priced`, backend _priced_after_send): that rides along, so the chip and the
// Estimate take it at once instead of reading again (a delete and its undo, tester 2026-12-15).
export function estimateMovedDetail(projectId, out) {
  const priced = out && typeof out === "object" && out.priced && typeof out.priced === "object" ? out.priced : null;
  return { projectId, source: "canvas", ...(priced ? { priced } : {}), ...(Number.isFinite(out?.model_rev) ? { modelRev: out.model_rev } : {}) };
}
function estimateMoved(promise, projectId) {
  return promise.then((out) => {
    try { if (typeof window !== "undefined") window.dispatchEvent(new CustomEvent("otp:estimate-changed", { detail: estimateMovedDetail(projectId, out) })); } catch { /* no window */ }
    return out;
  });
}
// the open readiness checks an Internal draft names on its banner (backend proposal_export.as_internal); each item is
// a label, or "label::detail" so its review note says what is open. Whole items are dropped past the length cap.
export function openItemsParam(open = []) {
  const kept = [];
  let size = 0;
  for (const item of open) {
    const text = String(item || "").replace(/\|/g, "/").trim();
    if (!text) continue;
    if (size + text.length + 1 > 1800) break;
    kept.push(text); size += text.length + 1;
  }
  return kept.join("|");
}
const openParam = (draft, open) => (draft && open?.length ? `&open=${encodeURIComponent(openItemsParam(open))}` : "");

// Product analytics: a file left the app (lib/track.js; the format only, never a name). `event` is quantities_exported or
// estimate_export_format; `after` is the download promise, which is returned unchanged.
const exportedAs = (event, format, after) => { after.then(() => track(event, { format: String(format).toLowerCase() }), () => {}); return after; };

function makeApi(sendRequest = req) {
  const uploadSessions = new WeakMap(); // Same File + project resumes after a recoverable failure.
  const estimateReq = (...args) => estimateReqWith(sendRequest, ...args);
  return {
  retryRefused: (attempt) => sendRequest(attempt.path,{method:attempt.method,body:attempt.body}),
  readingHealth: () => sendRequest("/reading/health"),
  changeOrders: (id) => sendRequest("/projects/" + id + "/change-orders"),
  createChangeOrder: (id, body = {}) => sendRequest("/projects/" + id + "/change-orders", { method: "POST", body: JSON.stringify(body) }),
  editChangeOrder: (id, coId, body) => sendRequest("/projects/" + id + "/change-orders/" + coId, { method: "PATCH", body: JSON.stringify(body) }),
  changeOrderStatus: (id, coId, body) => sendRequest("/projects/" + id + "/change-orders/" + coId + "/status", { method: "POST", body: JSON.stringify(body) }),
  exportChangeOrder: (id, coId) => download("/projects/" + id + "/change-orders/" + coId + "/document", coId + ".pdf"),
  exportPO: (id, format = "xlsx") => download("/projects/" + id + "/exports/po." + format, "Purchase orders." + format),
  // the bid to the GC by email (backend/outbound_docs.py) and purchase orders to vendors (backend/purchase_orders.py):
  // drafts for a person; the two send calls are that person's click (a draft in their own mailbox by default)
  proposalEmail: (id) => sendRequest(`/projects/${id}/proposal/email`),
  saveProposalEmailDraft: (id, body) => sendRequest(`/projects/${id}/proposal/email-draft`, { method: "POST", body: JSON.stringify(body) }),
  sendProposalEmail: (id, body) => sendRequest(`/projects/${id}/proposal/send`, { method: "POST", body: JSON.stringify(body) }),
  purchaseOrders: (id) => sendRequest(`/projects/${id}/purchase-orders`),
  createPurchaseOrders: (id, body = {}) => sendRequest(`/projects/${id}/purchase-orders`, { method: "POST", body: JSON.stringify(body) }),
  editPurchaseOrder: (id, poId, body) => sendRequest(`/projects/${id}/purchase-orders/${encodeURIComponent(poId)}`, { method: "PATCH", body: JSON.stringify(body) }),
  purchaseOrderStatus: (id, poId, body) => sendRequest(`/projects/${id}/purchase-orders/${encodeURIComponent(poId)}/status`, { method: "POST", body: JSON.stringify(body) }),
  sendPurchaseOrder: (id, poId, body = {}) => sendRequest(`/projects/${id}/purchase-orders/${encodeURIComponent(poId)}/send`, { method: "POST", body: JSON.stringify(body) }),
  purchaseOrderPdf: (id, poId, number) => download(`/projects/${id}/purchase-orders/${encodeURIComponent(poId)}/document`, `${number || poId}.pdf`),
  projectLocks: (id) => sendRequest(`/projects/${id}/locks`),
  estimateProposals: (id) => sendRequest(`/projects/${id}/estimate-proposals`),
  reviewEstimateProposal: (id,proposal,accept,proposalIds,partial=false) => sendRequest(`/projects/${id}/estimate-proposals/${proposal}/review`, {method:"POST",body:JSON.stringify({accept,proposal_ids:proposalIds,...(partial?{partial:true}:{})})}),
  exportSessionRecord: (id,from,to) => download(`/projects/${id}/record.pdf?${new URLSearchParams({...(from?{from}:{}),...(to?{to}:{})})}`, "Session Record.pdf"),
  projectHistory: (id,seq) => sendRequest(`/projects/${id}/history?seq=${seq}`),
  // History is an estimate write: a submitted bid answers 423 bid_locked and the estimator confirms (locked_ok), as for every other estimate edit.
  revertProject: (id,body) => estimateReq(`/projects/${id}/revert`, body),
  restoreProject: (id,body) => estimateReq(`/projects/${id}/restore`, body),
  notifications: () => sendRequest("/notifications"),
  readNotification: (id) => sendRequest(`/notifications/${encodeURIComponent(id)}/read`, {method:"PATCH"}),
  readAllNotifications: () => sendRequest("/notifications/read-all", { method: "POST" }),
  snoozeNotification: (id, minutes) => sendRequest(`/notifications/${encodeURIComponent(id)}/snooze`, { method: "PATCH", body: JSON.stringify({ minutes }) }),
  notificationPrefs: () => sendRequest("/notifications/prefs"),
  setNotificationPrefs: (patch) => sendRequest("/notifications/prefs", { method: "PATCH", body: JSON.stringify(patch) }),
  // "Since you left" (collab/catchup_api.py): a visit heartbeat, the catch-up, Mark caught up, a sheet's changed regions
  projectVisit: (id) => sendRequest(`/projects/${id}/visit`, { method: "POST" }),
  catchUp: (id) => sendRequest(`/projects/${id}/catchup`),
  markCaughtUp: (id, seq) => sendRequest(`/projects/${id}/catchup/done`, { method: "POST", body: JSON.stringify(seq == null ? {} : { seq }) }),
  sheetSeen: (id, sheetId) => sendRequest(`/projects/${id}/sheets-seen`, { method: "POST", body: JSON.stringify({ sheet_id: sheetId }) }),
  // named bid snapshots (bid_snapshots.py) and line provenance (estimate_record_api.py)
  bidSnapshots: (id) => sendRequest(`/projects/${id}/bid-snapshots`),
  saveBidSnapshot: (id, name) => sendRequest(`/projects/${id}/bid-snapshots`, { method: "POST", body: JSON.stringify({ name }) }),
  deleteBidSnapshot: (id, sid) => sendRequest(`/projects/${id}/bid-snapshots/${encodeURIComponent(sid)}`, { method: "DELETE" }),
  estimateProvenance: (id) => sendRequest(`/projects/${id}/estimate/provenance`),
  agentCorrectionPermission: (id) => sendRequest(`/projects/${id}/canvas/agent-correction-permission`),
  setAgentCorrectionPermission: (id, enabled) => sendRequest(`/projects/${id}/canvas/agent-correction-permission`, { method: "PUT", body: JSON.stringify({ enabled }) }),
  health: () => sendRequest("/health"),
  samStatus: () => sendRequest("/sam/status"),
  modules: () => sendRequest("/modules"),
  roster: () => sendRequest("/roster"),
  product: () => sendRequest("/product"),
  backupStatus: () => sendRequest("/admin/backup-status"),
  companySuites: () => sendRequest("/company/suites"),
  suiteRegistry: () => sendRequest("/suites/registry"),
  projectCapabilities: (id) => sendRequest(`/projects/${id}/capabilities`),
  setWorkPackages: (id, body) => sendRequest(`/projects/${id}/work-packages`, { method: "PUT", body: JSON.stringify(body) }),
  // the company's trades as a new project's packages, and every trade a person can add to a bid (one Scope)
  tradePackages: () => sendRequest("/company/trade-packages"),
  trades: () => sendRequest("/trades"),   // the one trade catalog + the company's picks (backend/trade_catalog.py)
  setCompanySuites: (on) => sendRequest("/company/suites", { method: "PUT", body: JSON.stringify({ on }) }),
  // Which Kentucky AI paid features the company has (GET /api/ka/account): what the locked states read.
  kaAccount: () => sendRequest("/ka/account"),
  kaAddedModels: () => sendRequest("/ka/added-models"),
  appEventPaywallShown: (feature) => sendRequest("/app-events/paywall-shown", { method: "POST", body: JSON.stringify({ feature }) }),
  // The Kentucky AI account (backend ka_account_api.py): sign-in runs in the system browser (loopback PKCE, lib/account.js);
  // tokens never reach this page.
  account: (refresh = false) => sendRequest(`/account${refresh ? "?refresh=true" : ""}`),
  // pressed: the person pressed Sign in / Create a free account; after a sign-out the server starts nothing else (ka_account.begin)
  accountStart: (intent = "signin", next = "", pressed = false) => sendRequest("/account/start", { method: "POST", body: JSON.stringify({ intent, ...(next ? { next } : {}), ...(pressed ? { pressed: true } : {}) }) }),
  accountSignOut: () => sendRequest("/account/signout", { method: "POST" }),
  accountSkip: () => sendRequest("/account/skip", { method: "POST" }),
  // The language, shared with the Kentucky AI platform: saved on the account when signed in, on this computer always.
  setAccountLanguage: (language) => sendRequest("/account/language", { method: "POST", body: JSON.stringify({ language }) }),
  portalInfo: (fresh = false) => sendRequest(`/portal/info${fresh ? "?fresh=true" : ""}`),
  portalOpen: (body) => sendRequest("/portal/open", { method: "POST", body: JSON.stringify(body) }),
  accountWebLink: (next) => sendRequest("/account/web-link", { method: "POST", body: JSON.stringify({ next }) }),
  marketplace: () => sendRequest("/marketplace"),
  // The Marketplace tab's Stack Shelf: the featured stacks (GET), and one idempotent add of a whole stack (POST; 402 card_required)
  marketplaceStacks: () => sendRequest("/marketplace/stacks"),
  // whether the company has a card on file (null: not known), the Plan Indexer's prices and a typical bid package's price
  marketplaceBilling: (fresh = false) => sendRequest(`/marketplace/billing${fresh ? "?fresh=true" : ""}`),
  // a teammate who may not add a card asks the company owner by email (what, pages, price); 429 already_asked within the hour
  askOwnerForCard: (body) => sendRequest("/marketplace/ask-owner", { method: "POST", body: JSON.stringify(body) }),
  addMarketplaceStack: (key) => sendRequest(`/marketplace/stacks/${encodeURIComponent(key)}/add`, { method: "POST" }),
  // Connect your own AI agent (backend mcp_api.py): the per-install agent token the opentakeoff MCP server uses
  analyticsConfig: () => sendRequest("/analytics/config"),
  desktopUsage: () => sendRequest("/desktop/usage"),
  setDesktopUsage: (body) => sendRequest("/desktop/usage", { method: "POST", body: JSON.stringify(body) }),
  mcpConnection: () => sendRequest("/mcp/connect"),
  mcpConnect: () => sendRequest("/mcp/connect", { method: "POST" }),
  mcpDisconnect: () => sendRequest("/mcp/connect", { method: "DELETE" }),
  // one click into Claude Desktop (desktop app only): status, and install the extension or merge its config file
  claudeDesktopStatus: () => sendRequest("/mcp/connect/claude-desktop"),
  claudeDesktopConnect: (method = "auto") => sendRequest("/mcp/connect/claude-desktop", { method: "POST", body: JSON.stringify({ method }) }),
  // the company's extensions as the signed-in account sees them, and a forced refresh
  kentuckyExtensions: () => sendRequest("/kentucky/extensions"),
  kentuckyRefresh: () => sendRequest("/kentucky/refresh", { method: "POST" }),
  // which of the company's Marketplace LLMs every AI task uses: GET {configured, provider: "kentucky", model, kentucky}
  assistantProviderStatus: () => sendRequest("/settings/assistant-provider"),
  assistantProviderConfigure: (body) => sendRequest("/settings/assistant-provider", { method: "PUT", body: JSON.stringify(body) }),
  // Teams (backend teams_api.py): share a project, join a teammate's, and live presence through the Teams relay
  teams: () => sendRequest("/teams"),
  authConfig: () => sendRequest("/auth/config"),
  teamsSetMe: (email) => sendRequest("/teams/me", { method: "PUT", body: JSON.stringify({ email }) }),
  teamShare: (id) => sendRequest(`/projects/${id}/team/share`, { method: "POST" }),
  teamJoin: (project) => sendRequest("/teams/join", { method: "POST", body: JSON.stringify({ project }) }),
  teamHere: (id) => sendRequest(`/projects/${id}/team`),
  teamNoticesSeen: (id, ids) => sendRequest(`/projects/${id}/team/notices/seen`, { method: "POST", body: JSON.stringify({ ids }) }),
  teamPlansDownload: (id) => sendRequest(`/projects/${id}/team/plans/download`, { method: "POST" }),
  teamPresence: (id, state) => sendRequest(`/projects/${id}/team/presence`, { method: "POST", body: JSON.stringify({ state }) }),
  changePassword: (current, next) => sendRequest("/account/password", { method: "POST", body: JSON.stringify({ current, new: next }) }),
  me: () => sendRequest("/me"),
  learningSettings: () => sendRequest("/learning/settings"),
  setLearningSettings: (body) => sendRequest("/learning/settings", { method: "PATCH", body: JSON.stringify(body) }),
  setLearningPolicy: (body) => sendRequest("/company/learning", { method: "PUT", body: JSON.stringify(body) }),
  learningExport: () => sendRequest("/learning/export"),
  learningPatterns: () => sendRequest("/learning/patterns"),
  learningPreferences: () => sendRequest("/learning/preferences"),
  saveLearningPreference: (body) => sendRequest("/learning/preferences", { method: "POST", body: JSON.stringify(body) }),
  editLearningPreference: (id, body) => sendRequest(`/learning/preferences/${encodeURIComponent(id)}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteLearningPreference: (id, revision) => sendRequest(`/learning/preferences/${encodeURIComponent(id)}?revision=${revision}`, { method: "DELETE" }),
  resolveLearningMemory: (body) => sendRequest("/learning/memory/resolve", { method: "POST", body: JSON.stringify(body) }),
  learningPublications: () => sendRequest("/learning/publication-requests"),
  proposeCompanyStandard: (body) => sendRequest("/learning/publication-requests", { method: "POST", body: JSON.stringify(body) }),
  withdrawLearningPublication: (id, revision) => sendRequest(`/learning/publication-requests/${encodeURIComponent(id)}?revision=${revision}`, { method: "DELETE" }),
  learningCompanyStandards: () => sendRequest("/learning/company-standards"),
  learningCompanyReview: () => sendRequest("/learning/company-review"),
  decideCompanyStandard: (id, body) => sendRequest(`/learning/company-review/${encodeURIComponent(id)}`, { method: "POST", body: JSON.stringify(body) }),
  pinCompanyStandard: (id, body) => sendRequest(`/learning/company-standards/${encodeURIComponent(id)}/pin`, { method: "POST", body: JSON.stringify(body) }),
  adoptCompanyWorkflow: (id, body) => sendRequest(`/learning/company-standards/${encodeURIComponent(id)}/adopt`, { method: "POST", body: JSON.stringify(body) }),
  learningWorkflows: () => sendRequest("/learning/workflows"),
  learningWorkflowSources: () => sendRequest("/learning/workflow-sources"),
  compileLearningWorkflow: (body) => sendRequest("/learning/workflows/compile", { method: "POST", body: JSON.stringify(body) }),
  saveLearningWorkflow: (body) => sendRequest("/learning/workflows", { method: "POST", body: JSON.stringify(body) }),
  editLearningWorkflow: (id, body) => sendRequest(`/learning/workflows/${encodeURIComponent(id)}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteLearningWorkflow: (id, revision) => sendRequest(`/learning/workflows/${encodeURIComponent(id)}?revision=${revision}`, { method: "DELETE" }),
  learningWorkflowContext: (projectId) => sendRequest(`/learning/workflows/context/${encodeURIComponent(projectId)}`),
  createWorkflowPreview: (body) => sendRequest("/learning/workflow-previews", { method: "POST", body: JSON.stringify(body) }),
  approveWorkflowPreview: (id, body) => sendRequest(`/learning/workflow-previews/${encodeURIComponent(id)}/approve`, { method: "POST", body: JSON.stringify(body) }),
  applyWorkflowPreview: (id, body) => sendRequest(`/learning/workflow-previews/${encodeURIComponent(id)}/apply`, { method: "POST", body: JSON.stringify(body) }),
  previewLearningWorkflow: (id, body) => sendRequest(`/learning/workflows/${encodeURIComponent(id)}/preview`, { method: "POST", body: JSON.stringify(body) }),
  setLearningSuggestions: (body) => sendRequest("/learning/suggestions", { method: "PUT", body: JSON.stringify(body) }),
  decideLearningPattern: (id, decision, revision) => sendRequest(`/learning/patterns/${encodeURIComponent(id)}/decision`, {
    method: "POST", body: JSON.stringify({ decision, revision }),
  }),
  companyLearningExport: () => sendRequest("/company/learning/export"),
  deleteCompanyLearning: (revision) => sendRequest("/company/learning", { method: "DELETE",
    body: JSON.stringify({ revision, confirmation: "DELETE_LEARNING_RECORDS" }) }),
  teachSession: (id, action, projectId) => sendRequest(`/learning/teach/${encodeURIComponent(id)}`, {
    method: "POST", body: JSON.stringify({ action, project_id: projectId }),
  }),
  dashboard: () => sendRequest("/dashboard"),
  ownerSummary: () => sendRequest("/owner/summary"),
  aiSpend: (days = 7) => sendRequest(`/ai-spend?days=${days}`),
  login: (name, password, accept_terms = false) => sendRequest("/login", { method: "POST", body: JSON.stringify({ name, password, accept_terms }) }),
  logout: () => sendRequest("/logout", { method: "POST" }),
  specSources: (id, offset = 0) => sendRequest(`/projects/${encodeURIComponent(id)}/specifications?offset=${offset}`),
  specRequirements: (id, offset = 0) => sendRequest(`/projects/${encodeURIComponent(id)}/specifications/requirements?offset=${offset}`),
  specRequirement: (id, requirement) => sendRequest(`/projects/${encodeURIComponent(id)}/specifications/requirements/${encodeURIComponent(requirement)}`),
  reviewSpecRequirement: (id, requirement, body) => sendRequest(`/projects/${encodeURIComponent(id)}/specifications/requirements/${encodeURIComponent(requirement)}/review`, { method: "POST", body: JSON.stringify(body) }),
  specStatus: (id) => sendRequest(`/projects/${encodeURIComponent(id)}/specifications/status`),
  specCoverage: (id, sha, offset = 0) => sendRequest(`/projects/${encodeURIComponent(id)}/specifications/coverage?${new URLSearchParams({source_sha256:sha,offset})}`),
  specSourceRole: (id, body) => sendRequest(`/projects/${encodeURIComponent(id)}/specifications/source-role`, { method: "POST", body: JSON.stringify(body) }),
  specIndex: (id, sha) => sendRequest(`/projects/${encodeURIComponent(id)}/specifications/index`, { method: "POST", body: JSON.stringify({ source_sha256: sha }) }),
  specSections: (id, sha, offset = 0) => sendRequest(`/projects/${encodeURIComponent(id)}/specifications/sections?${new URLSearchParams({ source_sha256: sha, offset })}`),
  specSection: (id, sha, section, offset = 0) => sendRequest(`/projects/${encodeURIComponent(id)}/specifications/section?${new URLSearchParams({ source_sha256: sha, section_id: section, offset })}`),
  specClause: (id, sha, clause, offset = 0) => sendRequest(`/projects/${encodeURIComponent(id)}/specifications/clause?${new URLSearchParams({ source_sha256: sha, clause_id: clause, offset })}`),
  unreadableProjects: () => sendRequest("/projects/unreadable"),
  showProjectFile: (id) => sendRequest("/local/show-project-file", { method: "POST", body: JSON.stringify({ project_id: id }) }),
  listProjects: (archived = false) => sendRequest(`/projects${archived ? "?archived=true" : ""}`),
  archiveProject: (id, archived) => sendRequest(`/projects/${id}/archive`, { method: "POST", body: JSON.stringify({ archived }) }),
  renameSheet: (id, sheet_id, name) => sendRequest(`/projects/${id}/canvas/sheet-name`, { method: "PUT", body: JSON.stringify({ sheet_id, name }) }),
  renameProject: (id, name) => sendRequest(`/projects/${id}`, { method: "PATCH", body: JSON.stringify({ name }) }),
  deleteProject: (id) => sendRequest(`/projects/${id}`, { method: "DELETE" }),
  getProject: (id) => sendRequest(`/projects/${id}`),
  getProjectMembers: (id) => sendRequest(`/projects/${id}/members`),
  getShapeAuthors: (id) => sendRequest(`/projects/${encodeURIComponent(id)}/live/authors`),
  getPresencePrefs: () => sendRequest(`/me/presence`),
  setPresencePrefs: (allow_follow) => sendRequest(`/me/presence`, { method: "PUT", body: JSON.stringify({ allow_follow }) }),
  getProjectActivity: (id, beforeSeq = null, limit = 50) => sendRequest(`/projects/${id}/activity?limit=${limit}${beforeSeq == null ? "" : `&before_seq=${beforeSeq}`}`),
  setProjectMember: (id, user_id, role) => sendRequest(`/projects/${id}/members`, { method: "POST", body: JSON.stringify({ user_id, role }) }),
  removeProjectMember: (id, userId) => sendRequest(`/projects/${id}/members/${encodeURIComponent(userId)}`, { method: "DELETE" }),
  // Quick takeoff ⇄ Full — a per-project view flag (docs/design/QUICK_TAKEOFF_MODE.md)
  setTakeoffMode: (id, mode) => sendRequest(`/projects/${id}/takeoff-mode`, { method: "POST", body: JSON.stringify({ mode }) }),
  createProject: (body) => sendRequest("/projects", { method: "POST", body: JSON.stringify(body) }),
  resetDemo: () => sendRequest("/demo/reset", { method: "POST" }),
  // the setup guide's practice set: a clean 11-sheet tenant fit-out, handed to New project as a File
  guidePracticeSet: async () => {
    const res = await fetchFile("/guide/practice-set");
    const blob = await res.blob();
    return new File([blob], "Suite 100 Practice Set.pdf", { type: "application/pdf" });
  },
  // what "Open the sample project" builds for this company (its own trades and conditions), without building it
  demoSample: () => sendRequest("/demo/sample"),
  parseProject: (id, confirm = false, mode = "auto", sheets = []) => sendRequest(`/projects/${id}/parse?mode=${encodeURIComponent(mode)}${confirm ? "&confirm=true" : ""}`, { method: "POST", body: JSON.stringify({ sheets }) }),
  finalParse: (id, sheets) => sendRequest(`/projects/${id}/final-parse`, { method: "POST", body: JSON.stringify({ sheets }) }),
  learningSnapshots: (id) => sendRequest(`/projects/${id}/learning-snapshots`),
  parseEstimate: (id, sheets) => sendRequest(`/projects/${id}/parse-estimate${sheets ? `?${new URLSearchParams(sheets.map(sheet => ["sheets", sheet]))}` : ""}`),
  parseSuggestions: (id, scope = "") => sendRequest(`/projects/${id}/parse-suggestions?${new URLSearchParams({ scope })}`),
  openProjectSuite: (id, suite, open) => sendRequest(`/projects/${id}/suites/${suite}`, { method: "PUT", body: JSON.stringify({ open }) }),
  parseStatus: (id) => sendRequest(`/projects/${id}/parse-status`),
  getAiSettings: (id) => sendRequest(`/projects/${id}/ai-settings`),
  setAiSettings: (id, body) => sendRequest(`/projects/${id}/ai-settings`, { method: "POST", body: JSON.stringify(body) }),
  getModel: (id) => sendRequest(`/projects/${id}/model`),
  getModelRev: (id) => sendRequest(`/projects/${id}/model/rev`),
  buildEstimate: (id, baseRev) => estimateReq(`/projects/${id}/estimate`, {}, "POST", baseRev).then((r) => { track("estimate_created"); return r; }),
  // GET, not POST: the route answers both, and the read-only owner seat may not POST (it would get a 403 instead of prices)
  // optional: a project with nothing measured answers { no_estimate: true } instead of a 404 (the canvas chip polls it)
  pricedEstimate: (id, live = false, { optional = false } = {}) => sendRequest(`/projects/${id}/priced-estimate${[live && "live=1", optional && "optional=1"].filter(Boolean).reduce((q, x, i) => `${q}${i ? "&" : "?"}${x}`, "")}`, { cache: "no-store" }),
  repriceBid: (id, reason, expectedNumber) => sendRequest(`/projects/${id}/bid-freeze/reprice`, { method: "POST", body: JSON.stringify({ reason, expected_number: expectedNumber }) }),
  estimateDiff: (id, from = "bid", to = "live") => sendRequest(`/projects/${id}/estimate-diff?${new URLSearchParams({ from, to })}`),
  estimateVersions: (id) => sendRequest(`/projects/${id}/estimate-versions`),
  // GC bid alternates — the registry + each priced as (bid with it accepted) − base
  alternates: (id) => sendRequest(`/projects/${id}/alternates`),
  upsertAlternate: (id, body, baseRev) => sendRequest(`/projects/${id}/alternates`, { method: "POST", body: modelBody(body, baseRev) }),
  // company-wide bid assumptions (mileage $/mi, lodging rules, home base) — set once
  getSettings: () => sendRequest(`/settings`),
  // the waste ladder — MY default finish waste (percent; null = none of my own) + the company's
  myPrefs: () => sendRequest(`/me/prefs`),
  uiPrefs: () => sendRequest(`/me/ui-prefs`),
  saveUiPrefs: (prefs) => sendRequest(`/me/ui-prefs`, { method: "POST", body: JSON.stringify({ prefs }) }),
  myMentionEmail: () => sendRequest(`/me/mention-email`),
  // job email alerts (backend/job_alerts.py): bid due, plans read / takeoff ready, Inbox items, the daily summary
  myAlerts: () => sendRequest(`/me/alerts`),
  saveMyAlerts: (body) => sendRequest(`/me/alerts`, { method: "PUT", body: JSON.stringify(body) }),
  saveMyPrefs: (body) => sendRequest(`/me/prefs`, { method: "POST", body: JSON.stringify(body) }),
  saveSettings: (body) => sendRequest(`/settings`, { method: "POST", body: JSON.stringify(body) }),
  // per-job travel: address on the project record, distance via Google (falls back to manual)
  setAddress: (id, address) => sendRequest(`/projects/${id}/address`, { method: "POST", body: JSON.stringify({ address }) }),
  // Bid-document header fields — partial update: send only the keys being changed.
  setProjectInfo: (id, fields) => sendRequest(`/projects/${id}/project-info`, { method: "POST", body: JSON.stringify(fields) }),
  // address / architect / owner / plan date read off the plans' title blocks; fills only the empty fields
  fillProjectInfoFromPlans: (id) => sendRequest(`/projects/${id}/project-info/from-plans`, { method: "POST" }),
  travelDistance: (id, baseRev) => sendRequest(`/projects/${id}/travel-distance`, { ...modelHeaders(baseRev), method: "POST" }),
  // lockedOk is the 4th argument and is sent ONLY when it is exactly `true` (the estimator's confirmed
  // edit on a submitted/won/lost bid, else 423). The model revision is the LAST (5th) argument, filled
  // by the versioned estimate client (lib/modelSync.js) by position, so a revision can never be read
  // as a bid-lock confirmation and a confirmation can never be read as a revision.
  setScopeMeasure: (id, scope_item_id, fields, lockedOk = false, baseRev) =>
    sendRequest(`/projects/${id}/scope-measure`, { method: "POST", body: modelBody({ scope_item_id, ...fields, ...(lockedOk === true ? { locked_ok: true } : {}) }, baseRev) }),
  // maintenance material ("furnish extra materials equal to N% of the amount installed").
  // detect:true re-reads the documents; requirements replaces the confirmed set.
  // containers: "job" (rounded once across the job) | "per_line" (each scope item its own)
  setContainerRounding: (id, mode, baseRev) => estimateReq("/projects/" + id + "/container-rounding", { mode }, "POST", baseRev),
  // forward-only estimating rules (2026-09-27): recipe pricing retired / pattern waste as a Decision
  getEstimatingRules: (id) => sendRequest(`/projects/${id}/estimating-rules`),
  setEstimatingRule: (id, rule, mode, baseRev) => estimateReq(`/projects/${id}/estimating-rules`, { rule, mode }, "POST", baseRev),
  setAtticStock: (id, body, baseRev) => estimateReq(`/projects/${id}/attic-stock`, body, "POST", baseRev),
  updateGeneral: (id, body, baseRev) => sendRequest(`/projects/${id}/general`, { method: "POST", body: modelBody(body, baseRev) }),
  reassess: (id) => sendRequest(`/projects/${id}/reassess`, { method: "POST" }),
  edit: (id, target, body, baseRev) => estimateReq("/projects/" + id + "/edit", { target, ...body }, "POST", baseRev),
  attachmentUrl: (id, name) => `/api/projects/${id}/attachments/${encodeURIComponent(name)}`,
  createRfi: (id, body, baseRev) => sendRequest(`/projects/${id}/rfi`, { method: "POST", body: modelBody(body, baseRev) }),
  resolveRfi: (id, rfiId, body = {}, baseRev) => estimateReq(`/projects/${id}/rfi/${rfiId}`, body, "PATCH", baseRev),
  deleteRfi: (id, rfiId, baseRev) => estimateReq(`/projects/${id}/rfi/${rfiId}`, {}, "DELETE", baseRev),
  setGcContact: (id, body) => sendRequest(`/projects/${id}/gc-contact`, { method: "POST", body: JSON.stringify(body) }),
  rfiEmail: (id, rfiId) => sendRequest(`/projects/${id}/rfi/${rfiId}/email`),
  rfiPackage: (id) => sendRequest(`/projects/${id}/rfi-package`),
  // the Inbox (backend/inbox.py)
  inbox: ({ unread = false, archived = false, archivedOnly = false, limit = 100 } = {}) => sendRequest(`/inbox?unread=${unread}&archived=${archived}&archived_only=${archivedOnly}&limit=${limit}`),
  inboxUnread: () => sendRequest(`/inbox/unread`),
  inboxMessage: (mid) => sendRequest(`/inbox/${encodeURIComponent(mid)}`),
  markInbox: (mid, fields) => sendRequest(`/inbox/${encodeURIComponent(mid)}`, { method: "PATCH", body: JSON.stringify(fields) }),
  syncInbox: () => sendRequest(`/inbox/sync`, { method: "POST" }),
  triageInbox: (mid) => sendRequest(`/inbox/${encodeURIComponent(mid)}/triage`, { method: "POST" }),
  // automatic job-mail ingestion (backend/mail_ingest): answer a question with one click, or undo a filing
  answerIngest: (mid, choice, kind = "") => sendRequest(`/inbox/${encodeURIComponent(mid)}/ingest`, { method: "POST", body: JSON.stringify({ choice, kind }) }),
  undoIngest: (mid) => sendRequest(`/inbox/${encodeURIComponent(mid)}/ingest/undo`, { method: "POST" }),
  ingestQuestions: () => sendRequest(`/inbox/ingest/questions`),
  // the one action a message offers (backend/inbox_actions.py): start a project, add an addendum, apply a quote
  runInboxAction: (mid, body) => sendRequest(`/inbox/${encodeURIComponent(mid)}/action`, { method: "POST", body: JSON.stringify(body) }),
  projectInboxReplies: (id) => sendRequest(`/projects/${id}/inbox-replies`),
  // drawings and spec books together: how far each reader is, and whether the project is ready for takeoff
  documentsReady: (id) => sendRequest(`/projects/${encodeURIComponent(id)}/documents-ready`),
  // put a file the page sorter split back as one file, typed as the person says
  documentRemoval: (id, name) => sendRequest(`/projects/${encodeURIComponent(id)}/documents/${encodeURIComponent(name)}/removal`),
  removeDocument: (id, name) => sendRequest(`/projects/${encodeURIComponent(id)}/documents/${encodeURIComponent(name)}`, { method: "DELETE" }),
  restoreDocument: (id, token) => sendRequest(`/projects/${encodeURIComponent(id)}/documents/restore`, { method: "POST", body: JSON.stringify({ token }) }),
  unsplitDocument: (id, sha, keepAs) => sendRequest(`/projects/${encodeURIComponent(id)}/documents/unsplit`, { method: "POST", body: JSON.stringify({ source_sha256: sha, keep_as: keepAs }) }),
  // the contacts directory (backend/contacts.py): ids only in URLs, never a name or an address
  contacts: () => sendRequest(`/contacts`),
  addContactCompany: (body) => sendRequest(`/contacts/companies`, { method: "POST", body: JSON.stringify(body) }),
  editContactCompany: (cid, body) => sendRequest(`/contacts/companies/${encodeURIComponent(cid)}`, { method: "PATCH", body: JSON.stringify(body) }),
  mergeContactCompanies: (keep, drop) => sendRequest(`/contacts/companies/${encodeURIComponent(keep)}/merge`, { method: "POST", body: JSON.stringify({ drop }) }),
  addContactPerson: (body) => sendRequest(`/contacts/people`, { method: "POST", body: JSON.stringify(body) }),
  editContactPerson: (pid, body) => sendRequest(`/contacts/people/${encodeURIComponent(pid)}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteContactPerson: (pid) => sendRequest(`/contacts/people/${encodeURIComponent(pid)}`, { method: "DELETE" }),
  projectContacts: (id) => sendRequest(`/projects/${id}/contacts`),
  // connected Gmail / Outlook mailboxes (backend/mailbox_api.py): job mail comes in, email leaves from the person's address
  mailboxes: () => sendRequest(`/mailbox`),
  connectMailbox: (provider, shared = false) => sendRequest(`/mailbox/connect`, { method: "POST", body: JSON.stringify({ provider, shared }) }),
  updateMailbox: (mid, fields) => sendRequest(`/mailbox/${encodeURIComponent(mid)}`, { method: "PATCH", body: JSON.stringify(fields) }),
  mailboxLabels: (mid) => sendRequest(`/mailbox/${encodeURIComponent(mid)}/labels`),
  syncMailbox: (mid) => sendRequest(`/mailbox/${encodeURIComponent(mid)}/sync`, { method: "POST" }),
  disconnectMailbox: (mid) => sendRequest(`/mailbox/${encodeURIComponent(mid)}`, { method: "DELETE" }),
  // through mail_transport: the person's connected mailbox (a draft or a send, Settings → Mail), else the control
  // plane's mailer; 501 on a self-hosted workspace with neither
  sendRfiEmail: (id, rfiId, body) => sendRequest(`/projects/${id}/rfi/${rfiId}/send`, { method: "POST", body: JSON.stringify(body) }),
  sendRfiPackageEmail: (id, body) => sendRequest(`/projects/${id}/rfi-package/send`, { method: "POST", body: JSON.stringify(body) }),
  // Decisions — cited multiple-choice questions (backend/questions_api.py)
  listQuestions: (id) => sendRequest(`/projects/${id}/questions`),
  // the canvas Scope panel: the indexed schedules filed by trade (backend/scope_tables.py); Plan Indexer only
  scopeTables: (id) => sendRequest(`/projects/${id}/scope-tables`),
  raiseQuestion: (id, body, baseRev) => sendRequest(`/projects/${id}/questions`, { method: "POST", body: modelBody(body, baseRev) }),
  answerQuestion: (id, qid, body, baseRev) => sendRequest(`/projects/${id}/questions/${encodeURIComponent(qid)}`, { method: "PATCH", body: modelBody(body, baseRev) }),
  deleteQuestion: (id, qid, baseRev) => sendRequest(`/projects/${id}/questions/${encodeURIComponent(qid)}`, { ...modelHeaders(baseRev), method: "DELETE" }),
  // "Send as RFI": a person makes an RFI draft from a Decision (backend/questions_api.py send_as_rfi)
  sendQuestionAsRfi: (id, qid, body = {}) => sendRequest(`/projects/${id}/questions/${encodeURIComponent(qid)}/rfi`, { method: "POST", body: JSON.stringify(body) }),
  questionsMarkdownUrl: (id) => `/api/projects/${id}/questions/export.md`,
  trainingCorrection: (id, body) => sendRequest(`/projects/${id}/training`, { method: "POST", body: JSON.stringify(body) }),
  buildRfq: (id, baseRev) => sendRequest(`/projects/${id}/rfq`, { ...modelHeaders(baseRev), method: "POST" }),
  patchRfq: (id, patch, baseRev) => sendRequest(`/projects/${id}/rfq`, { method: "PATCH", body: modelBody(patch, baseRev) }),
  // sent from the company's mail service when the company turned it on (Settings → Mail); 403 otherwise
  sendRfq: (id, body) => sendRequest(`/projects/${id}/rfq/send`, { method: "POST", body: JSON.stringify(body) }),
  vendors: () => sendRequest(`/vendors`),
  siteWalk: (id, baseRev) => sendRequest(`/projects/${id}/site-walk`, { ...modelHeaders(baseRev), method: "POST" }),
  exportVersion: (id, baseRev) => sendRequest(`/projects/${id}/export`, { ...modelHeaders(baseRev), method: "POST" }),
  // Project archive (.otk): the whole job — plans, takeoff, facts — as one portable file
  // (OpenTakeoff's format, so a job moves between tenants, self-hosting and OpenTakeoff)
  downloadArchive: (id) => download(`/projects/${id}/archive`, "project.otk"),
  importArchive: async (file) => {
    const form = new FormData();
    form.append("file", file, file.name);
    const res = await authedFetch("/api/projects/import-archive", { method: "POST", body: form });
    const b = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(errorMessage(b.detail, res.statusText));
    return b;
  },
  // A Bluebeam Revu Markups List (or a PlanSwift / On-Screen Takeoff Name-Qty-Unit report, CSV or Excel) onto one project:
  // without commit it only says what it would add (backend bluebeam_import.py); undo removes exactly what an import added.
  importMarkups: async (id, file, { commit = false, onConflict = "skip" } = {}) => {
    const form = new FormData();
    form.append("file", file, file.name);
    form.append("commit", commit ? "true" : "false");
    form.append("on_conflict", onConflict);
    const res = await authedFetch(`/api/projects/${id}/import/bluebeam-markups`, { method: "POST", body: form });
    const b = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(errorMessage(b.detail, res.statusText));
    return b;
  },
  undoMarkupsImport: (id, importId) => sendRequest(`/projects/${id}/import/bluebeam-markups/${importId}`, { method: "DELETE" }),
  // Import projects (backend oss_import.py): .otkx browser backup, .otk, .takeoff.json, .otprofile or a Drive project
  // folder. previewImport stages the upload and returns what will land (nothing written); commitImport writes it.
  previewImport: async (files) => {
    const form = new FormData();
    for (const f of files) {
      form.append("files", f, f.name);
      form.append("paths", f.webkitRelativePath || f.name);
    }
    const res = await authedFetch("/api/project-import/preview", { method: "POST", body: form });
    const b = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(errorMessage(b.detail, res.statusText));
    return b;
  },
  commitImport: (token, { projects, library = true, applyLibrary } = {}) =>
    sendRequest(`/project-import/commit`, { method: "POST", body: JSON.stringify({ token, library, ...(projects ? { projects } : {}), ...(applyLibrary ? { apply_library: applyLibrary } : {}) }) }),
  cancelImport: (token) => sendRequest(`/project-import/${token}`, { method: "DELETE" }),
  // Restore from a backup (backend workspace_restore.py): a "Download everything" zip, previewed then restored, never overwriting
  restorePreview: async (file) => {
    const form = new FormData();
    form.append("file", file, file.name);
    const res = await authedFetch("/api/workspace/restore/preview", { method: "POST", body: form });
    const b = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(errorMessage(b.detail, res.statusText));
    return b;
  },
  restoreCommit: (token, projects, company) => sendRequest(`/workspace/restore/commit`, { method: "POST", body: JSON.stringify({ token, projects, company }) }),
  restorePreviewCloud: (backupId) => sendRequest(`/workspace/restore/preview-cloud`, { method: "POST", body: JSON.stringify({ backup_id: backupId }) }),
  downloadCloudBackup: (id, name) => download(`/workspace/cloud-backup/${id}/download`, name || "backup.zip"),
  cloudBackupStatus: () => sendRequest(`/workspace/cloud-backup`),
  folderBackup: () => sendRequest("/folder-backup"),
  folderBackupSave: (body) => sendRequest("/folder-backup", { method: "PUT", body: JSON.stringify(body) }),
  folderBackupRun: () => sendRequest("/folder-backup/run", { method: "POST" }),
  cloudBackupRun: () => sendRequest(`/workspace/cloud-backup/run`, { method: "POST" }),
  restoreCancel: (token) => sendRequest(`/workspace/restore/${token}`, { method: "DELETE" }),
  restoreHeldShapes: (id) => sendRequest(`/projects/${id}/import/restore-held`, { method: "POST" }),
  exportBidSheet: (id, opts) => exportedAs("estimate_export_format", "xlsx", download(`/projects/${id}/bidsheet`, "Bid sheet.xlsx", opts)),
  // The proposal is the client document only when the readiness gate is clear; otherwise the server returns the
  // watermarked Internal draft (draft: true asks for it regardless). Resolves to { name, document }.
  // "proposal:download" tells a watcher (the setup guide's last step) a proposal was saved; the preview's fetch of the same
  // path is not one (ot:api events carry no query string, so they can't tell the two apart)
  exportProposal: (id, format = "pdf", { draft = false, open = [] } = {}) => download(`/projects/${id}/proposal?format=${format}${draft ? "&draft=1" : ""}${openParam(draft, open)}`, `Proposal.${format}`)
    .then((r) => { appAction("proposal:download", { format, draft: !!draft }); return r; }),
  // view "estimate": the Estimate spreadsheet (estimator columns); "data": every field, for integrations
  exportTakeoff: (id, format = "xlsx", prices = "none", { view = "data", internal = false, ...opts } = {}) => exportedAs(view === "estimate" ? "estimate_export_format" : "quantities_exported", format,
    download(`/projects/${id}/exports/takeoff.${format}?prices=${prices}&view=${view}${internal ? "&internal=1" : ""}`, view === "estimate" ? `Estimate.${format}` : `Takeoff data.${format}`, opts)),
  exportBidSummary: (id, format = "pdf", opts) => exportedAs("estimate_export_format", format, download(`/projects/${id}/exports/bid-summary?format=${format}`, `Bid summary.${format}`, opts)),
  exportAccounting: (id, profile = "generic", format = "csv", opts) => download(`/projects/${id}/exports/accounting?profile=${profile}&format=${format}`, `Budget-${profile}.${format}`, opts),
  // client readiness (backend bid_gate.py): the open items every client document and Send run
  clientReadiness: (id) => sendRequest(`/projects/${id}/client-readiness`),
  proposalLayout: (id) => sendRequest(`/projects/${id}/proposal-layout`),
  saveProposalLayout: (id, body) => sendRequest(`/projects/${id}/proposal-layout`, { method: "PUT", body: JSON.stringify(body) }),
  // the in-project preview: the proposal exactly as an export renders it now (HTML; client or Internal draft)
  proposalPreview: async (id) => {
    const res = await fetchFile(`/projects/${id}/proposal?format=html&inline=1`);
    return { html: await res.text(), document: res.headers.get("X-OTP-Document") || "" };
  },
  // the send step's preview: the exact file Send would attach (client=1: an admin's override preview)
  proposalAttachment: (id, key, { client = false } = {}) => fileUrl(`/projects/${id}/proposal/attachment/${key}${client ? "?client=1" : ""}`),
  createAcceptLink: (id) => sendRequest(`/projects/${id}/accept-link`, { method: "POST" }),
  // the takeoff room by room (backend room_export.py): every accepted shape, plus totals per condition and per sheet
  exportRooms: (id, format = "xlsx") => exportedAs("quantities_exported", format, download(`/projects/${id}/exports/rooms.${format}`, `Takeoff by room.${format}`)),
  // the marked takeoff set as a saved PDF (the canvas's own export renders the same file)
  downloadMarkedSet: (id) => download(`/projects/${id}/canvas/export`, "Marked set.pdf"),
  // CAD: one .dxf for one sheet, a .zip of per-sheet drawings for several (main.py canvas/dxf)
  exportDxf: (id) => exportedAs("quantities_exported", "dxf", download(`/projects/${id}/canvas/dxf`, "Takeoff.dxf")),
  exportProposalHtml: (id, { draft = false, open = [] } = {}) => download(`/projects/${id}/proposal?format=html${draft ? "&draft=1" : ""}${openParam(draft, open)}`, "Proposal.html"),
  accountingPreset: (profile) => sendRequest(`/library/accounting-presets/${profile}`),
  saveAccountingPreset: (profile, preset) => sendRequest(`/library/accounting-presets/${profile}`, { method: "PUT", body: JSON.stringify(preset) }),
  // Company Library — bid sheets, estimate/proposal/RFI templates (library_api.py)
  library: () => sendRequest("/library"),
  verificationArtifact: (projectId, reference) => sendRequest(`/projects/${encodeURIComponent(projectId)}/verification-artifacts/${encodeURIComponent(reference)}`),
  assemblyStarters: () => sendRequest("/library/assembly-starters"),
  libraryTemplates: (kind) => sendRequest(`/library/templates/${kind}`),
  // schedules to conditions: "rows reading like this are priced with that assembly" (backend/schedule_assemblies.py)
  saveScheduleMap: (body) => sendRequest("/library/schedule-maps", { method: "POST", body: JSON.stringify(body) }),
  costbook: () => sendRequest("/library/costbook"),
  costbookBulkAdjust: (body) => sendRequest("/library/costbook/bulk-adjust", { method: "POST", body: JSON.stringify(body) }),
  costbookGridPreview: (body) => sendRequest("/library/costbook/grid/preview", { method: "POST", body: JSON.stringify(body) }),
  costbookGridCommit: (previewId) => sendRequest("/library/costbook/grid/commit", { method: "POST", body: JSON.stringify({ preview_id: previewId }) }),
  costbookPut: (kind, itemId, row) => sendRequest(`/library/costbook/${kind}/${itemId}`, { method: "PUT", body: JSON.stringify(row) }),
  costbookDelete: (kind, itemId) => sendRequest(`/library/costbook/${kind}/${itemId}`, { method: "DELETE" }),
  // the setup sheets' one model (backend/company_setup.py): sheets, checklist, progress, sample kits, live examples
  companySetup: () => sendRequest("/company/setup"),
  companySetupProgress: (sheet, action) => sendRequest("/company/setup/progress", { method: "POST", body: JSON.stringify({ sheet, action }) }),
  companySetupChecklist: (dismissed) => sendRequest("/company/setup/checklist", { method: "POST", body: JSON.stringify({ dismissed }) }),
  sampleKitAdd: (trades) => sendRequest("/company/setup/sample-kit", { method: "POST", body: JSON.stringify({ trades }) }),
  sampleKitRemove: () => sendRequest("/company/setup/sample-kit", { method: "DELETE" }),
  setupTradePreview: () => sendRequest("/company/setup/trade-preview"),
  markupExample: (values, material = 6000, labor = 4000) => sendRequest("/company/setup/markup-example", { method: "POST", body: JSON.stringify({ values, material, labor }) }),
  // company setup: what an old proposal or estimate states (markups, standard language); saves nothing (setup_import.py)
  setupImport: async (file) => {
    const form = new FormData(); form.append("file", file);
    const res = await authedFetch("/api/company/setup/import", { method: "POST", body: form });
    if (!res.ok) throw new Error(errorMessage((await res.json().catch(() => ({}))).detail, "The file could not be read"));
    return res.json();
  },
  costbookImportOptions: async (file, sheet, kind) => {
    const form = new FormData(); form.append("file", file);
    if (sheet) form.append("sheet", sheet);
    if (kind) form.append("kind", kind);
    const res = await authedFetch("/api/library/costbook/import/options", { method: "POST", body: form });
    if (!res.ok) throw new Error(errorMessage((await res.json().catch(() => ({}))).detail, "Workbook could not be read"));
    return res.json();
  },
  costbookPreview: async (kind, file, mapping, options = {}) => {
    const form = new FormData(); form.append("file", file); form.append("kind", kind);
    if (mapping) form.append("mapping", JSON.stringify(mapping));
    if (options.sheet) form.append("sheet", options.sheet);
    form.append("header_row", String(options.header_row ?? 1));
    if (options.resolutions) form.append("resolutions", JSON.stringify(options.resolutions));
    const res = await authedFetch("/api/library/costbook/import/preview", { method: "POST", body: form });
    if (!res.ok) throw new Error(errorMessage((await res.json().catch(() => ({}))).detail, "Import failed"));
    return res.json();
  },
  costbookCommit: (previewId, opts = {}) => sendRequest("/library/costbook/import/commit", { method: "POST", body: JSON.stringify({ preview_id: previewId, ...opts }) }),
  // the Library's import batches, roll-back, saved supplier mappings, price history, usage and tags (backend/costbook_review.py)
  costbookBatches: () => sendRequest("/library/costbook/imports"),
  costbookRollback: (previewId) => sendRequest(`/library/costbook/imports/${previewId}/rollback`, { method: "POST", body: "{}" }),
  costbookDeleteMapping: (profileId) => sendRequest(`/library/costbook/mappings/${profileId}`, { method: "DELETE" }),
  costbookHistory: (kind, itemId) => sendRequest(`/library/costbook/history/${kind}/${itemId}`),
  costbookUsage: () => sendRequest("/library/costbook/usage"),
  costbookTags: (body) => sendRequest("/library/costbook/tags", { method: "POST", body: JSON.stringify(body) }),
  pricingExample: (body) => sendRequest("/library/pricing/example", { method: "POST", body: JSON.stringify(body) }),
  // My conditions — the company's reusable conditions (backend/condition_library.py)
  libraryConditions: (trade = "") => sendRequest(`/library/conditions${trade ? `?trade=${encodeURIComponent(trade)}` : ""}`),
  librarySaveCondition: (body) => sendRequest("/library/conditions", { method: "POST", body: JSON.stringify(body) }),
  libraryUpdateCondition: (cid, body) => sendRequest(`/library/conditions/${cid}`, { method: "PUT", body: JSON.stringify(body) }),
  libraryDeleteCondition: (cid) => sendRequest(`/library/conditions/${cid}`, { method: "DELETE" }),
  libraryWasteDefaultCount: (fromPct) => sendRequest(`/library/conditions/waste-default?from_pct=${encodeURIComponent(fromPct)}`),
  libraryWasteDefaultApply: (fromPct, toPct) => sendRequest("/library/conditions/waste-default", { method: "POST", body: JSON.stringify({ from_pct: fromPct, to_pct: toPct }) }),
  libraryWasteDefaultUndo: (ids, fromPct, toPct) => sendRequest("/library/conditions/waste-default/undo", { method: "POST", body: JSON.stringify({ ids, from_pct: fromPct, to_pct: toPct }) }),
  libraryConditionsFromItemsPreview: (body) => sendRequest("/library/conditions/from-items/preview", { method: "POST", body: JSON.stringify(body) }),
  libraryConditionsFromItems: (body) => sendRequest("/library/conditions/from-items", { method: "POST", body: JSON.stringify(body) }),
  // .otprofile estimator profiles <-> the company library (backend/otprofile.py): merge only, never replace
  libraryProfileExport: (name = "") => download(`/library/otprofile${name ? `?name=${encodeURIComponent(name)}` : ""}`, "company-library.otprofile"),
  libraryProfilePreview: (profile, trade = "") => sendRequest("/library/otprofile/preview", { method: "POST", body: JSON.stringify({ profile, trade }) }),
  libraryProfileImport: (profile, trade = "", materials = {}) => sendRequest("/library/otprofile/import", { method: "POST", body: JSON.stringify({ profile, trade, materials }) }),
  libraryConditionsFromAssemblies: (assemblyIds) => sendRequest("/library/conditions/from-assemblies", { method: "POST", body: JSON.stringify(assemblyIds ? { assembly_ids: assemblyIds } : {}) }),
  // the price-list import's "Look up manufacturer coverage" (backend/coverage_api.py; metered search on manufacturer sites)
  coverageLookup: (body) => sendRequest("/library/coverage-lookup", { method: "POST", body: JSON.stringify(body) }),
  costbookCorrectPreview: (previewId, itemId, fields) => sendRequest(`/library/costbook/import/${previewId}/rows/${itemId}`, { method: "POST", body: JSON.stringify({ fields }) }),
  // Company files handed to the assistant (backend/library_intake.py): uploaded in order, 4 MB a piece, then read
  // server-side; the model only ever sees the summary. onBytes(sent, total) reports progress.
  libraryIntakeUpload: async (file, onBytes = () => {}) => {
    const CHUNK = 4 * 1024 * 1024;
    const uid = (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}${Math.random()}`).replace(/[^a-f0-9]/gi, "").toLowerCase().padEnd(32, "0").slice(0, 32);
    let meta = null;
    for (let offset = 0; offset < file.size || (offset === 0 && !meta); offset += CHUNK) {
      const form = new FormData();
      form.append("upload_id", uid); form.append("offset", String(offset)); form.append("total", String(file.size));
      form.append("filename", file.name || "company-file"); form.append("chunk", file.slice(offset, offset + CHUNK), "chunk");
      let res = null;
      for (let attempt = 1; attempt <= 3; attempt++) {
        try { res = await authedFetch("/api/library/intake/chunks", { method: "POST", body: form }); } catch { res = null; }
        if (res && res.status < 500) break;
        await new Promise((r) => setTimeout(r, 800 * attempt));
      }
      if (!res) throw new Error("The upload stopped — check the connection and attach the file again.");
      if (!res.ok) throw new Error(errorMessage((await res.json().catch(() => ({}))).detail, "That file couldn't be uploaded"));
      meta = await res.json();
      onBytes(Math.min(file.size, offset + CHUNK), file.size);
      if (file.size === 0) break;
    }
    return meta;
  },
  libraryIntake: (intakeId) => sendRequest(`/library/intake/${intakeId}`),
  libraryIntakeImport: (intakeId, previewId) => sendRequest(`/library/intake/${intakeId}/import`, { method: "POST", body: JSON.stringify({ preview_id: previewId }) }),
  libraryIntakeAddAssembly: (intakeId, index) => sendRequest(`/library/intake/${intakeId}/assemblies/${index}/add`, { method: "POST", body: "{}" }),
  // The Library drop box (backend/library_drop.py, docs/library-import/design.md): files already uploaded through
  // libraryIntakeUpload are read into one drop record; nothing is written until libraryDropAccept.
  libraryDrop: (intakeIds) => sendRequest("/library/drop", { method: "POST", body: JSON.stringify({ intake_ids: intakeIds }) }),
  libraryDropGet: (id) => sendRequest(`/library/drop/${id}`),
  libraryDropRows: (id, changes) => sendRequest(`/library/drop/${id}/rows`, { method: "POST", body: JSON.stringify({ changes }) }),
  libraryDropLearned: (id, use, dropWording) => sendRequest(`/library/drop/${id}/learned`, { method: "POST", body: JSON.stringify(dropWording ? { use, drop_wording: dropWording } : { use }) }),
  libraryDropAi: (id, files) => sendRequest(`/library/drop/${id}/read-with-ai`, { method: "POST", body: JSON.stringify(files ? { files } : {}) }),
  libraryDropAccept: (id) => sendRequest(`/library/drop/${id}/accept`, { method: "POST", body: "{}" }),
  libraryDropUndo: (id) => sendRequest(`/library/drop/${id}/undo`, { method: "POST", body: "{}" }),
  libraryDropRateCompany: (id, file, company) => sendRequest(`/library/drop/${id}/rate-company`, { method: "POST", body: JSON.stringify({ file, company }) }),
  libraryDrops: ({ open = false } = {}) => sendRequest(`/library/drops${open ? "?open=1" : ""}`),
  libraryDropCancel: (id) => sendRequest(`/library/drop/${id}/cancel`, { method: "POST", body: "{}" }),
  // "Share with your company": the price pack (.otprices) a colleague drops into the same box
  pricePackUrl: () => "/library/price-pack",
  libraryPricePack: () => download("/library/price-pack", "company-prices.otprices"),
  // Pricing where the gap is (Estimate tab): a labor price from one sentence, a typed price remembered, close items
  laborSentence: (text) => sendRequest("/library/labor-sentence", { method: "POST", body: JSON.stringify({ text }) }),
  rememberPrice: (body) => sendRequest("/library/remember-price", { method: "POST", body: JSON.stringify(body) }),
  similarItems: ({ name = "", unit = "", category = "", limit = 3 } = {}) =>
    sendRequest(`/library/similar?${new URLSearchParams({ name, unit, category, limit: String(limit) })}`),
  // "Build from your prices": assemblies and conditions proposed from the Library's items (backend/library_assemblies.py)
  libraryBuild: ({ dropId = "", trades = "" } = {}) => sendRequest(`/library/build${dropId || trades ? `?${new URLSearchParams({ ...(dropId ? { drop_id: dropId } : {}), ...(trades ? { trades } : {}) })}` : ""}`),
  libraryBuildSave: (picks) => sendRequest("/library/build", { method: "POST", body: JSON.stringify({ picks }) }),
  // the company's setup: the assemblies it prices, built by AI from its own items, parts confirmed once and remembered
  librarySetup: () => sendRequest("/library/setup"),
  librarySetupPut: (patch) => sendRequest("/library/setup", { method: "PUT", body: JSON.stringify(patch) }),
  librarySetupBuild: (assemblies) => sendRequest("/library/setup/build", { method: "POST", body: JSON.stringify(assemblies ? { assemblies } : {}) }),
  librarySetupParts: (choices) => sendRequest("/library/setup/parts", { method: "POST", body: JSON.stringify({ choices }) }),
  librarySetupSave: (assemblies) => sendRequest("/library/setup/save", { method: "POST", body: JSON.stringify({ assemblies }) }),
  librarySetupChat: (assembly, message, history = []) => sendRequest("/library/setup/chat", { method: "POST", body: JSON.stringify({ assembly, message, history }) }),
  libraryDropSort: (id) => sendRequest(`/library/drop/${id}/sort`, { method: "POST", body: "{}" }),
  libraryUploadBidsheet: async (file, name = "") => {
    const form = new FormData();
    form.append("file", file, file.name);
    form.append("name", name);
    const res = await authedFetch(`/api/library/bidsheets`, { method: "POST", body: form });
    if (!res.ok) throw new Error(errorMessage((await res.json().catch(() => ({}))).detail, "upload failed"));
    return res.json();
  },
  libraryBidsheet: (sid) => sendRequest(`/library/bidsheets/${sid}`),
  libraryRenameBidsheet: (sid, name) => sendRequest(`/library/bidsheets/${sid}`, { method: "PATCH", body: JSON.stringify({ name }) }),
  libraryDeleteBidsheet: (sid) => sendRequest(`/library/bidsheets/${sid}`, { method: "DELETE" }),
  libraryPreviewBidsheet: (sid, sheet) => sendRequest(`/library/bidsheets/${sid}/preview${sheet ? `?sheet=${encodeURIComponent(sheet)}` : ""}`),
  libraryDownloadBidsheet: (sid, name) => download(`/library/bidsheets/${sid}/download`, name || "Bid sheet.xlsx"),
  librarySaveMapping: (sid, mapping) => sendRequest(`/library/bidsheets/${sid}/mapping`, { method: "PUT", body: JSON.stringify(mapping) }),
  librarySetDefault: (kind, itemId) => sendRequest("/library/defaults", { method: "POST", body: JSON.stringify({ kind, id: itemId }) }),
  libraryDownloadTemplate: (kind, tid) => download(`/library/template-files/${kind}/${tid}`, `${kind}-template.json`),
  libraryImportTemplate: async (kind, file, preview = true) => {
    const form = new FormData(); form.append("file", file); form.append("preview", String(preview));
    const res = await authedFetch(`/api/library/template-files/${kind}`, { method: "POST", body: form });
    if (!res.ok) throw new Error(errorMessage((await res.json().catch(() => ({}))).detail, "Template import failed"));
    return res.json();
  },
  libraryCreateTemplate: (kind, body) => sendRequest(`/library/templates/${kind}`, { method: "POST", body: JSON.stringify(body) }),
  librarySaveTemplate: (kind, tid, body) => sendRequest(`/library/templates/${kind}/${tid}`, { method: "PUT", body: JSON.stringify(body) }),
  // where a Library assembly is used, and re-applying it to those conditions (backend/assembly_uses.py)
  libraryAssemblyUses: (tid) => sendRequest(`/library/templates/assembly/${encodeURIComponent(tid)}/uses`),
  libraryUpdateAssemblyUses: (tid) => sendRequest(`/library/templates/assembly/${encodeURIComponent(tid)}/update-uses`, { method: "POST" }),
  libraryDeleteTemplate: (kind, tid) => sendRequest(`/library/templates/${kind}/${tid}`, { method: "DELETE" }),
  libraryPreviewTemplate: (kind, body) => sendRequest(`/library/preview/${kind}`, { method: "POST", body: JSON.stringify(body) }),
  projectLibrary: (id) => sendRequest(`/projects/${id}/library`),
  setProjectLibrary: (id, fields) => sendRequest(`/projects/${id}/library`, { method: "PUT", body: JSON.stringify(fields) }),
  estimateTemplatePreview: (id, templateId) => sendRequest(`/projects/${id}/estimate-template/preview`, { method: "POST", body: JSON.stringify({ template_id: templateId }) }),
  estimateTemplateApply: (id, templateId, baseRev) => estimateReq("/projects/" + id + "/estimate-template/apply", { template_id: templateId }, "POST", baseRev),
  exportRfiDocument: (id, rfiId) => download(`/projects/${id}/rfi/${rfiId}/document`, "RFI.pdf"),
  exportRfiPackageDocument: (id) => download(`/projects/${id}/rfi-package/document`, "RFIs.pdf"),
  exportConditionReport: (id) => exportedAs("quantities_exported", "xlsx", download(`/projects/${id}/condition-report`, "Condition Report.xlsx")),
  shareLink: (id) => sendRequest(`/projects/${id}/share-link`, { method: "POST" }),
  acceptBid: (id, awardTotal) => sendRequest(`/projects/${id}/accept-bid`, {
    method: "POST",
    body: JSON.stringify({ award_total: awardTotal ?? null }),
  }),
  setProjectStatus: (id, status, extra = {}) => sendRequest(`/projects/${id}/status`, { method: "POST", body: JSON.stringify({ status, ...extra }) }),
  projectInfoFromPlans: (id) => sendRequest(`/projects/${id}/project-info/from-plans`),
  markSubmitted: (id, body = {}) => sendRequest(`/projects/${id}/mark-submitted`, { method: "POST", body: JSON.stringify(body) }),
  setBidDate: (id, bid_due_date) => sendRequest(`/projects/${id}/bid-date`, { method: "POST", body: JSON.stringify({ bid_due_date }) }),
  addConditionFromSchedule: (id, body) => sendRequest(`/projects/${id}/canvas/add-condition`, { method: "POST", body: JSON.stringify(body) }),
  removeConditionFromSchedule: (id, body) => sendRequest(`/projects/${id}/canvas/remove-condition`, { method: "POST", body: JSON.stringify(body) }),
  readiness: (id) => sendRequest(`/projects/${id}/readiness`),
  crossReference: (id) => sendRequest(`/projects/${id}/cross-reference`),
  provenance: (id, { scope_item, risk } = {}) =>
    sendRequest(`/projects/${id}/provenance?${scope_item ? `scope_item=${encodeURIComponent(scope_item)}` : ""}${risk ? `risk=${encodeURIComponent(risk)}` : ""}`),
  sendFeedback: (body) => sendRequest("/feedback", { method: "POST", body: JSON.stringify(body) }),
  announcements: () => sendRequest("/announcements"),
  ackAnnouncement: (id) => sendRequest(`/announcements/${id}/ack`, { method: "POST" }),
  createAnnouncement: (body) => sendRequest("/announcements", { method: "POST", body: JSON.stringify(body) }),
  listFeedback: () => sendRequest("/feedback"),
  setFeedbackStatus: (itemId, status) => sendRequest(`/feedback/${itemId}`, { method: "PATCH", body: JSON.stringify({ status }) }),
  listVersions: (id) => sendRequest(`/projects/${id}/versions`),
  // Chunked upload: slice each file into pieces that fit through Cloudflare.
  // Surfaces the real error, never a blank "upload failed". Reports real byte
  // progress across the whole batch:
  // onProgress({file,fileIndex,fileCount,chunk,chunks,loaded,total,pct}).
  //
  // CHUNK is sized by TIME, not by the 100MB body cap. Cloudflare aborts a request
  // that stays open ~100s (524), so the ceiling on one chunk is whatever the
  // estimator's upstream can push in well under that — not what the proxy will
  // accept in principle. Measured from a jobsite connection: 142KB/s upstream, so
  // 100s buys ~14MB. The old 80MB chunk was therefore unreachable: a 48MB planset
  // went as ONE request, died at 524 after 18MB, and never uploaded at all.
  // 4MB ≈ 30s there, and still fits under 100s down to ~45KB/s. On a fast office
  // line the extra round trips cost milliseconds each, so the small chunk is free
  // where it is not needed and the difference between working and not where it is.
  // `signal` (optional AbortSignal): Cancel stops the chunk in flight and the rest; the session keeps the chunks that
  // landed, so uploading the same File again resumes after them.
  // One call is one upload batch: plans_uploaded is sent once for it, unless the caller sums several calls into its own batch
  // (batchEvent: false; lib/uploadEvents.js).
  uploadDocuments: async (id, fileList, onProgress, documentType = null, { signal = null, batchEvent = true } = {}) => {
    // The sample project keeps the plan set it ships with: plans uploaded there were listed but never read, so their
    // sheets never joined the set and the Assistant said they were not in it (customer 2026-12-05). They start a project
    // of their own, named after the first file; the result's project_id names it and from_sample says the app moved them.
    if (id === SAMPLE_UPLOAD_PROJECT) {
      const first = Array.from(fileList || [])[0];
      const name = keepAcronyms(String(first?.name || "").replace(/\.[^.]+$/, "").replace(/[_-]+/g, " ").trim()) || "My plans";
      const rec = await api.createProject({ name });
      track("project_source_chosen", { source: "sample", has_files: true });   // analytics: the sample project's plans start a project of their own
      const r = await api.uploadDocuments(rec.id, fileList, onProgress, documentType, { signal, batchEvent });
      // nothing stored (a text file renamed .pdf, an empty file): the project named after it goes again, and the caller
      // says why (lib/uploadRefusals.js) instead of opening an empty project called "Fake" (live test 80)
      if (!(Number(r?.added) > 0)) { api.deleteProject(rec.id).catch(() => {}); return r; }
      return { ...r, project_id: rec.id, from_sample: true };
    }
    const release = guardUnload();   // closing the tab mid-upload loses the unsent chunks
    try {
      const CHUNK = 4 * 1024 * 1024;
      const TRIES = 3;   // a slow link turns one planset into many requests; one blip must not lose them all
      const files = Array.from(fileList);
      const grandTotal = files.reduce((s, f) => s + f.size, 0) || 1; // bytes across all files
      let uploadedBase = 0; // bytes fully sent before the current chunk
      const emit = (f, fi, i, total, loaded) => onProgress?.({
        file: f.name, fileIndex: fi, fileCount: files.length, chunk: i + 1, chunks: total,
        loaded, total: grandTotal, pct: Math.min(100, Math.round((loaded / grandTotal) * 100)),
      });
      let last = null;
      const batch = createUploadBatch();   // analytics: the files the server stored and their pages, across this call
      const revised = [];   // CO-1: each file's final chunk may report plan revisions — keep them all
      const skipped = [];   // files the server named and did not store (a DWG, a drawing it could not read)
      for (let fi = 0; fi < files.length; fi++) {
        const f = files[fi];
        const total = Math.max(1, Math.ceil(f.size / CHUNK));
        let projects = uploadSessions.get(f);
        if (!projects) { projects = new Map(); uploadSessions.set(f, projects); }
        const sessionKey = `${id}:${documentType || ''}`;
        let session = projects.get(sessionKey);
        if (!session) {
          session = { uid: `${Date.now()}-${fi}-${Math.random().toString(36).slice(2, 10)}`, next: 0 };
          projects.set(sessionKey, session);
        }
        const uid = session.uid;
        uploadedBase += Math.min(f.size, session.next * CHUNK);
        for (let i = session.next; i < total; i++) {
          const blob = f.slice(i * CHUNK, Math.min(f.size, (i + 1) * CHUNK));
          const form = new FormData();
          form.append("upload_id", uid);
          form.append("name", f.name);
          form.append("index", String(i));
          form.append("total", String(total));
          form.append("chunk", blob, "chunk");
          if (documentType) form.append('document_type',documentType);
          // Re-sending a chunk is idempotent server-side (it rewrites {index}.part),
          // so a transport failure or an edge 5xx is safe to retry. A 4xx is not —
          // an expired session or a rejected file will fail the same way forever.
          let res, lastErr = null;
          for (let attempt = 1; attempt <= TRIES; attempt++) {
            try {
              res = await xhrUpload(`/api/projects/${id}/upload-chunk`, form,
                (loaded) => emit(f, fi, i, total, uploadedBase + loaded), signal);
            } catch (e) {
              if (e.reason === "cancelled") throw e;
              lastErr = e; res = null;
            }
            if (res?.ok) break;
            if (res && res.status < 500) break;              // real refusal — report it, do not retry
            if (attempt < TRIES) {
              emit(f, fi, i, total, uploadedBase);           // rewind the bar to the last landed chunk
              await new Promise((r) => setTimeout(r, 1000 * attempt));
            }
          }
          if (!res) {
            const mb = Math.round(uploadedBase / 1048576);
            const got = mb > 0 ? ` after ${mb}MB` : "";
            if (lastErr?.reason === "stalled") {
              throw new Error(`Upload of "${f.name}" stalled${got} — nothing moved for 90s across ${TRIES} tries. Check your connection and re-drop the file.`);
            }
            if (lastErr?.reason === "no-response") {
              throw new Error(`"${f.name}" finished sending but the server never answered. Retry to check completion without sending the earlier parts again.`);
            }
            throw new Error(`Network error uploading "${f.name}"${got} — check your connection and retry.`);
          }
          // The server refused this file in words ("A101.pdf: this PDF is cut off or damaged…", a 422 for an upload of only
          // files that do not open): it is named with its reason like any skipped file, and the next file still uploads.
          // Thrown, it stopped every file after it and offered "Retry upload", which can never help (integration 2026-11-20).
          if (res.status === 422 && i + 1 === total && typeof res.json?.detail === "string" && res.json.detail.startsWith(`${f.name}: `)) {
            projects.delete(sessionKey);
            skipped.push({ name: f.name, reason: res.json.detail.slice(f.name.length + 2), unreadable: true, code: res.json.code || "unreadable_pdf" });
            uploadedBase += blob.size;
            emit(f, fi, i, total, uploadedBase);
            break;
          }
          if (!res.ok) {
            if (res.status === 400 || res.status === 409) projects.delete(sessionKey);
            const rawDetail = res.json?.detail;
            let detail = errorMessage(rawDetail, "");
            if (res.status === 413) detail = `"${f.name}" was rejected as too large even after chunking — tell your OpenTakeoff admin.`;
            if (res.status === 401) detail = "Your session expired — refresh the page and log in again.";
            // 524/504: the edge gave up waiting. With a 4MB chunk this means the
            // connection is slower than ~45KB/s, not that the file is too big.
            if (res.status === 524 || res.status === 504) {
              detail = `"${f.name}" timed out at the proxy on a 4MB piece — the connection is too slow to upload right now. Try again on a faster connection.`;
            }
            throw new Error(detail || `Upload failed for "${f.name}" (HTTP ${res.status}).`);
          }
          if (i + 1 === total && res.json?.done !== true) {
            throw new Error(`Upload of "${f.name}" was not confirmed. Retry to check completion.`);
          }
          session.next = i + 1;
          uploadedBase += blob.size;
          emit(f, fi, i, total, uploadedBase); // snap to the chunk boundary when it lands
          if (i + 1 === total) {
            projects.delete(sessionKey);
            last = res.json;
            batch.add(res.json);
            if (Array.isArray(res.json?.revised)) revised.push(...res.json.revised);
            if (Array.isArray(res.json?.skipped)) skipped.push(...res.json.skipped);
          }
        }
      }
      if (documentType === 'specification' && typeof window !== 'undefined')
        window.dispatchEvent(new CustomEvent('otp:specifications-uploaded',{detail:{projectId:id}}));
      if (batchEvent && batch.count()) track("plans_uploaded", batch.props());
      return { ...(last || { added: 0, source_files: [] }), revised, skipped, ...batch.sums() };
    } finally { release(); }
  },
  // Takeoff canvas (Phase 0 spike)
  floorPreview: (id) => sendRequest(`/projects/${id}/canvas/floor-preview`),
  floorModelStatus: (id, sheet) => sendRequest(`/projects/${id}/floor-model?sheet_id=${encodeURIComponent(sheet)}`),
  floorJobProgress: (id, job) => sendRequest(`/projects/${id}/floor-model/jobs/${encodeURIComponent(job)}`),
  processFloorSheet: (id, sheet) => sendRequest(`/projects/${id}/floor-model`, { method: "POST", body: JSON.stringify({ sheet_id: sheet }) }),
  floorCvStatus: (id, sheet) => sendRequest(`/projects/${id}/floor-model/cv?sheet_id=${encodeURIComponent(sheet)}`),
  floorCvStart: (id, sheet) => sendRequest(`/projects/${id}/floor-model/cv/start`, { method: "POST", body: JSON.stringify({ sheet_id: sheet }) }),
  // keepBox: the one copy of a plan drawn twice to add ([x0, y0, x1, y1], visual_norm); null adds every room. bothCopies:
  // the person chose both copies (without it, or a keepBox, the server adds nothing on a plan drawn twice: choose_copy)
  floorCvPropose: (id, sheet, keepBox = null, bothCopies = false) => sendRequest(`/projects/${id}/floor-model/cv/propose`, { method: "POST",
    body: JSON.stringify({ sheet_id: sheet, ...(keepBox ? { keep_box: keepBox } : {}), ...(bothCopies ? { both_copies: true } : {}) }) }),
  hvacReview: (id, sheet, offset) => sendRequest(`/projects/${id}/hvac-model/review?${new URLSearchParams({ sheet_id: sheet, offset })}`),
  hvacStatus: (id, sheet) => sendRequest(`/projects/${id}/hvac-model?sheet_id=${encodeURIComponent(sheet)}`),
  hvacStart: (id, sheet) => sendRequest(`/projects/${id}/hvac-model/start`, { method: "POST", body: JSON.stringify({ sheet_id: sheet }) }),
  hvacPropose: (id, sheet) => sendRequest(`/projects/${id}/hvac-model/propose`, { method: "POST", body: JSON.stringify({ sheet_id: sheet }) }),
  hvacArtifactUrl: (id, sheet, kind) => `/api/projects/${encodeURIComponent(id)}/hvac-model/artifact?sheet_id=${encodeURIComponent(sheet)}&kind=${encodeURIComponent(kind)}`,
  sprinklerStatus: (id, sheet) => sendRequest(`/projects/${id}/sprinkler-model?sheet_id=${encodeURIComponent(sheet)}`),
  sprinklerStart: (id, sheet, opts = {}) => sendRequest(`/projects/${id}/sprinkler-model/start`, { method: "POST", body: JSON.stringify({ sheet_id: sheet, ...opts }) }),
  sprinklerPropose: (id, sheet) => sendRequest(`/projects/${id}/sprinkler-model/propose`, { method: "POST", body: JSON.stringify({ sheet_id: sheet }) }),
  sprinklerCoverage: (id, body) => sendRequest(`/projects/${id}/sprinkler-model/coverage`, { method: "POST", body: JSON.stringify(body) }),
  canvasSheets: (id) => sendRequest(`/projects/${id}/canvas/sheets`),
  // Google Drive / Microsoft 365 sync (backend cloud_sync.py): the providers this computer configured, public ids only
  cloudSyncConfig: () => sendRequest(`/cloud-sync/config`),
  // PDF page tools (phase 5, backend/page_tools_api.py): rotate / reorder / delete / extract / merge / insert
  pageTool: (id, body) => sendRequest(`/projects/${id}/canvas/page-tools`, { method: "POST", body: JSON.stringify(body) }),
  // stitched sheets (backend/stitch_tools.py): the server's seam check on a stitch's match line
  stitchSeamCheck: (id, stitchId) => sendRequest(`/projects/${id}/canvas/stitches/${encodeURIComponent(stitchId)}/align`, { method: "POST", body: JSON.stringify({ check_only: true }) }),
  // where the documents name a wall-tile trim profile (lib/wallModel.js reads it)
  wallProfileSources: (id) => sendRequest(`/projects/${id}/canvas/wall-profile-sources`),
  // the text layer inside a box on one sheet (the stair card reads the plan's own stair note)
  // every plan sheet's text layer searched at once — "where else does CPT-2 appear" (Find in drawings)
  // the plan-set index the backend reads when plans arrive (sheet numbers, scales, scans, schedules found)
  planIndex: (id, sheets = true) => sendRequest(`/projects/${id}/plan-index?sheets=${sheets ? "true" : "false"}`),
  // "Re-read these pages": read the named plan files (sha256) again from their originals; [] = every troubled file
  planIndexReread: (id, files = []) => sendRequest(`/projects/${id}/plan-index/reread`, { method: "POST", body: JSON.stringify({ files }) }),
  planIndexRebuild: (id) => sendRequest(`/projects/${id}/plan-index/rebuild`, { method: "POST" }),
  planIndexCostOk: (id) => sendRequest(`/projects/${id}/plan-index/cost-ok`, { method: "POST" }),
  planIndexMarks: (id) => sendRequest(`/projects/${id}/plan-index/marks`),
  // Stop indexing: cancels the set's queued or running Plan Indexer job (billed per page); 403 cancel_not_allowed names who can
  planIndexStop: (id) => sendRequest(`/projects/${id}/plan-index/stop`, { method: "POST" }),
  // the set-wide sheet graph: schedules, rooms, tags, callouts — part=summary|tables|rooms|tags|…
  sheetGraph: (id, params = {}) => sendRequest(`/projects/${id}/sheet-graph?${new URLSearchParams(params)}`),
  // Schedules workspace: a person's review of indexed schedule cells, and drawn-tag observations per row (never counts)
  doorSuite: (projectId) => sendRequest(`/projects/${projectId}/door-suite`),
  // the doors drawn on one sheet, read free by the open-source door reader (backend os_reading.doors)
  drawnDoors: (projectId, sheet) => sendRequest(`/projects/${projectId}/canvas/drawn-doors?sheet=${encodeURIComponent(sheet)}`),
  // on-device OCR (the open-source reader, free): what a read of a sheet covers, and a finished read kept for the free plan search
  ocrText: (projectId, sheet) => sendRequest(`/projects/${projectId}/canvas/ocr-text?sheet=${encodeURIComponent(sheet)}`),
  putOcrText: (projectId, sheet, body) => sendRequest(`/projects/${projectId}/canvas/ocr-text?sheet=${encodeURIComponent(sheet)}`, { method: "PUT", body: JSON.stringify(body) }),
  // on-device scanned sheet segmentation correction capture (#629)
  postScanSegCorrection: (projectId, body) => sendRequest(`/projects/${projectId}/scan-seg/corrections`, { method: "POST", body: JSON.stringify(body) }),
  // Find more doors: Kentucky AI's door model through the platform (billed per sheet), fused with the door read; nothing written
  moreDoors: (projectId, sheet) => sendRequest(`/projects/${projectId}/canvas/more-doors?sheet=${encodeURIComponent(sheet)}`, { method: "POST" }),
  // Windows / Walls: the company's Kentucky AI window and wall models, counted and linked (backend plan_models.py, model_suites.py)
  // warm: false reads the stored reads without waking the model's service (Run models' review counts on a page load)
  planModelSuite: (projectId, kind, { warm = true } = {}) => sendRequest(`/projects/${projectId}/plan-models/${kind}${warm ? "" : "?warm=0"}`),
  runPlanModel: (projectId, kind, sheet) => sendRequest(`/projects/${projectId}/plan-models/${kind}/run?sheet=${encodeURIComponent(sheet)}`, { method: "POST" }),
  // the suite screen's answers, row checks and notes (doors | windows | walls | floors)
  suiteAnswers: (projectId, kind) => sendRequest(`/projects/${projectId}/plan-models/${kind}/answers`),
  // the Doors suite, free: the door schedule and hardware sets, and one sheet's doors (the open-source readers)
  doorSuiteDocs: (projectId) => sendRequest(`/projects/${projectId}/canvas/door-suite/docs`),
  doorSuiteSheet: (projectId, sheet) => sendRequest(`/projects/${projectId}/canvas/door-suite/sheet?sheet=${encodeURIComponent(sheet)}`),
  planModelAnswer: (projectId, kind, question, answer) => sendRequest(`/projects/${projectId}/plan-models/${kind}/answer`, { method: 'POST', body: JSON.stringify({ question, answer }) }),
  doorAnswer: (projectId, question, answer) => sendRequest(`/projects/${projectId}/door-suite/answer`, { method: 'POST', body: JSON.stringify({ question, answer }) }),
  scheduleReview: (id) => sendRequest(`/projects/${id}/schedule-review`),
  saveScheduleReview: (id, items) => sendRequest(`/projects/${id}/schedule-review`, { method: "POST", body: JSON.stringify({ items }) }),
  scheduleReconciliation: (id) => sendRequest(`/projects/${id}/schedule-reconciliation`),
  // Point at a run: one click snapped to the drawn line's end, tee or turn under it (systems_api.snap)
  // ...and the drawn run between two such clicks, measured (systems_api.pointed_run): runs to draw and accept
  // vias: the clicks on the run between its ends, in order (a long run round several corners)
  systemsRun: (id, sheet, a, b, vias = [], choice = 0) => sendRequest(`/projects/${id}/canvas/systems-run?sheet=${encodeURIComponent(sheet)}&ax=${a[0]}&ay=${a[1]}&bx=${b[0]}&by=${b[1]}${vias && vias.length ? `&vias=${vias.map((q) => `${q[0]},${q[1]}`).join(";")}` : ""}${choice ? `&choice=${choice}` : ""}`),
  // Pick a run: the drawn run under the cursor, whole; All like this: every run in its pen (systems_api)
  systemsNetwork: (id, sheet, x, y, r, nth = 0) => sendRequest(`/projects/${id}/canvas/systems-network?sheet=${encodeURIComponent(sheet)}&x=${x}&y=${y}&r=${r}${nth ? `&nth=${nth}` : ""}`),
  systemsLike: (id, sheet, net) => sendRequest(`/projects/${id}/canvas/systems-like?sheet=${encodeURIComponent(sheet)}&id=${net}`),
  systemsBox: (id, sheet, [x0, y0, x1, y1], pen = null) => sendRequest(`/projects/${id}/canvas/systems-box?sheet=${encodeURIComponent(sheet)}&x0=${x0}&y0=${y0}&x1=${x1}&y1=${y1}${pen == null ? "" : `&pen=${pen}`}`),
  systemsAlong: (id, sheet, pts) => sendRequest(`/projects/${id}/canvas/systems-along?sheet=${encodeURIComponent(sheet)}&pts=${pts.map((q) => `${+q[0].toFixed(5)},${+q[1].toFixed(5)}`).join(";")}`),
  systemsSnap: (id, sheet, x, y, r) => sendRequest(`/projects/${id}/canvas/systems-snap?sheet=${encodeURIComponent(sheet)}&x=${x}&y=${y}&r=${r}`),
  // base minus doors (backend base_doors.py): each base run's doors and widths, or why none came off; writes nothing
  agentActivity: (id) => sendRequest(`/projects/${id}/agent-activity`),
  baseDoorOpenings: (id, conditionId = "") => sendRequest(`/projects/${id}/canvas/base-door-openings`, { method: "POST", body: JSON.stringify({ condition_id: conditionId }) }),
  steelWeight: (designation) => sendRequest(`/steel/weight?designation=${encodeURIComponent(designation)}`),
  planSearch: (id, q, limit = 300) => sendRequest(`/projects/${id}/canvas/plan-search?q=${encodeURIComponent(q)}&limit=${limit}`),
  canvasSheetLines: (id, sheet, [x0, y0, x1, y1]) => sendRequest(`/projects/${id}/canvas/sheet-lines?sheet=${encodeURIComponent(sheet)}&x0=${x0}&y0=${y0}&x1=${x1}&y1=${y1}`),
  // the painted-wall (fills) tier for the canvas's own One-Click — read-only; the ring proposes through ⏎
  canvasTraceFills: (id, body, options = {}) => sendRequest(`/projects/${id}/canvas/trace-fills`, { ...options, method: "POST", body: JSON.stringify(body) }),
  // v = source sha256 — cache-buster that lets the browser hold the PDF as immutable
  canvasSourceUrl: (id, name, v = "") => `/api/projects/${id}/canvas/source/${encodeURIComponent(name)}${v ? `?v=${v}` : ""}`,
  getProjectChanges: (id, seq) => sendRequest(`/projects/${id}/live/changes?last_seq=${seq}`),
  getProjectState: (id) => sendRequest(`/projects/${id}/state`),
  // sheet claims and hard sheet locks (backend collab/claims.py); files mode answers enabled: false
  sheetClaims: (id) => sendRequest(`/projects/${id}/sheet-claims`),
  lockSheet: (id, sheet_id) => sendRequest(`/projects/${id}/sheet-locks`, { method: "POST", body: JSON.stringify({ sheet_id }) }),
  unlockSheet: (id, sheet_id) => sendRequest(`/projects/${id}/sheet-locks/release`, { method: "POST", body: JSON.stringify({ sheet_id }) }),
  sheetLockHeartbeat: (id) => sendRequest(`/projects/${id}/sheet-locks/heartbeat`, { method: "POST" }),
  handOverSheet: (id, sheet_id, to_user_id) => sendRequest(`/projects/${id}/sheet-locks/handover`, { method: "POST", body: JSON.stringify({ sheet_id, to_user_id }) }),
  takeOverSheet: (id, sheet_id, reason) => sendRequest(`/projects/${id}/sheet-locks/takeover`, { method: "POST", body: JSON.stringify({ sheet_id, reason }) }),
  requestSheet: (id, sheet_id, note = "") => sendRequest(`/projects/${id}/sheet-locks/request`, { method: "POST", body: JSON.stringify({ sheet_id, note }) }),
  claimSheet: (id, sheet_id, package_id = "", package_label = "") => sendRequest(`/projects/${id}/sheet-claims`, { method: "POST", body: JSON.stringify({ sheet_id, package_id, package_label }) }),
  releaseSheetClaim: (id, claimId) => sendRequest(`/projects/${id}/sheet-claims/${encodeURIComponent(claimId)}/release`, { method: "POST" }),
  editFlags: (id) => sendRequest(`/projects/${id}/edit-flags`),
  resolveEditFlag: (id, flagId, resolution) => sendRequest(`/projects/${id}/edit-flags/${encodeURIComponent(flagId)}/resolve`, { method: "POST", body: JSON.stringify({ resolution }) }),
  getComments: (id) => sendRequest(`/projects/${id}/comments`),
  createComment: (id, body) => sendRequest(`/projects/${id}/comments`, {method:"POST",body:JSON.stringify(body)}),
  patchComment: (id, cid, body) => sendRequest(`/projects/${id}/comments/${encodeURIComponent(cid)}`, {method:"PATCH",body:JSON.stringify(body)}),
  // possible double counts (backend overlap_api.py): the project list, the check at the moment of drawing, a review
  overlaps: (id) => sendRequest(`/projects/${id}/overlaps`),
  checkOverlaps: (id, body) => sendRequest(`/projects/${id}/overlaps/check`, { method: "POST", body: JSON.stringify(body) }),
  reviewOverlap: (id, key, body) => sendRequest(`/projects/${id}/overlaps/${encodeURIComponent(key)}/review`, { method: "PUT", body: JSON.stringify(body) }),
  // the quantity QA review queue (backend collab/qa_api.py); action: resolve | approve | reopen | withdraw
  qaList: (id) => sendRequest(`/projects/${id}/qa`),
  qaCreate: (id, body) => sendRequest(`/projects/${id}/qa`, { method: "POST", body: JSON.stringify(body) }),
  qaStep: (id, qid, action, body = {}) => sendRequest(`/projects/${id}/qa/${encodeURIComponent(qid)}/${action}`, { method: "POST", body: JSON.stringify(body) }),
  qaEdit: (id, qid, body) => sendRequest(`/projects/${id}/qa/${encodeURIComponent(qid)}`, { method: "PATCH", body: JSON.stringify(body) }),
  getAnnotations: (id) => sendRequest(`/projects/${id}/canvas/annotations`),
  voidedSheets: (id) => sendRequest(`/projects/${id}/sheets/voided`),
  voidSheet: (id, sheet_id, void_ = true, reason = "") => sendRequest(`/projects/${id}/sheets/void`, { method: "POST", body: JSON.stringify({ sheet_id, void: void_, reason }) }),
  // #201 live sync: the rev alone. Polled on an interval by every open canvas,
  // so it must stay the cheap call — the full doc is pulled only on a change.
  getAnnotationsRev: (id) => sendRequest(`/projects/${id}/canvas/annotations/rev`),
  // Gated schedule reader: rasterized finish-schedule region → rows (scanned plans only)
  parseScheduleImage: (id, body, sheet) => sendRequest(`/projects/${id}/canvas/parse-schedule`, { method: "POST", body: JSON.stringify(body), ...sheetHeader(sheet) }),
  // §7 flywheel: capture human fixes to extracted finish-schedule rows (labeled pairs)
  logCorrections: (id, corrections) => sendRequest(`/projects/${id}/corrections`, { method: "POST", body: JSON.stringify({ corrections }) }),
  getCorrections: (id) => sendRequest(`/projects/${id}/corrections`),
  // `keepalive`: the page may be going away (lib/unloadFlush.js) — the request outlives it when the body fits the browser's
  // keepalive budget; a larger one goes as an ordinary request (the unload prompt and the desktop close's wait cover it)
  putAnnotations: (id, body, { keepalive = false } = {}) => {
    const json = JSON.stringify(body);
    return estimateMoved(sendRequest(`/projects/${id}/canvas/annotations`, { method: "PUT", body: json, ...(keepalive && keepaliveFits(json) ? { keepalive: true } : {}) }), id);
  },
  // `fingerprints` ({condition_id: fp}) is optional and lets a NON-canvas caller
  // commit: the server stamps committed_fp onto exactly the conditions it committed,
  // so lib/dirty.js stops reporting them unsent. The canvas keeps stamping its own.
  // `opts` (save safety, 2026-09-27): { dry_run: true } answers what a save would move without
  // writing; { locked_ok: true } is the estimator's CONFIRMED save on a submitted bid (the server
  // snapshots the takeoff + estimate first). Without locked_ok a submitted bid answers 423.
  commitCanvas: (id, fingerprints, opts, baseRev) => { const sent = sendRequest(`/projects/${id}/canvas/commit`,
    { method: "POST", ...modelHeaders(baseRev), ...((fingerprints || opts) ? { body: JSON.stringify({ ...(fingerprints ? { fingerprints } : {}), ...(opts || {}) }) } : {}) });
    return opts?.dry_run ? sent : estimateMoved(sent, id); },
  // Dry run of the commit's reconciliation — where each condition would land, and
  // which are about to mint a new scope item while a plausible one already exists.
  // Read the SAVED annotations, so call it after putAnnotations, before commit.
  reconcileCanvas: (id) => sendRequest(`/projects/${id}/canvas/reconcile`),
  // Scope items that name one finish under drifted labels, and the merge that fixes them.
  scopeDuplicates: (id) => sendRequest(`/projects/${id}/scope/duplicates`),
  mergeScope: (id, keep_id, drop_ids, baseRev) => estimateReq(`/projects/${id}/scope/merge`, { keep_id, drop_ids }, "POST", baseRev),
  // AI title-block scale read (gated per-project under AI features). Sends one
  // JPEG snapshot of the title-block region; returns {label} ONLY — mapping the
  // label to units-per-px stays client-side in lib/sheets.js scaleFromLabel.
  // `sheet` (the canvas sheet key) names the sheet the AI call reads, for the AI cost-per-sheet
  // report: the backend forwards only an opaque id of it (ai_context.sheet_ref).
  readScale: (id, body, sheet) => sendRequest(`/projects/${id}/canvas/read-scale`, { method: "POST", body: JSON.stringify(body), ...sheetHeader(sheet) }),
  // the sheet's printed plan scale, set by the person's one click in the chat (backend plan_scale.py)
  baseRuns: (id, sheetId, rings, upp) => sendRequest(`/projects/${id}/canvas/base-runs`, { method: "POST", body: JSON.stringify({ sheet_id: sheetId, rings, upp }) }),
  planScale: (id, sheetId) => sendRequest(`/projects/${id}/canvas/plan-scale?sheet_id=${encodeURIComponent(sheetId)}`),
  // The plan's words and reads as the Plan Indexer serves them (the browser reads no plan text itself):
  // one page's placed words (page fractions), a room finish schedule inside a marquee, the plan-wide room reconcile.
  getSheetWords: (id, sheet) => sendRequest(`/projects/${id}/canvas/sheet-words?sheet=${encodeURIComponent(sheet)}`),
  // Import from schedule by the open-source schedule reader (free): the box's rows and the plan set's search index
  scheduleImport: (id, sheetId, crop) => sendRequest(`/projects/${id}/canvas/schedule-import`, { method: "POST", body: JSON.stringify({ sheet_id: sheetId, crop }) }),
  readScheduleRect: (id, sheetId, crop) => sendRequest(`/projects/${id}/canvas/schedule-read`, { method: "POST", body: JSON.stringify({ sheet_id: sheetId, ...(crop ? { crop } : {}) }) }),
  reconcileRoomsServed: (id, sheetIds = null, maxSheets = null) => sendRequest(`/projects/${id}/canvas/rooms-reconcile`, { method: "POST", body: JSON.stringify({ ...(sheetIds ? { sheet_ids: sheetIds } : {}), ...(maxSheets ? { max_sheets: maxSheets } : {}) }) }),
  confirmScale: (id, sheetId, label) => sendRequest(`/projects/${id}/canvas/confirm-scale`, { method: "POST", body: JSON.stringify({ sheet_id: sheetId, label }) }),
  // Takeoff revisions — named snapshots for bid-revision compare
  listRevisions: (id) => sendRequest(`/projects/${id}/canvas/revisions`),
  saveRevision: (id, name, payload) => sendRequest(`/projects/${id}/canvas/revisions`, { method: "POST", body: JSON.stringify({ name, payload }) }),
  loadRevision: (id, revId) => sendRequest(`/projects/${id}/canvas/revisions/${revId}`),
  deleteRevision: (id, revId) => sendRequest(`/projects/${id}/canvas/revisions/${revId}`, { method: "DELETE" }),
  // Revisions P0 — addenda as records + page-level sheet lineage (by title-block sheet number)
  // Revisions P1 (backend/revision_api.py): the drawing-level compare and the slip-sheet carry-forward
  sheetCompare: (id, base, incoming, { alignment = null, mode = "auto", segments = true } = {}) => {
    const q = new URLSearchParams({ base, incoming, mode, segments: segments ? "true" : "false" });
    if (alignment) {
      for (const k of ["dx", "dy", "scale", "rotation"]) if (Number.isFinite(alignment[k])) q.set(k, String(alignment[k]));
      if (alignment.method) q.set("align_method", alignment.method);
    }
    return sendRequest(`/projects/${id}/canvas/sheet-compare?${q}`);
  },
  slipSheetPlan: (id, files) => sendRequest(`/projects/${id}/canvas/slip-sheet/plan?${new URLSearchParams(files.map((f) => ["files", f]))}`),
  slipSheetApply: (id, body) => sendRequest(`/projects/${id}/canvas/slip-sheet/apply`, { method: "POST", body: JSON.stringify(body) }),
  // how far an apply sent with { progress_id } has got: { state, done, total, current, last } (B53)
  slipSheetUndo: (id, carryId) => sendRequest(`/projects/${id}/canvas/slip-sheet/undo`, { method: "POST", body: JSON.stringify({ carry_id: carryId }) }),
  addendumCompareReport: (id, aid) => sendRequest(`/projects/${id}/addenda/${encodeURIComponent(aid)}/compare-report`),
  exportAddendumCompare: (id, aid, fmt, name) => download(`/projects/${id}/addenda/${encodeURIComponent(aid)}/compare-report?format=${fmt}`, `${name || aid} compare report.${fmt}`),
  slipSheetProgress: (id, progressId) => sendRequest(`/projects/${id}/canvas/slip-sheet/progress?${new URLSearchParams({ id: progressId })}`),
  // a person's two-point alignment of a sheet pair, kept with the project: Compare, the ledger and the carry use it (plan 1.4)
  savePairAlignment: (id, body) => sendRequest(`/projects/${id}/sheet-pairs/alignment`, { method: "PUT", body: JSON.stringify(body) }),
  forgetPairAlignment: (id, base, incoming) => sendRequest(`/projects/${id}/sheet-pairs/alignment?${new URLSearchParams({ base, incoming })}`, { method: "DELETE" }),
  // before a carry: how well each pair lines up ({pairs, misaligned}); read-only
  checkPairs: (id, pairs) => sendRequest(`/projects/${id}/sheet-pairs/check`, { method: "POST", body: JSON.stringify({ pairs }) }),
  // the door and room-finish schedule rows an addendum changed, with the takeoff that follows (free); other trades' rows
  // are the Plan Indexer's (402 paid_feature_locked); re-tag moves the named takeoff to the new finish (plan 3.4)
  addendumScheduleChanges: (id, aid) => sendRequest(`/projects/${id}/addenda/${encodeURIComponent(aid)}/schedule-changes`),
  addendumScheduleChangesOther: (id, aid) => sendRequest(`/projects/${id}/addenda/${encodeURIComponent(aid)}/schedule-changes/other`),
  retagScheduleChange: (id, aid, body) => sendRequest(`/projects/${id}/addenda/${encodeURIComponent(aid)}/schedule-changes/retag`, { method: "POST", body: JSON.stringify(body) }),
  listAddenda: (id) => sendRequest(`/projects/${id}/addenda`),
  recordAddendum: (id, body) => sendRequest(`/projects/${id}/addenda`, { method: "POST", body: JSON.stringify(body) }),
  rematchAddendum: (id, aid) => sendRequest(`/projects/${id}/addenda/${encodeURIComponent(aid)}/rematch`, { method: "POST" }),
  deleteAddendum: (id, aid) => sendRequest(`/projects/${id}/addenda/${encodeURIComponent(aid)}`, { method: "DELETE" }),
  updateAddendum: (id, aid, body) => sendRequest(`/projects/${id}/addenda/${encodeURIComponent(aid)}`, { method: "PATCH", body: JSON.stringify(body) }),
  addendumItemSuggestions: (id, aid) => sendRequest(`/projects/${id}/addenda/${encodeURIComponent(aid)}/item-suggestions`),
  suggestAddendumItems: (id, text) => sendRequest(`/projects/${id}/addenda/suggest-items`, { method: "POST", body: JSON.stringify({ text }) }),
  // revisions plan 1.2: does an upload re-issue sheet numbers the project has (free reader), and hold its files out of
  // the plan set until they are recorded (staged) or added as new sheets
  revisionCheck: (id, files) => sendRequest(`/projects/${id}/revision-check?${(files || []).map((f) => `files=${encodeURIComponent(f)}`).join("&")}`),
  stageDocuments: (id, files, staged = true, choice = "") => sendRequest(`/projects/${id}/documents/staging`, { method: "POST", body: JSON.stringify({ files, staged, choice }) }),
  // the money and the acknowledgement of one addendum (backend/addenda_money_api.py)
  addendumMoney: (id, aid) => sendRequest(`/projects/${id}/addenda/${encodeURIComponent(aid)}/money`, { cache: "no-store" }),
  exportAddendumMoney: (id, aid, name) => download(`/projects/${id}/addenda/${encodeURIComponent(aid)}/money.csv`, `${name || aid} price impact.csv`),
  markAddendumPriced: (id, aid, body = {}) => sendRequest(`/projects/${id}/addenda/${encodeURIComponent(aid)}/priced`, { method: "POST", body: JSON.stringify(body) }),
  acknowledgeAddendum: (id, aid, acknowledged = true) => sendRequest(`/projects/${id}/addenda/${encodeURIComponent(aid)}/acknowledge`, { method: "POST", body: JSON.stringify({ acknowledged }) }),
  setAddendumMoneyState: (id, aid, body) => sendRequest(`/projects/${id}/addenda/${encodeURIComponent(aid)}/money-state`, { method: "POST", body: JSON.stringify(body) }),
  repriceFromAddendum: (id, aid, reason, expectedNumber) => sendRequest(`/projects/${id}/addenda/${encodeURIComponent(aid)}/reprice`, { method: "POST", body: JSON.stringify({ reason, expected_number: expectedNumber }) }),
  addendaMoney: (id) => sendRequest(`/projects/${id}/addenda-money`, { cache: "no-store" }),
  setAwardTotal: (id, total) => sendRequest(`/projects/${id}/award`, { method: "POST", body: JSON.stringify({ total }) }),
  // one addendum page: { sheet_id, revises } links it, { sheet_id, unlink: true }, { sheet_id, confirm: true }
  linkSheetRevision: (id, body) => sendRequest(`/projects/${id}/sheet-revisions/link`, { method: "POST", body: JSON.stringify(body) }),
  // Marked-set PDF export — binary download, so fetch directly (sendRequest() JSON-parses)
  // dark=true → the negative print (inverted sheets, dark legend)
  // sheet=<key> → the single-sheet marked set (legend + that sheet) — the tab drag-out
  exportMarkedSet: async (id, dark = false, sheet = null) => {
    const qs = new URLSearchParams();
    if (dark) qs.set("dark", "1");
    if (sheet) qs.set("sheet", sheet);
    const res = await authedFetch(`/api/projects/${id}/canvas/export${qs.size ? `?${qs}` : ""}`);
    if (!res.ok) {
      const body = await res.json().catch(() => ({}));
      throw new Error(errorMessage(body.detail, `${res.status} ${res.statusText}`));
    }
    const m = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") || "");
    return { blob: await res.blob(), filename: (m && m[1]) || "marked set.pdf" };
  },
  // Conditions from the documents: the schedule / legend / spec rows for one tag (each
  // cited), its labor line, placeholders + Decisions for what the documents don't name,
  // and — given the current `condition` — the pencil plan to bring it to the documents.
  docBuildup: (id, body) => sendRequest(`/projects/${id}/conditions/doc-buildup`, { method: "POST", body: JSON.stringify(body) }),
  // LABOR reference only since 2026-09-27 (materials come from docBuildup)
  recipeDefaults: (ft, install, substrate) => {
    const qs = new URLSearchParams();
    if (install) qs.set("install", install);
    if (substrate) qs.set("substrate", substrate);
    const s = qs.toString();
    return sendRequest(`/recipe-defaults/${encodeURIComponent(ft)}${s ? `?${s}` : ""}`);
  },
  // vendor Sourcebook — product identities + TDS trowel/coverage rows (dollar-free)
  sourcebook: () => sendRequest(`/sourcebook`),
  // condition plays — save a condition (finish + supporting materials + waste) & reapply
  listPlays: () => sendRequest(`/condition-plays`),
  savePlay: (name, condition) => sendRequest(`/condition-plays`, { method: "POST", body: JSON.stringify({ name, condition }) }),
  deletePlay: (playId) => sendRequest(`/condition-plays/${encodeURIComponent(playId)}`, { method: "DELETE" }),
  // stamp library — workspace-global reusable annotations (the tool-chest);
  // the client sends the whole record, the server returns it sanitized
  getStampLibrary: () => sendRequest(`/stamp-library`),
  putStampLibrary: (lib) => sendRequest(`/stamp-library`, { method: "PUT", body: JSON.stringify({ ...lib, base_rev: lib.rev ?? 0 }) }),
  // Issue Desk (per-sheet issue workspace in the canvas)
  issues: (id, groupBy = "sheet") => sendRequest(`/projects/${id}/issues?group_by=${groupBy}`),
  patchIssue: (id, issueId, body) =>
    sendRequest(`/projects/${id}/issues/${encodeURIComponent(issueId)}`, { method: "PATCH", body: JSON.stringify(body) }),
  changes: (id, since = "7d") => sendRequest(`/projects/${id}/changes?since=${since}`),
  uploadTakeoffPlans: async (id, fileList) => {
    const form = new FormData();
    for (const f of fileList) form.append("files", f);
    const res = await authedFetch(`/api/projects/${id}/takeoff-plans`, { method: "POST", body: form });
    if (!res.ok) throw new Error(errorMessage((await res.json().catch(() => ({}))).detail, "upload failed"));
    return res.json();
  },
  uploadTakeoffCsv: async (id, file) => {
    const form = new FormData();
    form.append("file", file);
    const res = await authedFetch(`/api/projects/${id}/takeoff-csv`, { method: "POST", body: form });
    if (!res.ok) throw new Error(errorMessage((await res.json().catch(() => ({}))).detail, "CSV import failed"));
    return res.json();
  },
  // Ingest a site-walk recording (DJI file / phone recording) into a project. The host
  // transcribes locally and folds the findings into the estimate; poll parseStatus.
  ingestAudio: async (id, file) => {
    const form = new FormData();
    form.append("file", file, file.name || "recording.wav");
    const res = await authedFetch(`/api/projects/${id}/ingest-audio`, { method: "POST", body: form });
    if (!res.ok) throw new Error(errorMessage((await res.json().catch(() => ({}))).detail, "audio ingest failed"));
    return res.json();
  },
  // Transcribe a short clip and get text back (canvas voice commands). Not project-bound.
  transcribeClip: async (blob, filename = "clip.webm") => {
    const form = new FormData();
    form.append("file", blob, filename);
    const res = await authedFetch(`/api/transcribe`, { method: "POST", body: form });
    if (!res.ok) throw new Error(errorMessage((await res.json().catch(() => ({}))).detail, "transcription failed"));
    return res.json();
  },
  // Materials catalog (vendor price books) — read-only, facet-driven picker
  catalogFamilies: () => sendRequest("/catalog/families"),
  catalogFamily: (vendor, name) =>
    sendRequest(`/catalog/family/${encodeURIComponent(vendor)}/${encodeURIComponent(name)}`),
  // Project materials (supporting materials chosen for a bid; live on project.json)
  addMaterial: (id, material) => estimateReq("/projects/" + id + "/materials", material),
  editMaterial: (id, matId, fields) => estimateReq("/projects/" + id + "/materials/" + matId, fields, "PATCH"),
  deleteMaterial: (id, matId) => estimateReq("/projects/" + id + "/materials/" + matId, {}, "DELETE"),
  // Materials library (favorites you pull from across projects)
  materialsLibrary: (q = "") => sendRequest(`/materials-library${q ? `?q=${encodeURIComponent(q)}` : ""}`),
  saveToLibrary: (material) => sendRequest("/materials-library", { method: "POST", body: JSON.stringify(material) }),
  deleteFromLibrary: (matId) => sendRequest(`/materials-library/${matId}`, { method: "DELETE" }),
  // Project playbooks (opt-in: save a finished job's conditions + materials; reuse later).
  // Shipped language is plays/playbooks; the backend keeps its project-templates routes.
  projectTemplates: () => sendRequest("/project-templates"),
  estimatingSetup: () => sendRequest('/library/estimating-setup'),
  estimatingWorkflow: id => sendRequest(`/projects/${encodeURIComponent(id)}/estimating-workflow`),
  reviewEstimateFinding: (id, reviewId, findingId, body) => sendRequest(`/projects/${encodeURIComponent(id)}/estimate-review/${encodeURIComponent(reviewId)}/findings/${encodeURIComponent(findingId)}`, { method: 'POST', body: JSON.stringify(body) }),
  confirmEstimateReview: (id, body) => sendRequest(`/projects/${encodeURIComponent(id)}/estimate-review/confirm`, { method: 'POST', body: JSON.stringify(body) }),
  startLibraryAssistance: body => sendRequest('/library/assistance', { method: 'POST', body: JSON.stringify(body) }),
  libraryAssistanceRequests: (purpose, previewId) => sendRequest(`/library/assistance?${new URLSearchParams({ purpose, ...(previewId ? { preview_id: previewId } : {}) })}`),
  libraryAssistance: id => sendRequest(`/library/assistance/${encodeURIComponent(id)}`),
  applyLibraryAssembly: (id, assembly) => sendRequest(`/library/assistance/${encodeURIComponent(id)}/apply`, { method: 'POST', body: JSON.stringify({ assembly }) }),
  saveTemplate: (project_id, name) => sendRequest("/project-templates", { method: "POST", body: JSON.stringify({ project_id, name }) }),
  applyTemplate: (id, templateId, baseRev) => estimateReq("/projects/" + id + "/apply-template/" + templateId, {}, "POST", baseRev),
  deleteTemplate: (templateId) => sendRequest(`/project-templates/${templateId}`, { method: "DELETE" }),
  };
}

// the sample project (backend plan_reading.SAMPLE_PROJECT_ID; lib/projectNext SAMPLE_ID)
const SAMPLE_UPLOAD_PROJECT = "demo-tour";
// every estimate write this tab sends is tracked while in flight (lib/modelSync.js tabModelWrites): the project page's next
// write reads its base revision once they have landed, so one's own saves never conflict with each other
function trackedEstimateWrites(client) {
  for (const method of Object.keys(estimateWriteArgs)) {
    const send = client[method];
    if (typeof send === "function") client[method] = (id, ...rest) => tabModelWrites.track(id, send(id, ...rest));
  }
  return client;
}
export const api = trackedEstimateWrites(makeApi());
export { req as request };   // the bare client, for scripts/test_api_request.mjs
export const apiWithHeaders = (headers) => trackedEstimateWrites(makeApi((path, options = {}) => req(path, { ...options, headers: { ...options.headers, ...headers } })));
