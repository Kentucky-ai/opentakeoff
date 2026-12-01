// Presence for a project shared with the team through Kentucky AI Teams (backend teams_api.py): who else is in it, where they are and
// what they look at. It has the same shape as useProjectPresence, so the canvas roster, cursors and Follow work unchanged. Sends are
// throttled (at most every 120 ms); teammates are read every 400 ms while the page is open.
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api.js";

const SEND_MS = 120, READ_MS = 400;

function rows(peers) {
  return (peers || []).map((p) => {
    const s = p.presence || {};
    return { ...s, user_id: p.email, name: p.name || p.email, session_id: p.conn, actor_kind: "person", follow_ok: s.follow_ok !== false,
      where: s.where || { page: "canvas" } };
  });
}

export function useTeamPresence(projectId, enabled = true) {
  const [team, setTeam] = useState({ shared: false, status: "offline", people: [] });
  const latest = useRef({}), extras = useRef({}), timer = useRef(null), last = useRef(0);
  useEffect(() => {
    if (!projectId || !enabled) return undefined;
    let live = true, t = null;
    const read = async () => {
      try {
        const r = await api.teamHere(projectId);
        if (!live) return;
        setTeam(r.shared ? { shared: true, status: r.status, people: rows(r.peers), error: r.error, pending: r.pending, notices: r.notices || [], storage: r.storage || null } : { shared: false, status: "offline", people: [] });
        t = setTimeout(read, r.shared ? READ_MS : 30000);
      } catch {
        if (live) t = setTimeout(read, 5000);
      }
    };
    read();
    return () => { live = false; clearTimeout(t); };
  }, [projectId, enabled]);
  const flush = useCallback(() => {
    timer.current = null;
    last.current = Date.now();
    api.teamPresence(projectId, { ...latest.current, ...extras.current }).catch(() => {});
  }, [projectId]);
  const schedule = useCallback(() => {
    if (!team.shared || timer.current) return;
    timer.current = setTimeout(flush, Math.max(0, SEND_MS - (Date.now() - last.current)));
  }, [team.shared, flush]);
  const update = useCallback((value) => { latest.current = value || {}; schedule(); }, [schedule]);
  const setAwareness = useCallback((patch) => {
    const next = { ...extras.current };
    for (const [key, value] of Object.entries(patch || {})) {
      if (value === null || value === undefined || value === "") delete next[key];
      else next[key] = value;
    }
    extras.current = next;
    schedule();
  }, [schedule]);
  const republish = useCallback(() => schedule(), [schedule]);
  useEffect(() => () => clearTimeout(timer.current), []);
  return { republish, shared: team.shared, status: team.status, error: team.error, pending: team.pending, notices: team.notices || [], storage: team.storage || null,
    people: team.people, everyone: team.people, connected: team.shared ? team.status === "live" : null,
    sessionId: "", update, setAwareness };
}
