import { useEffect, useState } from "react";
import { api } from "../api.js";
import { pollPlanIndex } from "../lib/planIndexPoll.js";

// One source of indexing state per page, shared by the canvas, gallery and
// processing card. Poll ready projects too: another seat can add a PDF.
// A hidden tab does not poll; it refreshes as soon as it is shown again.
export default function usePlanIndex(projectId, sourceKey = "", enabled = true, sheets = true) {
  const key = `${projectId}|${sourceKey}`;
  const [snapshot, setSnapshot] = useState(null);
  useEffect(() => {
    if (!projectId || !enabled) return undefined;
    let alive = true, timer, memo = null, running = false;
    const tick = async () => {
      if (document.hidden && memo && !memo.busy) return;
      running = true;
      let delay = 2500;
      try {
        const out = await pollPlanIndex(api, projectId, sheets, memo);
        if (!alive) return;
        memo = out.memo;
        delay = out.delay;
        if (out.index) setSnapshot({ key, index: out.index });
      } catch {
        if (!alive) return;
        memo = null;
        setSnapshot({ key, index: { state: "reconnecting" } });
      } finally {
        running = false;
      }
      if (alive) timer = setTimeout(tick, delay);
    };
    const onVisible = () => {
      if (document.hidden || running) return;
      if (memo) memo = { ...memo, quiet: 0 };
      clearTimeout(timer);
      tick();
    };
    document.addEventListener("visibilitychange", onVisible);
    tick();
    return () => { alive = false; clearTimeout(timer); document.removeEventListener("visibilitychange", onVisible); };
  }, [projectId, key, enabled, sheets]);
  // The same project's last answer stays until the next one lands: a change of its files (an upload finishing, a hash
  // arriving) restarts the poll but never blanks the progress mid-read (fix round F3: the Overview's band vanished).
  if (snapshot?.key === key) return snapshot.index;
  return snapshot && snapshot.key.split("|")[0] === String(projectId) ? snapshot.index : null;
}
