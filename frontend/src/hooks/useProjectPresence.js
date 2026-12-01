import { useCallback, useEffect, useRef, useState } from "react";
import { createPresence, peers } from "../lib/presence.js";

// Awareness for one project page. `people` are the teammates (one row per person); `everyone` is every row the
// server sent, your own sessions included (follow mode reads its own row: the server strips a follow that is no
// longer allowed, and that is how this client learns to stop). `setAwareness` merges the ephemeral extras —
// activity, following, spotlight, cursor chat — into every update until they are cleared (null).
export function useProjectPresence(syncRef, seed, userId, where) {
  const projectId =
    seed?.projectId || seed?.project?.id || seed?.annotations?.project_id;
  const [people, setPeople] = useState([]),
    [everyone, setEveryone] = useState([]),
    [sessionId, setSessionId] = useState(""),
    // false while the live channel is down (offline, paused on a conflict, poll mode): an empty roster then means
    // "not connected", never "nobody else is here" (FINAL2: Dana's header read "Just you" with two teammates on the sheet)
    [connected, setConnected] = useState(null),
    publisher = useRef(null),
    latest = useRef(where),
    base = useRef(null),
    extras = useRef({});
  latest.current = where;
  useEffect(() => {
    const sync = syncRef.current;
    if (!sync || !seed?.collab || !userId) return;
    const sender = createPresence(sync);
    publisher.current = sender;
    setSessionId(sender.sessionId || "");
    base.current = { where: latest.current };
    sender.update({ ...base.current, ...extras.current });
    const offPresence = sync.subscribe("presence", (packet) => {
      setPeople(peers(packet.people, userId));
      setEveryone(packet.people || []);
      setConnected(true);
    });
    const offStatus = sync.subscribe("status", (status) => {
      if (!status.online || status.mode === "poll" || status.paused) { setPeople([]); setEveryone([]); setConnected(false); }
      else setConnected(true);
    });
    return () => {
      offPresence();
      offStatus();
      sender.stop();
      publisher.current = null;
      setPeople([]);
      setEveryone([]);
    };
  }, [syncRef, projectId, seed?.collab, userId]);
  useEffect(() => {
    base.current = { where: latest.current };
    publisher.current?.update({ ...base.current, ...extras.current });
  }, [where.page, where.sheet_id, where.kind, where.entity_id, where.field, where.label]);
  const update = useCallback((value) => {
    base.current = value;
    publisher.current?.update({ ...value, ...extras.current });
  }, []);
  const setAwareness = useCallback((patch) => {
    const next = { ...extras.current };
    for (const [key, value] of Object.entries(patch || {})) {
      if (value === null || value === undefined || value === "") delete next[key];
      else next[key] = value;
    }
    if (JSON.stringify(next) === JSON.stringify(extras.current)) return;
    extras.current = next;
    if (base.current) publisher.current?.update({ ...base.current, ...next });
  }, []);
  const republish = useCallback(() => {
    if (base.current) publisher.current?.update({ ...base.current, ...extras.current });
  }, []);
  return { people, everyone, sessionId, connected, update, setAwareness, republish };
}
