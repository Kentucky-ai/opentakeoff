// Saves that are still waiting go out when the page goes away (W1: a shape, a count, a scale or a units change made less
// than a second before a reload or a window close was lost: the canvas saves 700 ms after the last edit, and the page was
// gone before the wait ended). A saver registers here; every registered saver runs when the page hides
// (visibilitychange → hidden), on pagehide and on beforeunload, and when the desktop shell closes the window
// (window.__otpFlushSaves, desktop/src-tauri/src/close.rs: the shell waits for the promise before it closes).
// Pure apart from the one instance at the bottom: scripts/test_unload_flush.mjs drives createUnloadFlush with a fake page.

// Chrome refuses a keepalive request once the keepalive bodies in flight pass 64 KiB; leave room for another one.
export const KEEPALIVE_MAX_BYTES = 60 * 1024;

/** True when `json` (a request body) is small enough to go with fetch(..., {keepalive: true}). */
export function keepaliveFits(json, max = KEEPALIVE_MAX_BYTES) {
  const s = String(json ?? "");
  if (s.length > max) return false;
  if (s.length * 3 <= max) return true;   // even all 3-byte characters fit
  return new TextEncoder().encode(s).length <= max;
}

// the page is going away and runs nothing after this event: a save queued behind one in the air would never be sent
const LEAVING = new Set(["pagehide", "beforeunload"]);

/** How the canvas sends its latest unsaved payload now.
 *  `latest` the freshest payload (null: nothing unsaved), `pending` its debounce timer is still waiting, `queued` it is
 *  already in the save queue behind a save in the air, `saveState` the canvas's save state, `sent` the PUT last issued
 *  ({payload, id, done}), `reason` what asked ("hidden", "pagehide", "beforeunload", "desktop-close").
 *  → {action: "none"} nothing to send (or it is on its way); {action: "save"} save it now through the ordinary queue
 *    (after a save in the air); {action: "jump", afterSave} the page is going and a save is in the air: send it now, as
 *    following that save (the server takes it on the rev that save made, and only then). */
export function flushPlan({ latest, pending = false, queued = false, saveState = "idle", sent = null, reason = "" } = {}) {
  if (!latest) return { action: "none" };
  if (sent && sent.payload === latest) return { action: "none" };
  if (!pending && !queued && saveState !== "saving" && saveState !== "error") return { action: "none" };
  if (LEAVING.has(reason) && sent && !sent.done && sent.id) return { action: "jump", afterSave: sent.id };
  if (queued) return { action: "none" };
  return { action: "save" };
}

export function createUnloadFlush({ target = null, doc = null } = {}) {
  const savers = new Map();
  let installed = false, closing = false;
  const flushAll = (reason) => Promise.all([...savers.values()].map((fn) => {
    try { return Promise.resolve(fn(reason)).catch(() => undefined); } catch { return Promise.resolve(undefined); }
  }));
  const onHide = () => { if (doc?.visibilityState === "hidden") flushAll("hidden"); };
  const onPageHide = () => { flushAll("pagehide"); };
  const onBeforeUnload = () => { flushAll("beforeunload"); };
  return {
    /** Listen on the page (once). */
    install() {
      if (installed || !target) return;
      installed = true;
      target.addEventListener("pagehide", onPageHide);
      target.addEventListener("beforeunload", onBeforeUnload);
      doc?.addEventListener("visibilitychange", onHide);
    },
    /** `fn(reason)` saves what is waiting, now; it may return a promise that settles when the save landed. */
    register(key, fn) {
      savers.set(key, fn);
      return () => { if (savers.get(key) === fn) savers.delete(key); };
    },
    flushAll,
    /** The desktop shell is closing the window: an unload prompt would only hold the close up. */
    markClosing() { closing = true; },
    get closing() { return closing; },
  };
}

export const unloadFlush = createUnloadFlush(typeof window !== "undefined" && typeof document !== "undefined"
  ? { target: window, doc: document } : {});
if (typeof window !== "undefined") {
  unloadFlush.install();
  // the desktop shell's close: flush, and resolve once every save has landed (or failed)
  window.__otpFlushSaves = () => { unloadFlush.markClosing(); return unloadFlush.flushAll("desktop-close"); };
}
