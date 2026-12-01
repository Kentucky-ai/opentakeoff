// The tile job OFF the main thread. The canvas posts { seq, input } whenever the job's signature
// moves (lib/tile/tileJob.js tileJobSig); this answers { seq, job } — the classified cells stay here
// (heavy, and nothing on the main thread reads them: the drawing reads `pieces`). The origin memo
// lives for the worker's lifetime, so an edit to one room re-searches only that room.
import { figureTileJob } from "./tileJob.js";

self.onmessage = (e) => {
  const { seq, input } = e.data || {};
  try {
    const job = figureTileJob(input || {});
    self.postMessage({ seq, job: { ...job, regions: job.regions.map(({ classified, ...r }) => r) } });
  } catch (err) {
    self.postMessage({ seq, error: String(err?.message || err).slice(0, 300) });
  }
};
