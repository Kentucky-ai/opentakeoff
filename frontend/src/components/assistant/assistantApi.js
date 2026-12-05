// The Assistant's HTTP client: the live turn feed, Stop, stored conversations,
// server speech-to-text, and authed downloads of what the tools exported.
// Kept beside the panel (not in api.js) because the stream has its own error
// contract: every failure surfaces as an Error with a `code` the panel explains.

import { downloadFilename, safeFilename } from "../../lib/downloadFilename.js";
import { authedFetch } from "../../authToken.js";
import { paidFeatureDetail } from "../../api.js";

function codedError(code, message, status) {
  const e = new Error(message || code);
  e.code = code;
  e.status = status;
  return e;
}

async function failure(res) {
  const b = await res.json().catch(() => ({}));
  const d = b.detail;
  if (d && typeof d === "object") {
    const e = codedError(d.code || "error", d.message, res.status);
    const locked = paidFeatureDetail(res.status, d);   // a Kentucky AI paid feature this workspace has not added
    if (locked) e.paidFeature = locked;
    return e;
  }
  const msg = typeof d === "string" ? d : `${res.status} ${res.statusText}`;
  // 503 no_key: this workspace has no Kentucky AI models (the code name is the backend's)
  const code = res.status === 503 ? "no_key" : res.status === 403 ? "forbidden"
    : res.status === 404 ? "not_found" : res.status === 413 || res.status === 422 ? "rejected" : "error";
  return codedError(code, msg, res.status);
}

async function json(path, opts = {}) {
  const res = await authedFetch(`/api${path}`, {
    ...opts,
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
  });
  if (!res.ok) throw await failure(res);
  return res.json();
}

const q = (projectId) => (projectId ? `?project_id=${encodeURIComponent(projectId)}` : "");

// recoverMs: how long recovery keeps reading the run; requestMs: one recovery read's deadline;
// stallMs: a live stream silent this long is dead (the server sends a progress frame every 8s,
// backend/assistant_events.py). Mutable so the node suites can shorten them.
export const assistantTiming = { recoverMs: 180_000, requestMs: 30_000, stallMs: 45_000, retryMs: 1_000 };

// Recovery is GET-only. It reads the same run, never re-posts a request or
// resumes an uncertain mutation. A worker restart requires state inspection.
// A network error or 5xx is retried (with backoff) until the deadline: the blip that broke the
// stream usually breaks the first recovery read too.
async function reconnect(turnId, cursor, onEvent, signal, dropped = false) {
  const deadline = Date.now() + assistantTiming.recoverMs;
  let failures = 0, lastFailure = null;
  const pause = (ms) => new Promise(resolve => setTimeout(resolve, Math.min(ms, Math.max(0, deadline - Date.now()))));
  // a live stream that dropped says so ("Reconnecting…") until the saved run answers again
  if (dropped) onEvent?.({ kind: "reconnecting" });
  while (Date.now() < deadline) {
    if (signal?.aborted) throw codedError("aborted", "stopped");
    let response, page;
    const read = new AbortController();
    const cancel = () => read.abort();
    signal?.addEventListener("abort", cancel, { once: true });
    const timer = setTimeout(cancel, assistantTiming.requestMs);
    try {
      response = await authedFetch(`/api/assistant/runs/by-turn/${encodeURIComponent(turnId)}/events?after=${cursor}&limit=200`, { signal: read.signal });
      if (response.ok) page = await response.json();
    } catch (error) {
      if (signal?.aborted) throw codedError("aborted", "stopped");
      lastFailure = error; response = null;
    } finally { clearTimeout(timer); signal?.removeEventListener("abort", cancel); }
    if (response && !response.ok) {
      const error = await failure(response);
      if (error.code === "not_found") throw codedError("run_interrupted", "The request outcome could not be recovered. Review saved project work before continuing.");
      if (response.status < 500) throw error;
      lastFailure = error;
    }
    if (!page) {
      if (dropped) onEvent?.({ kind: "reconnecting" });
      await pause(assistantTiming.retryMs * Math.min(8, 2 ** failures++));
      continue;
    }
    failures = 0;
    onEvent?.({ kind: "recovered_run", run_id: page.run_id, turn_id: page.turn_id, conversation_id: page.conversation_id });
    for (const event of page.events) {
      if (event.cursor <= cursor) continue;
      cursor = event.cursor;
      if (event.kind === "final") return event;
      if (event.kind === "error") throw codedError(event.code || "error", event.message);
      onEvent?.(event);
    }
    if (page.state === "interrupted") throw codedError("run_interrupted", page.message);
    if (page.state === "redacted") throw codedError("run_redacted", page.message);
    lastFailure = null;
    if (!page.has_more) await new Promise(resolve => setTimeout(resolve, 500));
  }
  if (lastFailure) throw codedError("run_interrupted", "The connection is unavailable. Review saved project work before starting another request.");
  throw codedError("run_interrupted", "The request is still unresolved. Review its saved work before continuing.");
}

const pp = (pid) => `/projects/${encodeURIComponent(pid)}`;

export const assistantApi = {
  // The AI takeoff launcher (backend/ai_takeoff_api.py): no model turn, no chat.
  aiTakeoffScope: (pid) => json(`${pp(pid)}/ai-takeoff/scope`),
  aiTakeoffPreview: (pid, trade, sheets) => json(`${pp(pid)}/ai-takeoff/preview?${new URLSearchParams({ trade, sheets: sheets.join(",") })}`),
  // approve: { models_ok: true, max_usd } from the launcher's confirm button (a paid model read, at the price it showed)
  startAiTakeoff: (pid, trade, sheets, approve = null) => json(`${pp(pid)}/ai-takeoff`, { method: "POST", body: JSON.stringify({ trade, sheets, ...(approve || {}) }) }),
  aiTakeoffRun: (pid, runId) => json(`${pp(pid)}/ai-takeoff/runs/${encodeURIComponent(runId)}`),
  aiTakeoffRuns: (pid, limit = 5) => json(`${pp(pid)}/ai-takeoff/runs?limit=${limit}`).then((r) => r.runs || []),
  stopAiTakeoff: (pid, runId) => json(`${pp(pid)}/ai-takeoff/runs/${encodeURIComponent(runId)}/stop`, { method: "POST", body: "{}" }),
  aiTakeoffTally: (pid, sheets) => json(`${pp(pid)}/ai-takeoff/tally?${new URLSearchParams({ sheets: sheets.join(",") })}`).then((r) => r.conditions || []),
  // A question's answer applied to the takeoff and estimate (backend/decision_apply.py)
  decisionApplyPreview: (pid, qid, choice) => json(`${pp(pid)}/questions/${encodeURIComponent(qid)}/apply${choice ? `?choice=${encodeURIComponent(choice)}` : ""}`),
  applyDecision: (pid, qid, choice) => json(`${pp(pid)}/questions/${encodeURIComponent(qid)}/apply`, { method: "POST", body: JSON.stringify({ choice }) }),
  verifySourceVersion: (pid, sheet, sha) => json(`/projects/${encodeURIComponent(pid)}/canvas/source-version?${new URLSearchParams({sheet,expected_sha256:sha})}`),
  specInstructionPreview: (pid,cid,tid) => json(`/projects/${encodeURIComponent(pid)}/specifications/instructions/preview?conversation_id=${encodeURIComponent(cid)}&turn_id=${encodeURIComponent(tid)}`),
  specInstruction: (pid,id) => json(`/projects/${encodeURIComponent(pid)}/specifications/instructions/${encodeURIComponent(id)}`),
  confirmSpecInstruction: (pid,body) => json(`/projects/${encodeURIComponent(pid)}/specifications/instructions`,{method:"POST",body:JSON.stringify(body)}),
  revokeSpecInstruction: (pid,id,body) => json(`/projects/${encodeURIComponent(pid)}/specifications/instructions/${encodeURIComponent(id)}/revoke`,{method:"POST",body:JSON.stringify(body)}),
  runSummary: turnId => json(`/assistant/runs/by-turn/${encodeURIComponent(turnId)}/summary`),
  trace: turnId => json(`/v2/traces/${encodeURIComponent(turnId)}`),
  redactRun: runId => json(`/assistant/runs/${encodeURIComponent(runId)}/redact`,
    { method: "POST", body: JSON.stringify({ confirm: true }) }),
  // A reload has no rendered event state: rebuild from cursor zero using GET only.
  recover: (turnId, onEvent, signal) => reconnect(turnId, 0, onEvent, signal),
  approval: (pid, id) => json(`/projects/${encodeURIComponent(pid)}/agent-approvals/${encodeURIComponent(id)}`),
  // keep / delete / dismiss named shapes on the server (backend shape_review.py): the person's own call runs at once
  shapeReview: (pid, body) => json(`/projects/${encodeURIComponent(pid)}/canvas/shape-review`, { method: "POST", body: JSON.stringify(body) }),
  undoShapeReview: (pid, undoId) => json(`/projects/${encodeURIComponent(pid)}/canvas/shape-review/${encodeURIComponent(undoId)}/undo`, { method: "POST" }),
  // execute: a price or typed quantity is saved by the same click (backend protected_actions.DIRECT); other actions
  // come back approved for the assistant to carry out
  decideApproval: (pid, id, approve, execute = false) => json(`/projects/${encodeURIComponent(pid)}/agent-approvals/${encodeURIComponent(id)}/decision`,
    { method: "POST", body: JSON.stringify(approve && execute ? { approve, execute: true } : { approve }) }),
  // One turn as a live feed. onEvent({kind, …}) per step (start, thinking, delta,
  // say, tool, done_tool); resolves with the `final` event; rejects with a coded
  // Error (`error` events included). `signal` aborts the read — the server keeps
  // working unless Stop is also called.
  async stream(body, onEvent, signal) {
    let res, cursor = 0;
    try {
      res = await authedFetch("/api/assistant/stream", {
        method: "POST", signal,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
    } catch (e) {
      if (e?.name === "AbortError") throw codedError("aborted", "stopped");
      if (body.turn_id) return reconnect(body.turn_id, cursor, onEvent, signal, true);
      throw codedError(navigator.onLine === false ? "offline" : "network", "couldn't reach the server");
    }
    if (typeof window !== "undefined") window.dispatchEvent(new Event("otp:assistant-turn"));   // the demo banner recounts messages left
    if (!res.ok) {
      const error = await failure(res);
      if (error.code === "run_exists") return reconnect(body.turn_id, cursor, onEvent, signal);
      throw error;
    }
    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = "", final = null;
    // A stream that goes silent past stallMs is a dead connection (a proxy that kept the socket but
    // dropped the flow): stop waiting on it and recover through the GET-only run read below.
    const read = () => new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        reject(Object.assign(new Error("the connection stalled"), { stalled: true }));
        reader.cancel().catch(() => {});
      }, assistantTiming.stallMs);
      reader.read().then((r) => { clearTimeout(timer); resolve(r); }, (e) => { clearTimeout(timer); reject(e); });
    });
    try {
      for (;;) {
        const { value, done } = await read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let i;
        while ((i = buf.indexOf("\n\n")) >= 0) {
          const chunk = buf.slice(0, i); buf = buf.slice(i + 2);
          const line = chunk.split("\n").find((l) => l.startsWith("data: "));
          if (!line) continue;
          let ev;
          try { ev = JSON.parse(line.slice(6)); } catch { continue; }
          if (Number.isInteger(ev.cursor)) cursor = Math.max(cursor, ev.cursor);
          if (ev.kind === "final") final = ev;
          else if (ev.kind === "error") throw codedError(ev.code || "error", ev.message);
          else onEvent?.(ev);
        }
      }
    } catch (e) {
      if (e?.name === "AbortError") throw codedError("aborted", "stopped");
      if (typeof e?.code === "string") throw e;
      // The complete answer was already received. A socket failure during
      // teardown must not wait for a final event beyond the saved cursor.
      if (final) return final;
      if (body.turn_id) return reconnect(body.turn_id, cursor, onEvent, signal, true);
      throw codedError(navigator.onLine === false ? "offline" : "network", "the connection dropped");
    }
    if (!final && body.turn_id) return reconnect(body.turn_id, cursor, onEvent, signal, true);
    if (!final) throw codedError("network", "the assistant stopped without an answer");
    return final;
  },
  async stop(turnId) {
    const abort = new AbortController();
    const timer = setTimeout(() => abort.abort(), 10_000);
    try {
      return await json("/assistant/stop", { method: "POST", signal: abort.signal, body: JSON.stringify({ turn_id: turnId }) });
    } catch { return { stopped: false }; }
    finally { clearTimeout(timer); }
  },
  conversations: (projectId) => json(`/assistant/conversations${q(projectId)}`).then((r) => r.conversations || []),
  conversation: (projectId, cid) => json(`/assistant/conversations/${encodeURIComponent(cid)}${q(projectId)}`),
  deleteConversation: (projectId, cid) => json(`/assistant/conversations/${encodeURIComponent(cid)}${q(projectId)}`, { method: "DELETE" }),
  transcribeStatus: () => json("/transcribe/status").catch(() => ({ available: false })),
  async transcribe(blob, filename = "clip.webm", signal) {
    const form = new FormData();
    form.append("file", blob, filename);
    const abort = new AbortController();
    const cancel = () => abort.abort();
    if (signal?.aborted) cancel();
    signal?.addEventListener("abort", cancel, { once: true });
    let timedOut = false;
    const timer = setTimeout(() => { timedOut = true; cancel(); }, 75_000);
    try {
      const res = await authedFetch("/api/transcribe", { method: "POST", body: form, signal: abort.signal });
      if (!res.ok) throw await failure(res);
      return await res.json();
    } catch (e) {
      if (timedOut) throw codedError("timeout", "Transcription took too long. Try a shorter recording or type your message.");
      throw e;
    } finally { clearTimeout(timer); signal?.removeEventListener("abort", cancel); }
  },
  // `path` is already stripped of /api (assistantTurns.downloadPath).
  async download(path, fallbackName) {
    const res = await authedFetch(`/api${path}`);
    if (!res.ok) throw await failure(res);
    const blob = await res.blob();
    const cd = res.headers.get("Content-Disposition") || "";
    const name = downloadFilename(cd, fallbackName);
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = safeFilename(name);
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  },
};
