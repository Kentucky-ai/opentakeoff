// "Your AI agent is working: placing shapes on A101" while an agent's writing calls are landing on this project (demo
// 2026-11-21: the estimator could not tell an agent's changes from their own). Polls GET /api/projects/{id}/agent-activity
// every few seconds while the canvas is visible; nothing shows when no agent wrote in the last 20 s.
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { activityText } from "../lib/agentActivity.js";

export default function AgentActivityChip({ projectId, sheetLabel, intervalMs = 4000 }) {
  const [a, setA] = useState(null);
  useEffect(() => {
    if (!projectId) return undefined;
    let dead = false;
    const tick = () => {
      if (typeof document !== "undefined" && document.hidden) return;
      api.agentActivity(projectId).then((r) => { if (!dead) setA(r); }, () => {});
    };
    tick();
    const t = setInterval(tick, intervalMs);
    return () => { dead = true; clearInterval(t); };
  }, [projectId, intervalMs]);
  const text = activityText(a, sheetLabel);
  if (!text) return null;
  return (
    <div role="status" aria-live="polite" data-testid="agent-activity"
      style={{ position: "absolute", top: 10, left: "50%", transform: "translateX(-50%)", zIndex: 30, pointerEvents: "none",
        padding: "4px 10px", borderRadius: 999, fontSize: 12, fontWeight: 600, background: "var(--surface, #fff)",
        color: "var(--ink, #0e1a2e)", border: "1px solid var(--cobalt, #2f6fd8)", boxShadow: "0 1px 4px rgba(0,0,0,.15)" }}>
      <span aria-hidden="true" style={{ display: "inline-block", width: 7, height: 7, borderRadius: 7, background: "var(--cobalt, #2f6fd8)", marginRight: 6 }} />
      {text}
    </div>
  );
}
