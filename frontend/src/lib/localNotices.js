// Bell entries this browser raises itself (UX audit #47: "the drawings are ready" lands in the bell even where the
// server keeps no notification feed, e.g. a workspace without collaboration storage). Kept in this browser only,
// newest first, at most 20; NotificationBell merges them with the server's. Same shape as a server notification:
// { id, kind: "local", ref: { title, href }, created_at, read_at }.
const KEY = "otp.localNotices.v1";
const listeners = new Set();

function read() {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) || "[]");
    return Array.isArray(v) ? v : [];
  } catch { return []; }
}

function write(list) {
  try { localStorage.setItem(KEY, JSON.stringify(list.slice(0, 20))); } catch { /* storage blocked: this session only */ }
  memory = list.slice(0, 20);
  for (const fn of listeners) fn(memory);
}

let memory = typeof localStorage === "undefined" ? [] : read();

export function localNotices() { return memory; }

// `key` dedupes: raising the same key again replaces the older entry (one "ready" per project and plan set).
export function pushLocalNotice({ key, title, href }) {
  const id = `local:${key || Date.now()}`;
  write([{ id, kind: "local", ref: { title, href }, created_at: new Date().toISOString(), read_at: null },
    ...memory.filter((n) => n.id !== id)]);
  return id;
}

export function readLocalNotice(id) {
  write(memory.map((n) => (n.id === id && !n.read_at ? { ...n, read_at: new Date().toISOString() } : n)));
}

export function readAllLocalNotices() {
  const at = new Date().toISOString();
  write(memory.map((n) => (n.read_at ? n : { ...n, read_at: at })));
}

export function onLocalNotices(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}
