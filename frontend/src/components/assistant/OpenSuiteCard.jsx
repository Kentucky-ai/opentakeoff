// A model's finds that have a suite screen (components/CvSuite.jsx) open it when the answer arrives: the door detector's
// doors open the Doors suite, the door schedule in the split below the plan and each door's swing on it (owner
// 2026-12-01). Once per answer in this window, and only for an answer that arrived in it (live): a card reloaded with an
// old conversation shows its button and never moves the canvas. Like RunResultCard's takeoff suites; the button opens it again.
import { useEffect } from "react";
import { useNavigate } from "react-router";
import { requestOpenSheet } from "../../lib/assistantContext.js";
import { tx } from "../../i18n/index.js";

const OPENED = new Set();
const NAMES = { doors: "Doors", windows: "Windows", walls: "Walls" };

export default function OpenSuiteCard({ link, projectId, runId, live = false }) {
  const nav = useNavigate();
  const pid = link.project_id || projectId;
  const open = () => {
    if (link.sheet_id && !requestOpenSheet(pid, link.sheet_id)) {
      nav(`/projects/${encodeURIComponent(pid)}/canvas?sheet=${encodeURIComponent(link.sheet_id)}`);
    }
    const ev = new CustomEvent("otp:open-suite", { detail: { projectId: pid, kind: link.suite, sheetId: link.sheet_id }, cancelable: true });
    if (window.dispatchEvent(ev)) nav(`/projects/${encodeURIComponent(pid)}/canvas${link.sheet_id ? `?sheet=${encodeURIComponent(link.sheet_id)}` : ""}`);
  };
  useEffect(() => {
    const key = `${pid}|${runId}|${link.suite}|${link.sheet_id || ""}`;
    if (live && !OPENED.has(key)) { OPENED.add(key); open(); }
  }); // eslint-disable-line react-hooks/exhaustive-deps
  const name = NAMES[link.suite] || link.suite;
  return (
    <button type="button" className="as-link-card" onClick={open}>
      <span><strong>{tx("Open the {{name}} panel", { name })}</strong>
        <small>{tx("Check each find against the schedule beside the plan.")}</small></span>
    </button>
  );
}
