// The project head's People control: who is on the set right now (grouped by the sheet each person is on, with
// what they are doing, a link straight to their sheet) and the project's people with their identity colours.
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { loadTeam } from "../hooks/useTeamColors.js";
import { rosterGroups } from "../lib/roster.js";
import { Avatar, AvatarStack, PersonDot } from "./presence/Avatar.jsx";
import "./presence/presence.css";
import { tx } from "../i18n/index.js";

const ROLES = { lead: tx("Lead — edit and manage people"), estimator: "Estimator — edit", reviewer: "Reviewer — read and comment", viewer: "Viewer — read" };

export default function ProjectTeam({ projectId, enabled, people = [], selfId = "", pageName }) {
  const [team, setTeam] = useState(null);
  const [person, setPerson] = useState("");
  const [role, setRole] = useState("estimator");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    setTeam(null); setError(""); setPerson("");
    if (enabled) api.getProjectMembers(projectId).then((value) => { if (active) setTeam(value); })
      .catch((err) => { if (active) setError(err.message); });
    return () => { active = false; };
  }, [projectId, enabled]);
  const online = useMemo(() => {
    const seen = new Map();
    for (const row of people) if (row.user_id !== selfId) seen.set(row.user_id, row);
    return [...seen.values()];
  }, [people, selfId]);
  const groups = useMemo(() => rosterGroups(online, { selfId, pageName }), [online, selfId, pageName]);
  if (!enabled) return null;
  async function change(action) {
    setBusy(true); setError("");
    try { await action(); setTeam(await api.getProjectMembers(projectId)); loadTeam(projectId, { force: true }); setPerson(""); }
    catch (err) { setError(err.message); }
    finally { setBusy(false); }
  }
  return <details className="ot-project-team" style={{ position: "relative" }}>
    <summary className="ot-btn" aria-label={tx("Project people{{v1}}", { v1: online.length ? tx(", {{length}} here now", { length: online.length }) : "" })} data-project-people>
      {online.length > 0 && <AvatarStack people={online} max={3} size={22} label={tx("{{map2}} here now", { map2: online.map((p) => p.name).join(", ") })} />}
      {tx("People")}{team ? ` (${team.members.length})` : ""}
    </summary>
    <div className="pr-roster-pop" style={{ position: "absolute", right: 0, top: "calc(100% + 6px)", zIndex: 25 }} data-project-people-pop>
      <div className="pr-roster-head"><b>{tx("On the set now")}</b><span>{online.length ? tx("{{length}} besides you", { length: online.length }) : tx("Nobody else right now")}</span></div>
      {!online.length && <p className="pr-empty">{tx("When teammates open the plans you'll see which sheet each is on, and can jump to it.")}</p>}
      {groups.map((group) => (
        <section key={group.key} className="pr-group" aria-label={group.label}>
          <div className="pr-group-head">
            <span>{group.label}</span>
            {group.sheetId && <Link className="pr-link" to={`/projects/${encodeURIComponent(projectId)}/canvas?sheet=${encodeURIComponent(group.sheetId)}`}>{tx("Open sheet")}</Link>}
          </div>
          {group.people.map((row) => (
            <div key={row.user_id} className="pr-row" data-roster-person={row.user_id}>
              <Avatar person={row} size={28} idle={row.idle} title="" />
              <span style={{ minWidth: 0 }}>
                <span className="pr-row-name" style={{ cursor: "default" }}>{row.name}</span>
                <span className="pr-row-doing" data-idle={row.idle || undefined}>{row.idle ? tx("Away{{v1}}", { v1: row.doing ? ` · ${row.doing}` : "" }) : row.doing || tx("Looking around")}</span>
              </span>
              <span />
            </div>
          ))}
        </section>
      ))}
      <section className="pr-group" aria-label={tx("Project people")}>
        <div className="pr-roster-head"><b>{tx("Project people")}</b><span>{tx("Each has a colour for their work")}</span></div>
        {error && <p role="alert" className="pr-empty" style={{ color: "var(--c-danger)" }}>{error}</p>}
        {!team && !error && <p className="pr-empty">{tx("Loading people…")}</p>}
        {team && <>
          {!team.members.length && <p className="pr-empty">{tx("No people added yet.")}</p>}
          <ul style={{ listStyle: "none", padding: 0, margin: 0 }}>
            {team.members.map((member) => <li key={member.user_id} className="pr-row" style={{ gridTemplateColumns: "1fr" }} data-activity-kind="member" data-activity-id={member.user_id}>
              <div style={{ minWidth: 0 }}>
                <div style={{ fontSize: 14, fontWeight: 550 }}><PersonDot person={member}>{member.name}{!member.active && " " + tx("(inactive)")}</PersonDot></div>
                {member.email && <div style={{ fontSize: 13, color: "var(--ink-muted)", marginLeft: 15 }}>{member.email}</div>}
                {team.can_manage ? <div style={{ display: "flex", gap: 6, marginTop: 6, marginLeft: 15 }}>
                  <select className="ot-input ot-input-sm" aria-label={tx("Role for {{name}}", { name: member.name })} value={member.role} disabled={busy || !member.active}
                    onChange={(event) => change(() => api.setProjectMember(projectId, member.user_id, event.target.value))}>
                    {Object.entries(ROLES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
                  </select>
                  <button className="ot-btn ot-btn-sm" type="button" disabled={busy} aria-label={tx("Remove {{name}}", { name: member.name })} onClick={() => change(() => api.removeProjectMember(projectId, member.user_id))}>{tx("Remove")}</button>
                </div> : <div style={{ fontSize: 13, color: "var(--ink-soft)", marginLeft: 15 }}>{ROLES[member.role]?.split(" — ")[0]}</div>}
              </div>
            </li>)}
          </ul>
          {team.can_manage && <form style={{ display: "grid", gap: 8, padding: "10px 14px 6px" }} onSubmit={(event) => { event.preventDefault(); if (person) change(() => api.setProjectMember(projectId, person, role)); }}>
            <label style={{ display: "grid", gap: 4, fontSize: 13 }}>{tx("Person")}<select className="ot-input" aria-label={tx("Person to add")} value={person} disabled={busy} onChange={(event) => setPerson(event.target.value)}>
              <option value="">{tx("Choose a person…")}</option>
              {team.candidates.filter((candidate) => !team.members.some((member) => member.user_id === candidate.user_id)).map((candidate) => <option key={candidate.user_id} value={candidate.user_id}>{candidate.name}{candidate.email ? ` (${candidate.email})` : ""}</option>)}
            </select></label>
            <label style={{ display: "grid", gap: 4, fontSize: 13 }}>{tx("Role")}<select className="ot-input" aria-label={tx("Role for new person")} value={role} disabled={busy} onChange={(event) => setRole(event.target.value)}>
              {Object.entries(ROLES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
            </select></label>
            <button className="ot-btn ot-btn-primary" type="submit" disabled={busy || !person}>{tx("Add person")}</button>
          </form>}
        </>}
      </section>
    </div>
  </details>;
}
