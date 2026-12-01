// Live sheet claims and locks for one project (backend collab/claims.py). Reads the state once, then follows the
// project channel's "sheet_locks" packets (and sheet_claim operations), with a slow visible-tab poll as the backstop.
// While this person holds a lock it sends the heartbeat that keeps it; a closed laptop sends none and the lock
// lapses on the server by itself. Files mode answers enabled: false and nothing here does anything.
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { pollWhileVisible } from "../lib/visiblePoll.js";
import { EMPTY_SHEET_STATE, adoptState, heartbeatDelayMs, needsHeartbeat } from "../lib/sheetLocks.js";

export function useSheetLocks(projectId, syncOrRef, enabled = true) {
  const [state, setState] = useState(EMPTY_SHEET_STATE);
  const [, setTick] = useState(0);   // re-renders the "· 12 min" clocks once a minute
  const generation = useRef(0);
  const take = useCallback((next) => { generation.current++; setState((prev) => adoptState(prev, next)); }, []);
  const load = useCallback(async () => {
    if (!projectId) return;
    const token = generation.current;
    try { const next = await api.sheetClaims(projectId); if (token === generation.current) setState((prev) => adoptState(prev, next)); }
    catch { /* keep what we had through a reconnect; the server enforces locks either way */ }
  }, [projectId]);

  useEffect(() => {
    setState(EMPTY_SHEET_STATE);
    if (!enabled || !projectId) return undefined;
    let off = false, unsub = [], retry = 0;
    const attach = () => {
      const sync = syncOrRef?.current !== undefined ? syncOrRef.current : syncOrRef;
      if (!sync?.subscribe) { if (!off) retry = setTimeout(attach, 800); return; }
      unsub = [
        sync.subscribe("sheet_locks", (packet) => { if (!off) take(packet); }),
        sync.subscribe("sheet_claim", () => { if (!off) load(); }),
      ];
    };
    attach();
    load();
    const stop = pollWhileVisible(load, 30000);
    const clock = setInterval(() => setTick((n) => n + 1), 30000);
    return () => { off = true; clearTimeout(retry); stop(); clearInterval(clock); unsub.forEach((fn) => fn?.()); };
  }, [projectId, syncOrRef, enabled, load, take]);

  // The holder's heartbeat. Not tied to tab visibility: a background tab still holds its sheet (browsers throttle
  // timers to about once a minute there, well inside the lock's three-minute life).
  const beating = needsHeartbeat(state);
  useEffect(() => {
    if (!beating || !projectId) return undefined;
    const timer = setInterval(() => { api.sheetLockHeartbeat(projectId).then(take).catch(() => {}); }, heartbeatDelayMs(state));
    return () => clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [beating, projectId, state.heartbeat_seconds, take]);

  const act = useCallback(async (call) => { const next = await call(); take(next); return next; }, [take]);
  const actions = {
    lock: (sheet) => act(() => api.lockSheet(projectId, sheet)),
    unlock: (sheet) => act(() => api.unlockSheet(projectId, sheet)),
    request: (sheet, note) => act(() => api.requestSheet(projectId, sheet, note)),
    handOver: (sheet, to) => act(() => api.handOverSheet(projectId, sheet, to)),
    takeOver: (sheet, reason) => act(() => api.takeOverSheet(projectId, sheet, reason)),
    claim: (sheet, packageId, packageLabel) => act(() => api.claimSheet(projectId, sheet, packageId, packageLabel)),
    releaseClaim: (id) => act(() => api.releaseSheetClaim(projectId, id)),
    reload: load,
  };
  return { ...state, actions };
}
