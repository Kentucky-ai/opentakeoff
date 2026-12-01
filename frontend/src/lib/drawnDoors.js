import { tx } from "../i18n/index.js";
// The doors drawn on a sheet, read free by the open-source door reader (GET canvas/drawn-doors, backend os_reading.doors),
// counted the way the open-source app's Doors suite counts them (lib/os doorSuite countLine, heldBack): an opening is one
// frame, a pair is one opening with two door leaves. A toilet-stall door (it comes with the partitions, Division 10) and a
// swing under the cutoff are held out of the count until the person looks. Pure: no React, no DOM.

/** The confidence under which a swing is held out: the open-source app's canvas uses doorReader.ts DOOR_CUTOFFS.foundFirst
 *  (0, every swing counted; only stall doors held). */
export const FREE_DOOR_CUTOFF = 0;

export const freeDoorHeld = (d) => !!d?.stall || (d?.confidence != null && d.confidence < FREE_DOOR_CUTOFF - 1e-9);

export function drawnDoorCounts(doorsRead) {
  const all = Array.isArray(doorsRead) ? doorsRead : [];
  const counted = all.filter((d) => !freeDoorHeld(d));
  return {
    openings: counted.length,
    leaves: counted.reduce((n, d) => n + (d.pair ? 2 : Math.max(1, d.leaves || 1)), 0),
    pairs: counted.filter((d) => d.pair).length,
    dashed: counted.filter((d) => d.dashed).length,
    stalls: all.filter((d) => d.stall).length,
    unsure: all.filter((d) => !d.stall && freeDoorHeld(d)).length,
  };
}

const plural = (n, one, many = `${one}s`) => `${n} ${tx(n === 1 ? one : many)}`;

/** "9 openings · 10 door leaves" */
export const drawnDoorCountLine = (c) => `${plural(c.openings, "opening")} · ${plural(c.leaves, "door leaf", "door leaves")}`;

/** 3.0 → 3'-0" */
export function feetInches(ft) {
  const inches = Math.round(ft * 12);
  return `${Math.floor(inches / 12)}'-${inches % 12}"`;
}

/** One door's line in the list: "Door 2 · Pair · 6'-0" as drawn · dashed". */
export function drawnDoorLabel(d, i) {
  return [`Door ${i + 1}`, d.pair ? "Pair" : "Single", d.width_ft ? `${feetInches(d.width_ft)} as drawn` : null, d.dashed ? "dashed" : null,
    d.stall ? "stall door (held out)" : freeDoorHeld(d) ? "unsure (held out)" : null].filter(Boolean).join(" · ");
}

export { plural };
