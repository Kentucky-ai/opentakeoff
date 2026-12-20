// App-wide toasts (UI rewrite 2026-10-30, audit #14): the one feedback channel for the result of an action.
// Toned by severity (never green for an error), announced to screen readers by <Toaster/>, optionally with an
// action (Undo, Review, Retry). A toast with a `key` replaces the previous one with the same key, so a state
// that changes ("Saving…" → "Saved") never leaves a stale message behind; clearToast(key) removes it when the
// state it described is gone.
//
//   toast("Deleted 1 shape", { tone: "info", action: { label: "Undo", onClick: undo } })
//   toast("Set the scale before measuring this sheet", { tone: "warn", key: "scale", sticky: true })
//   clearToast("scale")

const listeners = new Set();
let toasts = [];
let seq = 0;

const DEFAULT_MS = { info: 4000, positive: 3500, warn: 7000, danger: 0 };   // 0 = stays until dismissed

function emit() {
  for (const fn of listeners) fn(toasts);
}

export function toast(message, { tone = "info", action = null, key = null, sticky = false, ms = null } = {}) {
  if (!message) return null;
  const id = `t${++seq}`;
  const life = sticky ? 0 : (ms ?? DEFAULT_MS[tone] ?? 4000);
  const entry = { id, key, tone, message: String(message), action, life, at: Date.now() };
  toasts = placeToast(toasts, entry);
  emit();
  if (life > 0) setTimeout(() => dismissToast(id), life);
  return id;
}

/** The list with `entry` added (replacing a toast of the same key). The stack sits on the status bar and grows
 *  upward, so a toast added below one that carries an action (Undo) would push that button up from under the pointer:
 *  a new toast, with an action or without, goes in above the first toast that has one, and an action's button stays
 *  where it appeared. At most `cap` toasts, the oldest (top) going first. Pure. */
export function placeToast(list, entry, cap = 5) {
  const rest = (list || []).filter((t) => !entry.key || t.key !== entry.key);
  const at = rest.findIndex((t) => t.action);
  const next = at < 0 ? [...rest, entry] : [...rest.slice(0, at), entry, ...rest.slice(at)];
  return next.slice(-cap);
}

export function dismissToast(id) {
  const next = toasts.filter((t) => t.id !== id);
  if (next.length !== toasts.length) { toasts = next; emit(); }
}

export function clearToast(key) {
  const next = toasts.filter((t) => t.key !== key);
  if (next.length !== toasts.length) { toasts = next; emit(); }
}

/** The message of the toast on screen under `key`, or null (gone: replaced by another key's, timed out, dismissed). */
export function toastShowing(key) {
  const t = toasts.find((x) => x.key === key);
  return t ? t.message : null;
}

export function subscribeToasts(fn) {
  listeners.add(fn);
  fn(toasts);
  return () => listeners.delete(fn);
}

// Convenience wrappers keep call sites short and the tone explicit.
toast.info = (m, o) => toast(m, { ...o, tone: "info" });
toast.success = (m, o) => toast(m, { ...o, tone: "positive" });
toast.warn = (m, o) => toast(m, { ...o, tone: "warn" });
toast.error = (m, o) => toast(m, { ...o, tone: "danger" });
