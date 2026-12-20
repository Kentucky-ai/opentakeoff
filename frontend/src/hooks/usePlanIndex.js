import { useEffect, useState } from "react";
import { api } from "../api.js";
import { pollPlanIndex, readEnded } from "../lib/planIndexPoll.js";
import { CARD_ADDED, billingNow, refreshBilling } from "../lib/billing.js";
import { track, noteIndexed } from "../lib/track.js";

// The last answer about each project's read (its state and pages read), kept across the poll's restarts (an upload changes
// the source key and restarts it), so a read that ends across a restart is still seen to end (lib/planIndexPoll.js readEnded).
const lastRead = new Map();

// One source of indexing state per page, shared by the canvas, gallery and
// processing card. Poll ready projects too: another seat can add a PDF.
// A hidden tab does not poll; it refreshes as soon as it is shown again.
export default function usePlanIndex(projectId, sourceKey = "", enabled = true, sheets = true) {
  const key = `${projectId}|${sourceKey}`;
  const [snapshot, setSnapshot] = useState(null);
  useEffect(() => {
    if (!projectId || !enabled) return undefined;
    let alive = true, timer, memo = null, running = false, last = null, askedCard = false, indexingSince = 0, spendNoted = false;
    let recount = 0;   // the second ask of the free allowance after a read ended
    // a read that ended took its pages off the free allowance: ask now, and once more a little later, since the platform
    // may count the pages a moment after the read reports done (retest G4: the chip kept the old count until a reload)
    const recountFree = () => {
      if (billingNow().card_on_file !== false) return;
      refreshBilling(true).catch(() => {});
      clearTimeout(recount);
      recount = setTimeout(() => { if (alive && billingNow().card_on_file === false) refreshBilling(true).catch(() => {}); }, 8000);
    };
    const tick = async () => {
      if (document.hidden && memo && !memo.busy) return;
      running = true;
      let delay = 2500;
      try {
        const out = await pollPlanIndex(api, projectId, sheets, memo);
        if (!alive) return;
        memo = out.memo;
        delay = out.delay;
        if (out.index) {
          const prev = lastRead.get(String(projectId)) || null;
          lastRead.set(String(projectId), { state: out.index.state, pages_indexed: out.index.pages_indexed });
          last = out.index; setSnapshot({ key, index: out.index });
          // analytics (lib/track.js): one start, then one finish or failure, counts and codes only
          try {
            const st = out.index.state, pages = Number(out.index.pages ?? out.index.page_count ?? out.index.progress?.total ?? out.index.sheets?.length) || 0;
            noteIndexed(projectId, st === "ready");
            if (st === "indexing" && !indexingSince) { indexingSince = Date.now(); track("plan_index_started", { pages }); }
            else if (st === "ready" && indexingSince) { track("plan_index_finished", { pages, seconds: Math.round((Date.now() - indexingSince) / 1000) }); indexingSince = 0; }
            if (st === "error" && out.index.indexer?.code === "spend_limit" && !spendNoted) { spendNoted = true; track("spend_limit_hit", { feature: "indexer" }); }   // the platform refused for the monthly limit (once per project view)
            if (st === "error" && indexingSince) { track("plan_index_failed", { reason_code: String(out.index.code || out.index.locked?.code || "error") }); indexingSince = 0; }
          } catch { /* analytics never breaks the poll */ }
          // a read that just ended took its pages off the free allowance: ask again, so the Free to start notch counts down
          if (readEnded(prev, out.index)) recountFree();
        }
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
      alive = false; clearTimeout(timer); clearTimeout(recount);
      document.removeEventListener("visibilitychange", onVisible); window.removeEventListener(CARD_ADDED, onCard);
    };
  }, [projectId, key, enabled, sheets]);
  // The same project's last answer stays until the next one lands: a change of its files (an upload finishing, a hash
  // arriving) restarts the poll but never blanks the progress mid-read (fix round F3: the Overview's band vanished).
  if (snapshot?.key === key) return snapshot.index;
  return snapshot && snapshot.key.split("|")[0] === String(projectId) ? snapshot.index : null;
}
