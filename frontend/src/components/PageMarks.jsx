// PageMarks — what the Plan Indexer read on each page, for the canvas walk over a set just dropped (lib/indexWalk.js).
//
// GET /plan-index/marks (backend/plan_marks.py) lists, per sheet, the boxes a reader actually read: the title-block
// sheet number, the drawing title, scale notes, schedules, legends, rooms and callouts, in page fractions. It is polled
// while the set is being read. Nothing is guessed here: an empty page stays empty.
import React, { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { tx } from "../i18n/index.js";

export const MARK_KINDS = [
  { id: "sheet_no", label: () => tx("Sheet number") },
  { id: "title", label: () => tx("Drawing title") },
  { id: "scale", label: () => tx("Scale") },
  { id: "schedule", label: () => tx("Schedule") },
  { id: "legend", label: () => tx("Legend") },
  { id: "room", label: () => tx("Room") },
  { id: "callout", label: () => tx("Callout") },
];

const POLL_MS = 3000;
const reading = (planIndex) => planIndex?.state === "indexing";

// {sheets, read:Set, order:Map(sheet → the order it arrived in), live, liveOrder} for the project, refreshed while it is read
export function usePlanMarks(projectId, planIndex) {
  const [marks, setMarks] = useState({ sheets: {}, read: new Set(), readIndexer: new Set(), order: new Map(), settled: false,
    live: {}, liveOrder: [] });
  const orderRef = useRef(new Map());
  const active = reading(planIndex);
  const done = planIndex?.files_indexed || 0;
  useEffect(() => {
    if (!projectId) return undefined;
    let alive = true, timer = null;
    const load = async () => {
      try {
        const got = await api.planIndexMarks(projectId);
        if (!alive || !got) return;
        const order = orderRef.current;
        for (const key of got.read || []) if (!order.has(key)) order.set(key, order.size);
        // settled: this answer came after the set stopped being read, so an empty readIndexer means there is nothing to show
        // live / liveOrder: each sheet's table boxes as the Plan Indexer sends them mid-read, in the order they came back
        // (plan_marks.live_marks; absent from an older backend or with the platform's switch off)
        setMarks({ sheets: got.sheets || {}, read: new Set(got.read || []), readIndexer: new Set(got.read_indexer || []), order: new Map(order), settled: !active,
          live: got.live || {}, liveOrder: got.live_order || [] });
      } catch { /* the boxes are a view of the reading: without them the cards are as before */ }
      if (alive && active) timer = setTimeout(load, POLL_MS);
    };
    load();
    return () => { alive = false; clearTimeout(timer); };
  }, [projectId, active, done]);
  return { ...marks, reading: active };
}
