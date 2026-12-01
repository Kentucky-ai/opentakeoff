// The canvas line that says an AI agent is working (components/AgentActivityChip.jsx).
import { tx } from "../i18n/index.js";
export function activityText(a, sheetLabel = (k) => k) {
  if (!a?.active) return "";
  const who = a.client ? `${a.client} (${a.connector})` : a.connector || "Your AI agent";
  return tx("{{who}} is working: {{v1}}{{v2}}", { who, v1: a.doing || tx("making changes"), v2: a.sheet_id ? ` on ${sheetLabel(a.sheet_id)}` : "" });
}

