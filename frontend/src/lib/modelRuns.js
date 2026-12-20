// Model-run analytics, as pure state (no React, no fetch, no window): scripts/test_model_runs.mjs runs it under Node; the app's
// one instance is lib/modelRunEvents.js.
//
// Friction fix (analytics 2026-12-05..09: 12 HVAC runs, none finished; model_run_started/finished sent twice; one run with no outcome):
//  * one run per model at a time (a key: the model, or model:sheet): model_run_started once, however many surfaces see the start
//    (Run models' menu click, then the panel's own Run, used to send it twice);
//  * every started run ends in exactly ONE model_run_finished {model, seconds, items_found} or model_run_failed {model, reason_code}:
//    the flow's own answer, a status poll carried on after the panel closed (follow), a timeout (reason "timeout"), the app closing
//    (reason "app_closed") or the person backing out before it was sent (reason "cancelled");
//  * Run models' menu click only notes the price shown (intend); the run starts where it is really sent.
// Properties are ids, counts and codes only (lib/track.js, backend app_events.ACTIVITY).

export const RUN_TIMEOUT_MS = 20 * 60_000;     // the slowest model (HVAC on a big sheet) finishes well inside this
export const FOLLOW_EVERY_MS = 5_000;
export const FOLLOW_MAX_ERRORS = 3;            // consecutive transient network/5xx poll errors before failing a background run
const INTENT_MS = 2 * 60_000;

const isTransientPollError = (e) => {
  if (!e) return true;
  if (e.paidFeature) return false;
  const s = Number(e.status);
  if (Number.isFinite(s) && s > 0) return s >= 500 || s === 429 || s === 408;
  return true;
};
const CODE = /^[a-z0-9][a-z0-9_.:-]{0,39}$/;
const MODEL = /^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,63}$/;

const code = (s, fallback = "failed") => {
  const v = String(s ?? "").toLowerCase().replace(/[^a-z0-9_.:-]+/g, "_").replace(/^_+/, "").slice(0, 40);
  return CODE.test(v) ? v : fallback;
};

/** The reason code an error from a model run stands for: the paid-feature lock (with the platform's reason when it gave one:
 *  card_required, spend_limit, ...), a timeout, an HTTP status, or the network. */
export function reasonOf(e) {
  if (!e) return "failed";
  const locked = e.paidFeature || null;
  if (locked) return locked.reason ? code(`locked_${locked.reason}`, "paid_feature_locked") : "paid_feature_locked";
  if (e.detail?.code === "spend_limit" || e.detail === "spend_limit") return "spend_limit";
  if (e.status === 402) return "paid_feature_locked";
  if (e.status === 409 && (e.detail?.status === "not_added" || e.detail?.code === "not_added")) return "model_not_added";
  if (e.timeout) return "timeout";
  if (e.status === 422 && /scale/i.test(String(e.message || e.detail || ""))) return "scale_missing";
  if (Number.isFinite(e.status) && e.status > 0) return `http_${e.status}`;
  return "network";
}

/** One set of model runs. `track(name, props)` is lib/track.js; the clock and timers are injected so tests drive them.
 *  `onEnd(model, outcome)` runs once when a run ends (finished or failed): the app asks the platform again for the free AI-takeoff
 *  count then (lib/modelRunEvents.js -> refreshBilling(true)); QA 2026-12-15: "2 left" stayed after the server said 1 left. */
export function createModelRuns({ track = () => {}, onEnd = () => {}, now = () => Date.now(), setTimer = (f, ms) => setTimeout(f, ms),
  clearTimer = (t) => clearTimeout(t), timeoutMs = RUN_TIMEOUT_MS, followEveryMs = FOLLOW_EVERY_MS, followMaxErrors = FOLLOW_MAX_ERRORS } = {}) {
  const runs = new Map();      // key -> { model, at, timer, follow }
  const intents = new Map();   // model -> { props, at }
  const addedSent = new Set();
  const send = (name, props) => { try { track(name, props); } catch { /* analytics never break a run */ } };
  const ended = (model, outcome) => { try { Promise.resolve(onEnd(model, outcome)).catch(() => {}); } catch { /* never breaks a run */ } };
  const keyOf = (model, key) => String(key || model);
  const end = (key) => {
    const r = runs.get(key);
    if (!r) return null;
    runs.delete(key);
    if (r.timer) clearTimer(r.timer);
    if (r.follow) clearTimer(r.follow);
    return r;
  };
  const api = {
    /** Run models' menu: the price the person saw for `model` (rides the start when it comes soon after). */
    intend(model, props = {}) { if (MODEL.test(String(model))) intents.set(String(model), { props: { ...props }, at: now() }); },
    /** A run was sent. false when one is already open for this key (the second surface of the same run). */
    start(model, props = {}, key) {
      const m = String(model);
      if (!MODEL.test(m)) return false;
      const k = keyOf(m, key);
      if (runs.has(k)) return false;
      const intent = intents.get(m);
      intents.delete(m);
      const fromIntent = intent && now() - intent.at <= INTENT_MS ? intent.props : {};
      const r = { model: m, at: now(), timer: null, follow: null };
      r.timer = setTimer(() => api.fail(m, "timeout", k), timeoutMs);
      runs.set(k, r);
      send("model_run_started", { sheets: 1, ...fromIntent, ...props, model: m });
      return true;
    },
    /** Start only when Run models asked for this model a moment ago (a read that is otherwise passive, like the doors read
     *  each sheet gets when the Doors panel opens, is a run only when the person asked for one). */
    startIfIntended(model, props = {}, key) {
      const intent = intents.get(String(model));
      if (!intent || now() - intent.at > INTENT_MS) return false;
      return api.start(model, props, key);
    },
    isOpen: (model, key) => runs.has(keyOf(String(model), key)),
    open: () => [...runs.keys()],
    /** The run finished with `items_found` items. false when no run of this key is open (a cached answer read on open). */
    finish(model, { items_found = 0 } = {}, key) {
      const r = end(keyOf(String(model), key));
      if (!r) return false;
      const n = Math.max(0, Math.round(Number(items_found) || 0));
      send("model_run_finished", { model: r.model, seconds: Math.max(0, Math.round((now() - r.at) / 1000)), items_found: n });
      ended(r.model, "finished");
      return true;
    },
    /** The run failed for `reason` (a code, or an error: reasonOf). false when none is open. */
    fail(model, reason, key) {
      const r = end(keyOf(String(model), key));
      if (!r) return false;
      send("model_run_failed", { model: r.model, reason_code: typeof reason === "string" ? code(reason) : reasonOf(reason) });
      if (reason !== "app_closed") ended(r.model, "failed");   // a failed run may still have used a free sheet: asked again either way
      return true;
    },
    /** A status answer for an open run: {state: "done", items} | {state: "failed", reason} | {state: "not_started"} | anything else (still running). */
    observe(model, outcome, key) {
      if (!outcome) return false;
      if (outcome.state === "done") return api.finish(model, { items_found: outcome.items }, key);
      if (outcome.state === "failed") return api.fail(model, outcome.reason || "failed", key);
      if (outcome.state === "not_started") return api.fail(model, outcome.reason || "job_not_found", key);
      return false;
    },
    /** The panel that started the run went away while it runs: keep asking `poll()` (-> an outcome as observe takes) every few
     *  seconds until it ends; the timeout still stands. Tolerates transient network/5xx poll errors up to `followMaxErrors`
     *  consecutive failures; non-transient refusals (e.g. 402/403) fail immediately. */
    follow(model, poll, key) {
      const k = keyOf(String(model), key);
      const r = runs.get(k);
      if (!r || r.follow || typeof poll !== "function") return false;
      r.errors = 0;
      const onError = (cur, e) => {
        if (runs.get(k) !== cur) return;
        if (isTransientPollError(e)) {
          cur.errors = (cur.errors || 0) + 1;
          if (cur.errors < Math.max(1, followMaxErrors)) {
            cur.follow = setTimer(tick, followEveryMs);
            return;
          }
        }
        api.fail(model, e, k);
      };
      const tick = () => {
        const cur = runs.get(k);
        if (!cur) return;
        cur.follow = null;
        let p;
        try { p = Promise.resolve(poll()); } catch (e) { onError(cur, e); return; }
        p.then((o) => {
          if (runs.get(k) !== cur) return;
          cur.errors = 0;
          if (!api.observe(model, o, k)) cur.follow = setTimer(tick, followEveryMs);
        }, (e) => onError(cur, e));
      };
      r.follow = setTimer(tick, followEveryMs);
      return true;
    },
    /** A model was added in the Marketplace: model_added once per model per app run (a flapping answer — added, not yet,
     *  added — sent it twice). */
    added(model) {
      const m = String(model || "");
      if (!MODEL.test(m) || addedSent.has(m)) return false;
      addedSent.add(m);
      send("model_added", { model: m });
      return true;
    },
    /** The app is closing: every open run ends now (it may still finish on the server; the funnel must not hang). */
    closeAll(reason = "app_closed") {
      for (const k of [...runs.keys()]) { const r = runs.get(k); api.fail(r.model, reason, k); }
    },
  };
  return api;
}
