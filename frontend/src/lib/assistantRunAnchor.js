// Tab-local references only. Server authentication and current access remain authority.
const PREFIX = "otp.assistant.pending.v1:";
const TTL = 24 * 60 * 60 * 1000;
export const runOwner = user => user?.user_id || user?.id || user?.email || user?.name || "";
export function tabStorage() { try { return globalThis.sessionStorage; } catch { return null; } }
const key = owner => PREFIX + encodeURIComponent(owner);
export function rememberRun(storage, owner, reference, now = Date.now()) {
  if (!owner || !reference?.turn_id) return;
  const record = { turn_id: reference.turn_id, project_id: reference.project_id || null,
    conversation_id: reference.conversation_id || null, created_at: reference.created_at || now };
  try { storage?.setItem(key(owner), JSON.stringify(record)); } catch { /* unavailable storage: stream still works */ }
}
export function pendingRun(storage, owner, projectId, now = Date.now()) {
  if (!owner) return null;
  try {
    const record = JSON.parse(storage?.getItem(key(owner)) || "null");
    if (!record) return null;
    if (typeof record.turn_id !== "string" || !/^[A-Za-z0-9_-]{1,96}$/.test(record.turn_id) ||
        !Number.isFinite(record.created_at) || record.created_at > now || now - record.created_at > TTL ||
        (record.project_id !== null && typeof record.project_id !== "string") ||
        (record.conversation_id !== null && typeof record.conversation_id !== "string")) {
      storage?.removeItem(key(owner)); return null;
    }
    return record.project_id === (projectId || null) ? record : null;
  } catch { return null; }
}
export function forgetRun(storage, owner, turnId) {
  try {
    const record = JSON.parse(storage?.getItem(key(owner)) || "null");
    if (record?.turn_id === turnId) storage?.removeItem(key(owner));
  } catch { /* unavailable storage */ }
}
