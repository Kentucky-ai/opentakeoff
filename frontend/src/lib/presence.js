// Ephemeral awareness never enters the durable operation outbox.
import { colorOf, fallbackColor } from "./identityColor.js";
export function createPresence(
  sync,
  {
    timer = setTimeout,
    cancel = clearTimeout,
    now = Date.now,
    uuid = () => crypto.randomUUID(),
    onError = () => {},
  } = {},
) {
  const sessionId = uuid();
  let latest = null,
    pending = null,
    heartbeat = null,
    lastSent = -Infinity,
    stopped = false;
  let connected = sync.online && sync.mode !== "poll";
  const send = () => {
    if (pending != null) cancel(pending);
    pending = null;
    if (stopped || !latest) return;
    lastSent = now();
    void Promise.resolve(
      sync.publishPresence({ ...latest, session_id: sessionId }),
    ).catch(onError);
  };
  const schedule = () => {
    if (stopped || pending != null) return;
    const delay = Math.max(0, 100 - (now() - lastSent));
    if (!delay) send();
    else pending = timer(send, delay);
  };
  const beat = () => {
    if (stopped) return;
    schedule();
    heartbeat = timer(beat, 10000);
  };
  heartbeat = timer(beat, 10000);
  const off = sync.subscribe("status", (status) => {
    const online = status.online && status.mode !== "poll";
    if (online && !connected) schedule();
    connected = online;
  });
  return {
    sessionId,
    update(value) {
      latest = structuredClone(value);
      schedule();
    },
    stop() {
      stopped = true;
      off();
      cancel(pending);
      cancel(heartbeat);
      if (latest)
        void Promise.resolve(
          sync.publishPresence(
            { ...latest, session_id: sessionId },
            { leave: true },
          ),
        ).catch(onError);
    },
  };
}

export function peers(people, selfId) {
  const grouped = new Map();
  for (const person of people || [])
    if (person.user_id !== selfId) grouped.set(person.user_id, person);
  return [...grouped.values()];
}
// A person's identity colour: the one the server assigned and stamped on their presence (stored on the
// project member record), else a stable fallback from the same curated palette (lib/identityColor.js).
export function presenceColor(id, person = null) {
  return person ? colorOf(person) : fallbackColor(id);
}
