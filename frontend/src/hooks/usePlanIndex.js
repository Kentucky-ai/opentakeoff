import { useEffect, useState } from "react";
import { api } from "../api.js";
import { pollPlanIndex } from "../lib/planIndexPoll.js";
import { CARD_ADDED, billingNow, refreshBilling } from "../lib/billing.js";

// One source of indexing state per page, shared by the canvas, gallery and
// processing card. Poll ready projects too: another seat can add a PDF.
// A hidden tab does not poll; it refreshes as soon as it is shown again.
export default function usePlanIndex(projectId, sourceKey = "", enabled = true, sheets = true) {
  const key = `${projectId}|${sourceKey}`;
  const [snapshot, setSnapshot] = useState(null);
  useEffect(() => {
    if (!projectId || !enabled) return undefined;
    let alive = true, timer, memo = null, running = false, last = null, askedCard = false;
    const tick = async () => {
      if (document.hidden && memo && !memo.busy) return;
      running = true;
      let delay = 2500;
      try {
        const out = await pollPlanIndex(api, projectId, sheets, memo);
        if (!alive) return;
        memo = out.memo;
        delay = out.delay;
        if (out.index) { last = out.index; setSnapshot({ key, index: out.index }); }
        // waiting for a card that is already on file (added on the website, or before the app was opened): ask the
        // platform once, fresh; a card it reports is treated like one added just now. A change from "no card" is
        // announced by lib/billing.js itself (CARD_ADDED), so it is not acted on twice here.
        if (!askedCard && out.index?.locked?.code === "card_required") {
          askedCard = true;
          const before = billingNow();
          const announced = (v) => before.loaded && before.card_on_file !== true && v.card_on_file === true;
          refreshBilling(true).then((v) => { if (alive && v.card_on_file === true && !announced(v)) onCard(); }).catch(() => {});
        }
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
    // a card was just added (lib/billing.js): a set that waited for it (or was refused for it) is asked again now, the
    // way "Index again" does, and the status is read again at once, in full
    const onCard = async () => {
      if (last?.locked?.code === "card_required") await api.planIndexRebuild(projectId).catch(() => {});
      if (running || !alive) return;
      memo = null;
      clearTimeout(timer);
      tick();
    };
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener(CARD_ADDED, onCard);
    tick();
    return () => {
      alive = false; clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisible); window.removeEventListener(CARD_ADDED, onCard);
    };
  }, [projectId, key, enabled, sheets]);
  // The same project's last answer stays until the next one lands: a change of its files (an upload finishing, a hash
  // arriving) restarts the poll but never blanks the progress mid-read (fix round F3: the Overview's band vanished).
  if (snapshot?.key === key) return snapshot.index;
  return snapshot && snapshot.key.split("|")[0] === String(projectId) ? snapshot.index : null;
}
