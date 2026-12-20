// Revisions this TAB's own writes produced, read from each response's X-Model-Revs header
// (api.onModelRevisions). Identity is the tab, never the person's name: the same estimator
// writing through the assistant, an agent acting on their behalf, or a second tab is
// somebody else to this page, and that change must still refresh it.
export function ownRevisions() {
  const revs = new Set();
  return {
    add(rev) { if (Number.isInteger(rev)) revs.add(rev); },
    clear() { revs.clear(); },
    // every revision after `from`, up to and including `to`, was one of this tab's saves
    only(from, to) {
      for (let rev = from + 1; rev <= to; rev++) if (!revs.has(rev)) return false;
      return true;
    },
    // a baseline moves across this tab's own saves: it has seen them, it made them
    advance(base) {
      let rev = base;
      while (revs.has(rev + 1)) rev++;
      return rev;
    },
  };
}

// The estimate writes this TAB has in flight, per project. A write's base revision is read when it is sent; while another
// of this tab's own writes is still on its way, that revision is about to be stale by this tab's own doing (tester
// 2026-12-15: the canvas's send and the Estimate's bring-in on the way in left together, and the second was refused as
// "The estimate changed while you were editing"). `settled(projectId)` waits them out (at most `limitMs`), after which
// their revisions are known (X-Model-Revs, ownRevisions) and the next write's base includes them.
export function ownWrites({ limitMs = 15000, setTimer = setTimeout, clearTimer = clearTimeout } = {}) {
  const live = new Map();
  return {
    track(projectId, promise) {
      if (!projectId || !promise || typeof promise.then !== "function") return promise;
      const set = live.get(projectId) || new Set();
      live.set(projectId, set);
      const done = Promise.resolve(promise).then(() => {}, () => {});
      set.add(done);
      done.then(() => { set.delete(done); if (!set.size && live.get(projectId) === set) live.delete(projectId); });
      return promise;
    },
    pending(projectId) { return live.get(projectId)?.size || 0; },
    settled(projectId) {
      const set = live.get(projectId);
      if (!set?.size) return Promise.resolve();
      let timer;
      return Promise.race([Promise.all([...set]), new Promise((resolve) => { timer = setTimer(resolve, limitMs); })])
        .then(() => { clearTimer(timer); });
    },
  };
}
// this tab's: api.js tracks every estimate write it sends (estimateWriteArgs), the canvas's sends included
export const tabModelWrites = ownWrites();

// A revision belongs to the model being edited, never to a poll's observation.
export function refreshAction({ localRev, remote, own, focused, busy, visible }) {
  if (!visible || busy || !remote || remote.rev <= localRev) return "none";
  if (own?.only(localRev, remote.rev)) return "refresh";   // only our own saves: apply, never a banner
  return focused ? "banner" : "refresh";
}

// A model at `rev` arriving at a page that shows `localRev`: "ignore" an older one; "banner"
// a newer one carrying somebody else's change while a draft is open (applying it would replace
// the text under the cursor); otherwise "apply" — always, for a response to this tab's own write.
export function incomingModel({ localRev, rev, own, drafting }) {
  if (rev < localRev) return "ignore";
  if (rev > localRev && drafting && !own?.only(localRev, rev)) return "banner";
  return "apply";
}

export function conflictList(error) {
  return error?.status === 409 && error.detail?.error === "field_conflict"
    ? (error.detail.conflicts || []).map((c) => ({ ...c })) : [];
}

// The model a write answered with, or null when it answered with something else. Several writes
// (alternates, estimate edits...) return a small receipt that also carries `rev`; adopting that as
// the page's model dropped scope_items and blanked the whole page (Add alternate did exactly that).
export function modelFromWrite(result) {
  if (!result || typeof result !== "object") return null;
  if (result.model && typeof result.model === "object") return result.model;
  return Number.isInteger(result.rev) && Array.isArray(result.scope_items) ? result : null;
}

// Last argument is the optional revision in each API method's public signature.
export const estimateWriteArgs = {
  edit: 3, createRfi: 2, resolveRfi: 3, deleteRfi: 2,
  setScopeMeasure: 4, setContainerRounding: 2, setAtticStock: 2,
  setEstimatingRule: 3, updateGeneral: 2, upsertAlternate: 2,
  answerQuestion: 3, raiseQuestion: 2, deleteQuestion: 2,
  buildEstimate: 1, travelDistance: 1, buildRfq: 1, patchRfq: 2,
  siteWalk: 1, exportVersion: 1, applyTemplate: 2,
  estimateTemplateApply: 2, mergeScope: 3, commitCanvas: 3,
};

// Methods whose edited body is not the argument just before the revision.
const bodyArgIndex = { setScopeMeasure: 2 };

export function conflictRetryArgs(method, args, conflicts, choices) {
  const next = structuredClone(args);
  const body = method === "edit" ? next[2]?.fields : next[bodyArgIndex[method] ?? estimateWriteArgs[method] - 1];
  if (body && typeof body === "object") {
    if ("margin_pct" in body && conflicts.some((c) => c.field.endsWith("_margin_pct"))) {
      body.labor_margin_pct ??= body.margin_pct;
      body.material_margin_pct ??= body.margin_pct;
      delete body.margin_pct;
    }
    conflicts.forEach((conflict, i) => {
      if (choices[i] !== "theirs") return;
      const keys = conflict.field.split(".");
      let target = body;
      for (const key of keys.slice(0, -1)) target = target[key] ??= {};
      target[keys.at(-1)] = conflict.theirs;
    });
  }
  return next;
}

export function versionedEstimateApi(source, { getRev, onConflict, onStale, onBusy, onSaved, writes = null }) {
  const client = { ...source };
  for (const [method, index] of Object.entries(estimateWriteArgs)) {
    if (typeof source[method] !== "function") continue;
    client[method] = (...args) => {
      // this tab's own writes already in flight go first: their revisions are this write's base, never a conflict
      // (`writes`: ownWrites; the wait is taken before this write joins it, so a write never waits for itself)
      const ahead = writes ? writes.settled(args[0]) : null;
      const run = (async () => {
        const snapshot = structuredClone(args);
        onBusy(1);
        try {
          if (ahead) await ahead;
          let revision = getRev(), attempt = snapshot;
          for (;;) {
            const call = [...attempt];
            call[index] = revision;
            try {
              const result = await source[method](...call);
              await onSaved(result);
              return result;
            } catch (error) {
              const conflicts = conflictList(error);
              if (!conflicts.length) {
                if (error?.status === 409 && error.detail?.error === "stale_model_rev") onStale(error.detail);
                throw error;
              }
              const choices = await onConflict(error, conflicts);
              if (!choices || choices.every((choice) => choice === "theirs")) {
                const cancelled = new Error("");
                cancelled.cancelled = true;
                throw cancelled;
              }
              attempt = conflictRetryArgs(method, attempt, conflicts, choices);
              revision = error.detail.current_rev;
            }
          }
        } finally { onBusy(-1); }
      })();
      return writes ? writes.track(args[0], run) : run;
    };
  }
  return client;
}
