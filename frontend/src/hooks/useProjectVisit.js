import { useEffect } from "react";
import { api } from "../api.js";
import { forgetVisit, heartbeat, visitOnce } from "../lib/catchup.js";

// "Since you left" bookkeeping: one visit when a project opens (every catch-up read waits for it, so a return after a
// gap compares from where the person left off), then a heartbeat while the page is visible, at the pace the server
// asks for (well inside its away gap, so moving between a project's pages never reads as having left). Only with
// collaboration storage; a visit that fails is simply not recorded (the next open records it).
export function useProjectVisit(projectId, enabled) {
  useEffect(() => {
    if (!projectId || !enabled) return undefined;
    let stop = null, off = false;
    const start = (seconds) => {
      if (off || stop) return;
      stop = heartbeat(() => { api.projectVisit(projectId).catch(() => {}); }, { interval: Math.max(1, Number(seconds) || 120) * 1000 });
    };
    visitOnce(projectId, () => api.projectVisit(projectId)).then((r) => start(r?.heartbeat_s)).catch(() => start(120));
    return () => { off = true; stop?.(); forgetVisit(projectId); };
  }, [projectId, enabled]);
}
