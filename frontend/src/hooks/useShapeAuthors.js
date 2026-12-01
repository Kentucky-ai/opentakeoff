// Who made each shape on the plans, for the author lens. The authority is the server's attributed op log
// (GET /live/authors): shapes keep no author field a client could write. New shapes arrive with their op
// (actor/actor_id ride every live op); your own acknowledged work re-reads the map shortly after.
import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { AGENT_COLOR, colorOf } from "../lib/identityColor.js";

const EMPTY = { authors: new Map(), people: [] };

export function useShapeAuthors(projectId, syncRef, enabled, members, active = true) {
  const [state, setState] = useState(EMPTY);
  const timer = useRef(null), membersRef = useRef(members), activeRef = useRef(active);
  membersRef.current = members;
  activeRef.current = active;
  const reload = useRef(null);
  useEffect(() => {
    if (!enabled || !projectId) { setState(EMPTY); return undefined; }
    let live = true;
    const load = () => api.getShapeAuthors(projectId)
      .then((result) => { if (live) setState({ authors: new Map(Object.entries(result?.authors || {})), people: result?.people || [] }); })
      .catch(() => {});
    load();
    reload.current = load;
    const sync = syncRef.current;
    const offShape = sync?.subscribe?.("shape", (ops) => {
      const created = (ops || []).filter((op) => op.op === "create" || op.op === "propose");
      if (!created.length) return;
      setState((current) => {
        const authors = new Map(current.authors), people = [...current.people];
        for (const op of created) {
          const agent = op.actor_kind === "agent", id = agent ? "agent" : op.actor_kind === "user" && op.actor_id ? op.actor_id : "imported";
          if (!authors.has(op.id)) authors.set(op.id, id);
          if (!people.some((person) => person.id === id)) {
            const member = membersRef.current?.get?.(id);
            people.push(agent ? { id, name: "AI drafts", color: AGENT_COLOR, kind: "agent" }
              : { id, name: member?.name || op.actor || "Teammate", color: colorOf({ user_id: id, color: member?.color }), kind: "user" });
          }
        }
        return { authors, people };
      });
    });
    // your own acknowledged work: re-read the map shortly after (only while the lens is showing)
    const offAck = sync?.subscribe?.("ack", () => { if (!activeRef.current) return; clearTimeout(timer.current); timer.current = setTimeout(load, 1500); });
    return () => { live = false; offShape?.(); offAck?.(); clearTimeout(timer.current); };
  }, [projectId, enabled, syncRef]);
  useEffect(() => { if (active) reload.current?.(); }, [active]);   // turning the lens on reads the latest
  return state;
}
