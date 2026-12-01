// "Share with team" on the canvas: shown only while the signed-in Kentucky AI account has Teams and this project is not shared yet. Sharing
// sends the plans and the takeoff once; teammates join it from Settings › Account & AI and everyone stays in step (backend teams_api.py).
import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { Icon } from "../brand/icons.jsx";
import { useKentuckyExtensions } from "../hooks/useKentuckyExtensions.js";
import { storageText, teamPill } from "../lib/teamStatus.js";
import { tx } from "../i18n/index.js";

// where teammates find Join: the Teams section is on Settings' "Account & AI" tab (pages/Settings.jsx, <TeamsSection />)
// (app e2e 2026-11-25: the toast sent them to "AI & data", which has no Teams section)
export const SHARED = "Shared with your team. Teammates can join it from Settings › Account & AI.";

export default function TeamShareButton({ projectId, shared, status, pending, notices, storage, toast }) {
  const ext = useKentuckyExtensions();
  const told = useRef(new Set());
  useEffect(() => {   // a teammate's value replaced one of ours (same field, they had not seen ours): say so once, with what was replaced
    const fresh = (notices || []).filter((n) => !told.current.has(n.id));
    if (!fresh.length || !projectId) return;
    fresh.forEach((n) => { told.current.add(n.id); toast?.(n.text, { tone: "warning", key: `team-notice-${n.id}` }); });
    api.teamNoticesSeen(projectId, fresh.map((n) => n.id)).catch(() => {});
  }, [notices, projectId, toast]);
  const [busy, setBusy] = useState(false);
  const teams = !!ext.features?.teams;   // the Teams paid feature on the signed-in Kentucky AI account (/api/ka/account)
  if (!projectId) return null;
  if (shared) {   // shown even when Teams is off: a shared project that is not syncing must say so, never look normal
    const pill = teamPill(status, pending, storage);
    const download = async () => {
      try {
        const r = await api.teamPlansDownload(projectId);
        const n = r.downloaded?.length || 0, files = (r.downloaded || []).join(", ");
        toast?.(n === 1 ? tx("Downloaded 1 plan file: {{files}}.", { files }) : n ? tx("Downloaded {{n}} plan files: {{files}}.", { n, files })
          : tx("You already have every plan file your team shared."), { tone: "positive", key: "team-download" });
      } catch (e) { toast?.(e.message || tx("Could not download the shared plans."), { tone: "danger", key: "team-download" }); }
    };
    return <>
      <span className="ot-team-pill" title={pill.title} role="status">
        <span className={`ot-team-dot${pill.live ? " is-live" : ""}`} aria-hidden="true" />{tx("Team")}{pill.label}
      </span>
      {pill.readOnly && <button type="button" className="ot-btn ot-btn-sm" onClick={download} title={storageText(storage)}>{tx("Download shared plans")}</button>}
    </>;
  }
  if (!teams) return null;
  const share = async () => {
    setBusy(true);
    try {
      await api.teamShare(projectId);
      toast?.(SHARED, { tone: "positive", key: "team-share" });
    } catch (e) {
      toast?.(e.message || tx("Could not share the project."), { tone: "danger", key: "team-share" });
    }
    setBusy(false);
  };
  return <button type="button" className="ot-btn ot-btn-sm" disabled={busy} onClick={share} title={tx("Work on this project with your team, live")}>
    <Icon name="team" size={14} />{busy ? tx("Sharing…") : tx("Share with team")}
  </button>;
}
