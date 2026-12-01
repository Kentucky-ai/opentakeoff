// Opening a project must not write to it. The canvas hydrates a dozen pieces of
// state from the saved annotations doc, and the debounced autosave effect fires
// on that hydration exactly as it does on an edit: it PUT the unchanged document
// back, with a fresh `session` stamp, and the server bumped `rev` (#93). Merely
// viewing a plan therefore moved the rev out from under any other seat editing
// it, and that seat's next save came back 409 "stale_base_rev".
//
// The gate answers one question per autosave tick: is what we are about to
// write different from what the server already holds? "What the server holds"
// is the doc as hydrated (adopt) and then each payload that landed (saved).
// The comparison is on canonical content, so key order and the fields the
// server owns or the client restamps every session (rev, base_rev, schema,
// project_id, session) never count as a change. Everything else does, so a real
// edit — or a hydration repair that genuinely changes data — still writes, and
// still through the base_rev + merge path, untouched.

// agent_correction_* are server-owned: the PUT pops them from the body and restores the stored ones.
const IGNORED_TOP = new Set(["session", "base_rev", "rev", "schema", "project_id",
  "agent_correction_permission", "agent_correction_history"]);

function canon(v) {
  if (Array.isArray(v)) return v.map(canon);
  if (v && typeof v === "object") {
    const o = {};
    for (const k of Object.keys(v).sort()) if (v[k] !== undefined) o[k] = canon(v[k]);
    return o;
  }
  return v;
}

export function contentSig(doc) {
  if (!doc || typeof doc !== "object") return "";
  const o = {};
  for (const k of Object.keys(doc)) if (!IGNORED_TOP.has(k)) o[k] = doc[k];
  return JSON.stringify(canon(o));
}

export function createSaveGate() {
  let known = null;      // contentSig of what the server holds (null = not hydrated yet)
  let inflight = 0;      // PUTs sent and not yet answered
  let epoch = 0;         // bumped every time the server's copy is (re)adopted: hydrate, live push, poll merge
  return {
    // The doc the canvas hydrated from. Also the reset when the project changes.
    adopt(doc) { known = doc ? contentSig(doc) : null; epoch += 1; },
    // The server's copy moved under us (another seat's pushed change, a poll or 409 merge). The baseline
    // advances to it, so the state the canvas rebuilds from that document diffs to nothing and a received
    // change is never written back; only edits made on top of it still differ and still save.
    advance(doc) { known = doc ? contentSig(doc) : null; epoch += 1; },
    // The adopt epoch. A debounced save captures it when its payload is built and drops the save if it moved:
    // that payload predates the adopted document, and diffing it against the advanced baseline would read the
    // other seat's change as ours to delete.
    epoch() { return epoch; },
    // A payload that landed on the server.
    saved(payload) { known = contentSig(payload); },
    begin() { inflight += 1; },
    end() { inflight = Math.max(0, inflight - 1); },
    // True when writing `payload` would change nothing. Never true while a PUT is
    // still in the air: that PUT may land a state we have since undone, and the
    // current state must then follow it.
    unchanged(payload) { return known !== null && inflight === 0 && contentSig(payload) === known; },
  };
}
