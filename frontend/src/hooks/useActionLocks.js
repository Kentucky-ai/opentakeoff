import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { pollWhileVisible } from "../lib/visiblePoll.js";
import { useAuth } from "../auth.jsx";

export function useActionLocks(projectId, syncOrRef, enabled) {
  const [locks, setLocks] = useState([]);
  const generation = useRef(0);
  const { user } = useAuth();
  const uid = user?.user_id || user?.name;
  useEffect(() => {
    setLocks([]);
    if (!enabled) return;
    let off = false;
    const sync = syncOrRef?.current || syncOrRef;
    const load = async () => {
      const token = generation.current;
      try {
        const data = await api.projectLocks(projectId);
        if (!off && token === generation.current) setLocks(data.locks);
      } catch {
        /* Keep awareness during transient reconnects; server checks still apply. */
      }
    };
    const unsubscribe = sync?.subscribe?.("locks", (packet) => {
      generation.current++;
      if (!off) setLocks(packet.locks);
    });
    load();
    const stop = pollWhileVisible(load, 5000);
    return () => {
      off = true;
      generation.current++;
      stop();
      unsubscribe?.();
    };
  }, [projectId, syncOrRef, enabled, uid]);
  return locks;
}
