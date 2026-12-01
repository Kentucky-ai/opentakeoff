// Main-thread client for tileLayout.worker.js: post the job, keep only the newest answer. Falls back
// to figuring on the calling thread when Workers are unavailable (tests, a locked-down browser) —
// the job is time-budgeted either way, and a failure is an error result, never a throw.
import { figureTileJob } from "./tileJob.js";
import { tx } from "../../../i18n/index.js";

let worker = null, seq = 0;
const waiting = new Map();
function ensure() {
  if (worker !== null || typeof Worker === "undefined") return worker;
  try {
    worker = new Worker(new URL("./tileLayout.worker.js", import.meta.url), { type: "module" });
    worker.onmessage = (e) => {
      const { seq: s, job, error } = e.data || {};
      const cb = waiting.get(s);
      waiting.delete(s);
      if (cb) cb(error ? { error } : { job });
    };
    worker.onerror = () => { for (const [, cb] of waiting) cb({ error: tx("tile worker failed") }); waiting.clear(); };
  } catch {
    worker = false;
  }
  return worker;
}

/** Figure a tile job; `done({ job } | { error })` is called with THIS call's answer only if no newer
 *  call has been made since (a stale answer is dropped). Returns a cancel function. */
export function figureTileJobAsync(input, done) {
  const my = ++seq;
  const deliver = (res) => { if (my === seq) done(res); };
  const w = ensure();
  if (w) {
    waiting.set(my, deliver);
    w.postMessage({ seq: my, input });
  } else {
    setTimeout(() => {
      try {
        const job = figureTileJob(input);
        deliver({ job: { ...job, regions: job.regions.map(({ classified, ...r }) => r) } });
      } catch (err) { deliver({ error: String(err?.message || err) }); }
    }, 0);
  }
  return () => { if (my === seq) seq++; };
}
