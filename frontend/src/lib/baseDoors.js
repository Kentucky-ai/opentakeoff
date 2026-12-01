// Base minus doors (coordinator decision, flooring trade check 2026-11-21): the server's answer (backend base_doors.py,
// POST /canvas/base-door-openings) put on the runs. A run with doors found carries them as derive_base does
// (origin.derived.openings_lf, re-subtracted by lib/shapeMetrics on every recompute) with each door and its source;
// a run with none carries the reason and loses an earlier door deduction; a run deducted by hand is never touched.
import { tx } from "../i18n/index.js";
export function applyBaseDoors(shapes, results) {
  const by = new Map((results || []).map((r) => [r.shape_id, r]));
  const changed = new Set();
  const next = (shapes || []).map((s) => {
    const r = by.get(s.id);
    const derived = s.origin?.derived || {};
    if (!r || derived.openings_by === "hand") return s;
    let d;
    if (r.deducted) {
      d = { ...derived, openings_lf: r.openings_lf, openings_by: "doors", openings_detail: r.doors, openings_note: r.note || "" };
    } else {
      const { openings_lf, openings_by, openings_detail, ...rest } = derived;
      d = openings_by === "doors" ? { ...rest, openings_note: r.note } : { ...derived, openings_note: r.note };
    }
    changed.add(s.id);
    return { ...s, origin: { ...(s.origin || {}), derived: d } };
  });
  return { shapes: next, changed };
}

// One line for the panel: how many runs lost how many LF, and how many runs say why nothing came off.
export function baseDoorsSummary(results) {
  const list = results || [];
  const done = list.filter((r) => r.deducted);
  const lf = done.reduce((n, r) => n + (Number(r.openings_lf) || 0), 0);
  const doors = done.reduce((n, r) => n + (r.doors || []).length, 0);
  const left = list.length - done.length;
  if (!list.length) return tx("No base runs on this condition.");
  return tx("{{doors}} door{{v1}} deducted from {{length}} run{{v2}} ({{v3}} LF)", { doors, v1: doors === 1 ? "" : "s", length: done.length, v2: done.length === 1 ? "" : "s", v3: +lf.toFixed(2) })
    + (left ? tx("; {{left}} run{{v1}} not deducted — see each run's note", { left, v1: left === 1 ? "" : "s" }) : "");
}
