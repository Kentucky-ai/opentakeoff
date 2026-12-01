// The project's members and their assigned identity colours (stored on the member record; collaboration storage
// only). One request per project per page, shared by every component that asks; `refresh()` after a team change.
import { useEffect, useState } from "react";
import { api } from "../api.js";

const cache = new Map();   // projectId → Promise<Map<user_id, member>>
const listeners = new Map();

export function loadTeam(projectId, { force = false } = {}) {
  if (!projectId) return Promise.resolve(new Map());
  if (force || !cache.has(projectId)) {
    const pending = api.getProjectMembers(projectId)
      .then((team) => new Map((team?.members || []).map((member) => [member.user_id, member])))
      .catch(() => new Map());
    cache.set(projectId, pending);
    pending.then((members) => { for (const set of listeners.get(projectId) || []) set(members); });
  }
  return cache.get(projectId);
}

/** Map<user_id, {name, color, role, …}> for the project; empty when the project has no team storage. */
export function useTeamColors(projectId, enabled = true) {
  const [members, setMembers] = useState(() => new Map());
  useEffect(() => {
    if (!projectId || !enabled) { setMembers(new Map()); return undefined; }
    let live = true;
    const set = (value) => { if (live) setMembers(value); };
    if (!listeners.has(projectId)) listeners.set(projectId, new Set());
    listeners.get(projectId).add(set);
    loadTeam(projectId).then(set);
    return () => { live = false; listeners.get(projectId)?.delete(set); };
  }, [projectId, enabled]);
  return members;
}
