// The condition side of the schedule ↔ takeoff cross-check (UX audit #10): a small badge on a condition drawn where
// the room finish schedule says another floor ("Room 107 scheduled RF-2, drawn as CPT-1"). For any condition list
// (the canvas Conditions rail, the Takeoffs panel) to render:
//
//   const scheduleFlags = useScheduleFlags(projectId, planIndex, conditions, shapes);   // Map(conditionId → flag)
//   <ScheduleConflictBadge flag={scheduleFlags.get(condition.id)} onShow={() => openSchedules()} />
//
// The hook reads the schedules and rooms once per plan-index version (lib/scheduleTakeoff.js does the matching) and
// recomputes as shapes change; nothing here changes a condition or a quantity.
import { useEffect, useMemo, useState } from "react";
import { api } from "../api.js";
import { conditionScheduleFlags, finishColumns, scheduleCrossCheck } from "../lib/scheduleTakeoff.js";
import { scheduleTableView } from "../lib/scheduleTableView.js";
import "../styles/intake.css";
import { tx } from "../i18n/index.js";

const cache = new Map();   // "<project>|<index version>" → Promise<{tables, rooms}>

function load(projectId, version) {
  const key = `${projectId}|${version}`;
  if (!cache.has(key)) {
    cache.set(key, Promise.all([
      api.sheetGraph(projectId, { part: "tables", limit: 1000 }),
      api.sheetGraph(projectId, { part: "rooms", limit: 1000 }),
    ]).then(([t, r]) => ({ tables: (t.items || []).map(scheduleTableView).filter((x) => finishColumns(x)), rooms: r.items || [] }))
      .catch((e) => { cache.delete(key); throw e; }));
  }
  return cache.get(key);
}

export function useScheduleFlags(projectId, planIndex, conditions, shapes) {
  const [source, setSource] = useState(null);
  const version = planIndex?.state === "ready" ? JSON.stringify([planIndex.files?.map((f) => f.sha256), planIndex.graph?.tables]) : "";
  useEffect(() => {
    if (!projectId || !version) { setSource(null); return undefined; }
    let live = true;
    load(projectId, version).then((s) => { if (live) setSource(s); }).catch(() => { if (live) setSource(null); });
    return () => { live = false; };
  }, [projectId, version]);
  return useMemo(() => (source?.tables.length && source.rooms.length
    ? conditionScheduleFlags(scheduleCrossCheck({ ...source, conditions: conditions || [], shapes: shapes || [] }))
    : new Map()), [source, conditions, shapes]);
}

export default function ScheduleConflictBadge({ flag, onShow = null }) {
  if (!flag) return null;
  const label = flag.count === 1 ? tx("Schedule says otherwise") : tx("{{countN}} rooms differ from schedule", { countN: flag.count });
  return onShow
    ? <button type="button" className="ot-sched-flag" title={flag.text} aria-label={flag.text} onClick={(e) => { e.stopPropagation(); onShow(); }}
      style={{ cursor: "pointer" }} data-schedule-flag>{label}</button>
    : <span className="ot-sched-flag" title={flag.text} role="note" aria-label={flag.text} data-schedule-flag>{label}</span>;
}
