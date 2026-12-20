// Fields that save as you type (live test #49: the proposal's fields saved only on blur, so the last one typed and not
// tabbed out of was lost when the panel closed). Each key keeps ONE pending save, the latest: typing again restarts its
// wait, blur saves it now, and flushAll() saves every one still waiting (the panel closing, the page going away).
// Pure: the timer functions are passed in so the node tests drive the clock.

export const SAVE_DELAY_MS = 700;

export function pendingSaves({ delay = SAVE_DELAY_MS, setTimer = setTimeout, clearTimer = clearTimeout } = {}) {
  const pending = new Map();   // key → { run, timer }
  const fire = (key) => {
    const p = pending.get(key);
    if (!p) return undefined;
    clearTimer(p.timer);
    pending.delete(key);
    try { return p.run(); } catch { return undefined; }
  };
  return {
    /** Save `run` for `key` after the wait; a later call for the same key replaces it. */
    schedule(key, run) {
      const p = pending.get(key);
      if (p) clearTimer(p.timer);
      pending.set(key, { run, timer: setTimer(() => fire(key), delay) });
    },
    /** Save `key` now if it is waiting (blur). */
    flush: (key) => fire(key),
    /** Drop `key`'s waiting save (a save that supersedes it ran some other way). */
    cancel(key) { const p = pending.get(key); if (p) { clearTimer(p.timer); pending.delete(key); } },
    /** Save every waiting key now (unmount, pagehide). */
    flushAll() { return [...pending.keys()].map(fire); },
    has: (key) => pending.has(key),
    get size() { return pending.size; },
  };
}
