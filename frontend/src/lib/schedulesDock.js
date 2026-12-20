// The canvas's Schedules dock (CanvasDock "Schedules", PlanSchedules) and the account answer it is gated on.
//
// Schedules read off the drawings are the Plan Indexer's: the dock shows when the company has it (the account view,
// GET /api/ka/account, asked once per page load) AND this set is being read or read. Two things made it stay away after a
// read finished until the page was reloaded (timed run 2026-12-15):
// - the account view is asked once; an answer taken while the account check failed for a moment ("no Plan Indexer")
//   stood for the rest of the page's life. The read ending is a reason to ask again (accountRecheckDue);
// - the summary's raw "locked" (the same blink) hid the dock while the Plan Indexer was still reading the set on the
//   platform; the live read state (indexWalk.js guideIndexState) says "indexing" then.
import { guideIndexState } from "./indexWalk.js";

const NOT_READ = new Set(["locked", "needs_ok", "needs_card"]);
const READING = new Set(["indexing", "stale"]);

export function schedulesDockOn(kaView, index) {
  const st = guideIndexState(index);
  if (!kaView?.features?.plan_indexer || NOT_READ.has(st)) return false;
  return st === "indexing" || (index?.files_indexed || 0) > 0;
}

// Ask the account again (lib/account.js refreshNow) when the plan index moves from `prev` to `index`:
// - a read just ended: it was being read (indexing/stale, or "locked" over a job the platform was reading) and is read now;
// - the set shows the Plan Indexer's own read (its indexer "ready", files read) while the account view says the company
//   has no Plan Indexer: that answer is stale.
// Only on a change of the read state, so an answer that still says "no" is not asked again on every poll.
export function accountRecheckDue(prev, index, kaView) {
  const was = guideIndexState(prev), now = guideIndexState(index);
  if (!index || (was === now && (prev?.files_indexed || 0) === (index?.files_indexed || 0))) return false;
  if (READING.has(was) && now === "ready") return true;
  const readByIndexer = (index.files_indexed || 0) > 0 && index.indexer?.state === "ready";
  return readByIndexer && !!kaView?.loaded && !kaView?.features?.plan_indexer;
}

// Whether the Schedules dock is open, remembered per project on this browser (live test r30, item 12b): it opened
// closed on every visit, while the conditions rail and the Takeoffs panel come back as they were left. `storage` is
// localStorage (or a stand-in); a storage that refuses leaves the dock closed and the choice for this visit only.
export const schedulesOpenKey = (projectId) => `otp.schedules.open.${projectId || ""}`;
const browserStorage = () => { try { return globalThis.localStorage || null; } catch { return null; } };
export function recallSchedulesOpen(projectId, storage = browserStorage()) {
  if (!projectId) return false;
  try { return storage?.getItem(schedulesOpenKey(projectId)) === "1"; } catch { return false; }
}
export function rememberSchedulesOpen(projectId, open, storage = browserStorage()) {
  if (!projectId) return;
  try {
    if (open) storage?.setItem(schedulesOpenKey(projectId), "1");
    else storage?.removeItem(schedulesOpenKey(projectId));
  } catch { /* private mode: this visit only */ }
}

// The Schedules dock's width, remembered per project on this browser as its open state is (retest 2026-12-16: dragged to
// 921 px, it came back at 720 after a reload). null: none remembered (the dock takes its default, half the window). The
// width is clamped to the window where it is shown (rightDock.js clampSchedules), so a width kept on a wide screen is
// never wider than a smaller one allows.
export const schedulesWidthKey = (projectId) => `otp.schedules.width.${projectId || ""}`;
export function recallSchedulesWidth(projectId, storage = browserStorage()) {
  if (!projectId) return null;
  try {
    const n = Number(storage?.getItem(schedulesWidthKey(projectId)));
    return Number.isFinite(n) && n > 0 ? Math.round(n) : null;
  } catch { return null; }
}
export function rememberSchedulesWidth(projectId, width, storage = browserStorage()) {
  const n = Number(width);
  if (!projectId || !Number.isFinite(n) || n <= 0) return;
  try { storage?.setItem(schedulesWidthKey(projectId), String(Math.round(n))); } catch { /* private mode: this visit only */ }
}
