// One project channel and a durable operation outbox. Pages supply their snapshot adapter.
import { apiWithHeaders } from "../api.js";
import { estimateWriteArgs } from "./modelSync.js";
import { authedFetch } from "../authToken.js";

const shared = new Map();
const clone = (value) => JSON.parse(JSON.stringify(value));

export function parseSse(buffer) {
  const chunks = buffer.replace(/\r\n/g, "\n").split("\n\n");
  const rest = chunks.pop();
  const messages = chunks.map((chunk) => chunk.split("\n").filter((line) => line.startsWith("data:")).map((line) => line.slice(5).trimStart()).join("\n"))
    .filter(Boolean).map((data) => JSON.parse(data));
  return { messages, rest };
}

export async function fetchSse(url, callbacks) {
  const abort = new AbortController();
  const task = (async () => {
    try {
      const response = await authedFetch(url, { signal: abort.signal });
      if (!response.ok) throw Object.assign(new Error("Live connection refused"), { status: response.status });
      callbacks.open();
      const reader = response.body.getReader(), decoder = new TextDecoder();
      let buffer = "";
      try {
        while (!abort.signal.aborted) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const parsed = parseSse(buffer); buffer = parsed.rest;
          for (const message of parsed.messages) callbacks.message(message);
        }
      } finally { reader.releaseLock(); }
      if (!abort.signal.aborted) callbacks.close();
    } catch (error) { if (!abort.signal.aborted) callbacks.close(error); }
  })();
  return { close: () => abort.abort(), task };
}

async function sendOperations(projectId, operations, baseSeq, sessionId, userId) {
  if (operations.some(op => ["model_write","comment_write","history_write","proposal_write"].includes(op.kind))) {
    if (operations.length !== 1 || !["model_write","comment_write","history_write","proposal_write"].includes(operations[0].kind)) throw Object.assign(new Error("Invalid project command batch"), {status:400});
    const op=operations[0], {method,args}=op.fields;
    const allowed=op.kind==="proposal_write"?method==="reviewEstimateProposal":op.kind==="history_write"?["revertProject","restoreProject"].includes(method):op.kind==="comment_write"?["createComment","patchComment"].includes(method):Object.hasOwn(estimateWriteArgs,method);
    if (!allowed || args[0] !== projectId) throw Object.assign(new Error("Invalid project command"),{status:400});
    const client=apiWithHeaders({"X-OTP-Client-Op-Id":op.client_op_id,"X-OTP-User-Id":userId,"X-OTP-Session-Id":sessionId,"Prefer":"return=minimal"});
    try {
      const result=await client[method](...args);
      if(!result?._syncReceipt)throw new Error("The estimate response did not include its saved sequence.");
      return {seq:result._syncReceipt.seq,ops:[{client_op_id:op.client_op_id}],result:op.kind!=="model_write"?result.result.body:result.result};
    } catch(error) {
      if(error.detail?.error==='write_already_saved'&&error.detail.saved)return {seq:error.detail.seq,ops:[{client_op_id:op.client_op_id}],recovered:true};
      throw error;
    }
  }
  const response = await authedFetch(`/api/projects/${encodeURIComponent(projectId)}/ops`, {
    method: "POST", headers: { "Content-Type": "application/json", "X-OTP-Session-Id": sessionId, "X-OTP-User-Id": userId },
    body: JSON.stringify({ ops: operations, base_seq: baseSeq }),
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw Object.assign(new Error(body.detail?.message || "The change could not save."), { status: response.status, detail: body.detail });
  return body;
}

/** The ops of a refused batch that can never be sent as they are (null: not that kind of refusal). The server refuses
 *  a whole batch; these are the records it named. `entity_gone` on an edit is handled by the caller (dropped quietly:
 *  a teammate's delete is the last word); here it is a CREATE — a restore built on a base older than a teammate's
 *  delete. The person's own delete never refuses their redo (backend collab/apply.py _deleted_by). */
export function refusedRecordOps(ops, status, detail) {
  if (status !== 409 || !detail || !Array.isArray(ops)) return null;
  let hit = [];
  if (detail.error === "idempotency_key_reused" && detail.client_op_id) hit = ops.filter((op) => op.client_op_id === detail.client_op_id);
  else if (detail.kind && detail.id != null && (detail.error === "condition_gone" || ((detail.error === "entity_gone" || detail.error === "entity_exists")
    && ops.some((op) => op.kind === detail.kind && op.id === detail.id && op.op === "create")))) {
    hit = ops.filter((op) => op.kind === detail.kind && op.id === detail.id);
  }
  return hit.length ? hit : null;
}

// The server sends a ping every PING_SECONDS (20s, backend/collab/live.py) on both transports. A
// half-open socket (sleep, a NAT that dropped the flow) never closes on its own, so a channel that
// has heard nothing for 2.5 pings is treated as closed and reconnected.
export const LIVE_WATCHDOG_MS = 50_000;

// Coming back online or to a visible tab retries now instead of waiting out a long backoff.
function browserWake(fn) {
  const win = globalThis.window, doc = globalThis.document;
  if (!win?.addEventListener) return () => {};
  const visible = () => { if (doc?.visibilityState === "visible") fn(); };
  win.addEventListener("online", fn); doc?.addEventListener?.("visibilitychange", visible);
  return () => { win.removeEventListener("online", fn); doc?.removeEventListener?.("visibilitychange", visible); };
}

export function createLiveSync({ projectId, userId, initialSeq = 0, origin = globalThis.location?.origin || "http://localhost",
  websocket = (url) => new WebSocket(url), sse = fetchSse, send = sendOperations,
  storage, uuid = () => crypto.randomUUID(),
  timer = (fn, delay) => setTimeout(fn, delay), cancelTimer = (handle) => clearTimeout(handle),
  random = Math.random, wake = browserWake, watchdogMs = LIVE_WATCHDOG_MS,
  // its own clock, unref'd under Node: the watchdog must never be what keeps a process or a queue alive
  watchTimer = (fn, delay) => { const handle = setTimeout(fn, delay); handle?.unref?.(); return handle; }, cancelWatch = (handle) => clearTimeout(handle),
  onResync = null, onError = () => {}, live = true }) {
  if (!Number.isSafeInteger(initialSeq) || initialSeq < 0) throw new Error("Invalid initial sequence");
  if (!projectId || !userId) throw new Error("A project and stable account ID are required for live sync.");
  const key = `otp:outbox:${origin}:${userId}:${projectId}`;
  const sessionId = uuid();
  const handlers = new Map();
  let lastSeq = initialSeq, generation = 0, transport = null, retry = null, watchdog = null, unwake = null;
  let presenceConnection = null;
  let active = false, online = false, paused = false, failures = 0, attempt = 0, mode = "ws";
  let outbox = [], pumping = false, lastConflict = null, inbox = Promise.resolve(), gaps = 0;
  if (storage === undefined) { try { storage = globalThis.sessionStorage; } catch (error) { onError(error); } }
  try {
    const saved = JSON.parse(storage?.getItem(key) || "[]");
    if (Array.isArray(saved) && saved.every((item) => Number.isSafeInteger(item.baseSeq) && item.baseSeq >= 0 && Array.isArray(item.ops) && item.ops.every((op) => typeof op.client_op_id === "string"))) outbox = saved;
  } catch (error) { onError(error); }
  // Every client_op_id this tab queued, kept past its ack: the live channel echoes our own ops back
  // (often AFTER the ack), and the canvas must know them from another writer's (annReconcile.ownEchoIds).
  const ownIds = new Set();
  const remember = (ops) => {
    for (const op of ops) if (typeof op.client_op_id === "string") ownIds.add(op.client_op_id);
    for (const id of ownIds) { if (ownIds.size <= 20000) break; ownIds.delete(id); }   // oldest first
  };
  remember(outbox.flatMap((item) => item.ops));
  function persist() {
    try { storage?.setItem(key, JSON.stringify(outbox)); }
    catch (error) { onError(Object.assign(new Error("This tab cannot retain unsent changes after a reload."), { cause: error })); }
  }
  function notify(kind, value, packet) {
    return Promise.all([...(handlers.get(kind) || [])].map((fn) => Promise.resolve().then(() => fn(value, packet))));
  }
  function status() { void notify("status", { online, mode, paused, pending: outbox.length, lastSeq }).catch(onError); }
  function disconnect() {
    generation += 1;
    online = false;
    if (retry != null) cancelTimer(retry);
    if (watchdog != null) cancelWatch(watchdog);
    retry = null; watchdog = null;
    transport?.close(); transport = null;
    status();
  }
  async function resync(packet) {
    if (paused) return;
    paused = true; disconnect();
    const token = generation;
    try { await notify("resync", packet); } catch (error) { onError(error); }
    async function recover() {
      if (!active || generation !== token || !onResync) return;
      try {
        const snapshot = await onResync(packet);
        if (!active || generation !== token) return;
        if (!Number.isSafeInteger(snapshot?.seq) || snapshot.seq < 0) throw new Error("The snapshot did not include a valid sequence.");
        api.hydrate(snapshot.seq);
      } catch (error) {
        if (!active || generation !== token) return;
        onError(error);
        if (error.status && error.status < 500) return;
        retry = timer(() => { retry = null; void recover(); }, backoff());
      }
    }
    await recover();
  }
  // ±25% jitter, so every tab a server restart dropped does not reconnect in the same second
  function backoff() { return Math.round(Math.min(1000 * 2 ** attempt++, 30000) * (0.75 + random() * 0.5)); }
  function reconnect() {
    disconnect();
    if (!active || paused) return;
    retry = timer(() => { retry = null; connect(); }, backoff());
  }
  function listen(token) {
    if (watchdog != null) cancelWatch(watchdog);
    watchdog = watchTimer(() => { watchdog = null; if (token === generation && active && online) reconnect(); }, watchdogMs);
  }
  async function consume(packet, token) {
    if (!packet || typeof packet.type !== "string") return resync({ type: "resync", reason: "invalid_message" });
    if (packet.project_id && packet.project_id !== projectId) return;
    if (packet.type === "resync") return resync(packet);
    if (packet.type === "error") {
      paused = true; disconnect();
      onError(Object.assign(new Error("Your project access changed. Reload before editing."), { detail: packet }));
      return;
    }
    if (packet.type !== "ops") { await notify(packet.type, packet); return; }
    if (!Array.isArray(packet.ops) || !Number.isSafeInteger(packet.seq_to)) return resync({ type: "resync", reason: "invalid_message" });
    if (packet.ops.some((op) => !Number.isSafeInteger(op?.seq) || typeof op.kind !== "string")) return resync({ type: "resync", reason: "invalid_message" });
    const fresh = packet.ops.filter((op) => op.seq > lastSeq);
    if (!fresh.length) { if (packet.seq_to > lastSeq) return resync({ type: "resync", reason: "invalid_message" }); return; }
    if (fresh.some((op, index) => !Number.isSafeInteger(op.seq) || op.seq !== lastSeq + index + 1) || fresh.at(-1).seq !== packet.seq_to) {
      if (++gaps > 1) return resync({ type: "resync", reason: "sequence_gap" });
      reconnect(); return; // reconnect catch-up starts at the last fully applied sequence
    }
    try {
      await notify("*", fresh, packet);
      for (const kind of new Set(fresh.map((op) => op.kind))) await notify(kind, fresh.filter((op) => op.kind === kind), packet);
      if (token !== generation || !active || paused) return;
      lastSeq = packet.seq_to;
      failures = 0; attempt = 0;
      gaps = 0;
      status();
    } catch (error) { onError(error); await resync({ type: "resync", reason: "apply_failed" }); }
  }
  function receive(packet, token) {
    if (token === generation && online) listen(token);   // any packet, a ping included, proves the channel live
    inbox = inbox.then(() => token === generation && active && !paused ? consume(packet, token) : null).catch((error) => { onError(error); });
  }
  function connect() {
    if (!active || paused) return;
    const token = ++generation;
    presenceConnection = `${sessionId}_${token}`;
    if (!live) { mode = "poll"; online = true; status(); void pump(); return; }
    const path = `/api/projects/${encodeURIComponent(projectId)}/live${mode === "ws" ? "/ws" : ""}?presence_id=${encodeURIComponent(presenceConnection)}&last_seq=${lastSeq}`;
    // a socket that opened was not a failure, and the next drop starts its backoff over
    const opened = () => { if (token === generation && active) { online = true; attempt = 0; if (mode === "ws") failures = 0; listen(token); status(); void pump(); } };
    const closed = (error) => {
      if (token !== generation || !active) return;
      if (error?.status === 404 && !error.fromClose) { void resync({ type: "resync", reason: "live_unavailable" }); return; }   // HTTP 404 on the stream: no live channel (files mode)
      // 4401 on a socket that opened: the session it was opened with expired — a new
      // handshake carries the refreshed cookie, and a sign-in that is really gone is refused there instead.
      if (error?.status === 401 && error.fromClose) { reconnect(); return; }
      if (error?.status === 401 || error?.status === 403 || error?.status === 404) { paused = true; disconnect(); onError(error); return; }
      if (mode === "ws" && ++failures >= 2) mode = "sse";
      reconnect();
    };
    if (mode === "ws") {
      try {
        transport = websocket(new URL(path, origin).href.replace(/^http/, "ws"));
        transport.onopen = opened;
        transport.onmessage = (event) => { try { receive(JSON.parse(event.data), token); } catch (error) { onError(error); void resync({ type: "resync", reason: "invalid_message" }); } };
        // The server closes an accepted socket with 4401/4403/4404 when the seat, membership or project is gone.
        // 1013: the server accepted the upgrade only to refuse it (OTP_LIVE_TRANSPORT=sse). That socket "opened", which
        // resets the failure count, so without this the client would retry WebSockets forever and never reach SSE.
        transport.onclose = (event) => { if (event?.code === 1013 && failures < 1) failures = 1; closed(event?.code === 4401 || event?.code === 4403 || event?.code === 4404
          ? Object.assign(new Error("Live connection refused"), { status: event.code - 4000, fromClose: true }) : undefined);};
        transport.onerror = () => {}; // close performs the single retry transition
      } catch (error) { closed(error); }
    } else {
      Promise.resolve(sse(new URL(path, origin).href, { open: opened, message: (packet) => receive(packet, token), close: closed }))
        .then((value) => { if (token === generation && active) transport = value; else value?.close(); }).catch(closed);
    }
  }
  async function pump() {
    if (pumping || !active || !online || paused) return;
    pumping = true;
    try {
      while (outbox.length && active && online && !paused) {
        const item = outbox[0];
        try {
          const receipt = await send(projectId, clone(item.ops), item.baseSeq, sessionId, userId);
          const accepted = new Set(item.ops.map((op) => op.client_op_id));
          outbox = outbox.map((pending) => ({ ...pending, ops: pending.ops.filter((op) => !accepted.has(op.client_op_id)) })).filter((pending) => pending.ops.length);
          persist();
          if (active) { try { await notify("ack", receipt); } catch (error) { onError(error); } }
          status();
        } catch (error) {
          if (error.status === 423 && (error.detail || error.body?.detail)?.error === "sheet_locked") {
            // A teammate holds a sheet this batch touches (backend/collab/claims.py). Nothing in it saved, and retrying
            // cannot help until they release it: drop just this batch, let the page roll its optimistic change back
            // ("rejected"; "discard" settles anyone awaiting its ack) and say why. The session stays live.
            const dropped = new Set(item.ops.map((op) => op.client_op_id));
            outbox = outbox.map((pending) => ({ ...pending, ops: pending.ops.filter((op) => !dropped.has(op.client_op_id)) })).filter((pending) => pending.ops.length);
            persist();
            onError(error);
            try { await notify("rejected", { error, item: clone(item) }); } catch (handlerError) { onError(handlerError); }
            try { await notify("discard", { ops: item.ops.map((op) => ({ client_op_id: op.client_op_id })), rejected: true }); } catch (handlerError) { onError(handlerError); }
            status();
            continue;
          }
          const detail = error.detail || error.body?.detail;
          const refused = refusedRecordOps(item.ops, error.status, detail);
          if (refused) {
            // A write the server can never take as sent, however often it is retried: a takeoff on a condition a
            // teammate deleted, a restore over a teammate's newer delete, an id reused for a different write. Pausing
            // the session over it wedged the tab for good — every later edit stayed local and a reload replayed the
            // same refused op (FINAL3 run, N1). Drop just those ops, let the page refetch and roll that record back
            // ("rejected"; it says plainly what was not saved), and send everything else.
            const dropped = new Set(refused.map((op) => op.client_op_id));
            outbox = outbox.map((pending) => ({ ...pending, ops: pending.ops.filter((op) => !dropped.has(op.client_op_id)) })).filter((pending) => pending.ops.length);
            persist();
            onError(error);
            try { await notify("rejected", { error, item: { ...clone(item), ops: clone(refused) } }); } catch (handlerError) { onError(handlerError); }
            try { await notify("discard", { ops: refused.map((op) => ({ client_op_id: op.client_op_id })), rejected: true }); } catch (handlerError) { onError(handlerError); }
            status();
            continue;
          }
          if (error.status === 409 && detail?.error === "entity_gone" && detail.kind && detail.id != null) {
            // A teammate deleted a record this batch edits (an edit and their delete crossed). The delete is the last
            // word: drop just the edits of that record and send the rest — pausing the session over it showed both
            // editors "Another editor changed this value" and dropped their live channel (FINAL2 run, 2026-11-01).
            // A create is never dropped here: a restore of a deleted record is a real conflict for the person.
            const stale = new Set(item.ops.filter((op) => op.kind === detail.kind && op.id === detail.id && op.op !== "create").map((op) => op.client_op_id));
            if (stale.size) {
              outbox = outbox.map((pending) => ({ ...pending, ops: pending.ops.filter((op) => !stale.has(op.client_op_id)) })).filter((pending) => pending.ops.length);
              persist();
              try { await notify("discard", { ops: [...stale].map((client_op_id) => ({ client_op_id })), gone: { kind: detail.kind, id: detail.id } }); } catch (handlerError) { onError(handlerError); }
              status();
              continue;
            }
          }
          if (error.status && error.status < 500) {
            paused = true; disconnect();
            lastConflict = { error, item: clone(item) };
            try { await notify("conflict", lastConflict); } catch (handlerError) { onError(handlerError); }
          } else reconnect();
          onError(error);
          break;
        }
      }
    } finally { pumping = false; status(); }
  }
  const api = {
    get lastSeq() { return lastSeq; }, get online() { return online; }, get mode() { return mode; },
    get sending() { return pumping; }, get lastConflict() { return lastConflict; },
    get pending() { return clone(outbox); }, get paused() { return paused; },
    isOwn(clientOpId) { return ownIds.has(clientOpId); },
    subscribe(kind, handler) { if (!handlers.has(kind)) handlers.set(kind, new Set()); handlers.get(kind).add(handler); return () => handlers.get(kind)?.delete(handler); },
    async publishPresence(value, { leave = false } = {}) {
      if (!leave && (!active || !online || mode === "poll")) return;
      const body = { ...value, type: "presence" };
      if (!leave && mode === "ws" && transport?.send) { transport.send(JSON.stringify(body)); return; }
      const response = await authedFetch(`/api/projects/${encodeURIComponent(projectId)}/live/presence`, {
        method: leave ? "DELETE" : "POST", keepalive: leave,
        headers: { "Content-Type": "application/json", "X-OTP-Presence-Connection": presenceConnection }, body: JSON.stringify(body),
      });
      if (!response.ok && response.status !== 404) throw Object.assign(new Error("Presence is reconnecting."),{status:response.status});
    },
    start() {
      if (active) return;
      active = true;
      unwake = wake(() => { if (active && !paused && !online && retry != null) { attempt = 0; disconnect(); connect(); } });
      connect();
    },
    stop() { active = false; unwake?.(); unwake = null; disconnect(); },
    setCallbacks({ onResync: nextResync = null, onError: nextError = () => {} }) { onResync = nextResync; onError = nextError; },
    setLive(enabled) {
      if (live === !!enabled) return;
      live = !!enabled; mode = live ? "ws" : "poll"; failures = 0;
      if (paused) status();
      else { disconnect(); if (active) connect(); }
    },
    hydrate(sequence, { resume = true } = {}) {
      if (!Number.isSafeInteger(sequence) || sequence < 0) throw new Error("Invalid snapshot sequence");
      lastSeq = sequence; if (resume) { paused = false; lastConflict = null; } attempt = 0; gaps = 0;
      disconnect(); if (active) connect();
    },
    enqueue(operations, baseSeq = lastSeq) {
      if (!Number.isSafeInteger(baseSeq) || baseSeq < 0 || !Array.isArray(operations) || !operations.length) throw new Error("Invalid operation batch");
      const groupId = uuid();
      const item = { baseSeq, ops: clone(operations).map((op) => ({ ...op, client_op_id: op.client_op_id || uuid(), group_id: op.group_id || groupId })) };
      remember(item.ops); outbox.push(item); persist(); status(); void pump();
      return clone(item);
    },
    discard(clientOpId) {
      outbox = outbox.map((item) => ({ ...item, ops: item.ops.filter((op) => op.client_op_id !== clientOpId) })).filter((item) => item.ops.length);
      persist(); status();
      // whoever awaits this op's ack (lib/estimateQueue.js, lib/commentSync.js) must settle: it never will be sent
      void notify("discard", { ops: [{ client_op_id: clientOpId }] }).catch(onError);
    },
  };
  return api;
}

export function acquireProjectSync(options) {
  const key = `${options.origin || globalThis.location?.origin || "http://localhost"}|${options.userId}|${options.projectId}`;
  let entry = shared.get(key);
  if (!entry) {
    entry = { sync: createLiveSync(options), owners: new Map() }; shared.set(key, entry);
    entry.sync.subscribe("status", () => {
      if (!entry.owners.size && !entry.sync.pending.length && !entry.sync.sending && shared.get(key) === entry) shared.delete(key);
    });
  }
  const owner = Symbol(); entry.owners.set(owner, options);
  const refresh = () => {
    const owners = [...entry.owners.values()].reverse();
    entry.sync.setCallbacks({ onResync: owners.find((value) => value.onResync)?.onResync,
      onError: owners.find((value) => value.onError)?.onError });
  };
  refresh(); entry.sync.start();
  let released = false;
  return { sync: entry.sync, release() {
    if (released) return; released = true;
    entry.owners.delete(owner); refresh();
    if (!entry.owners.size) {
      entry.sync.stop();
      // Keep the same queue while an old HTTP response is still in flight. A
      // remount must not race another instance's sessionStorage writes.
      if (!entry.sync.pending.length && !entry.sync.sending) shared.delete(key);
    }
  } };
}
