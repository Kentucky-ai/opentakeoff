// The canvas dock's Conditions button (CanvasDock). A docked Schedules panel takes the Conditions column's place, and a
// Doors & windows package opens Door schedules on load (useDoorSuite), so the column was "open" but hidden: the button
// showed pressed and a click only toggled the hidden column, so nothing on screen changed. Pure: no React.

/** Whether the Conditions column is on screen. */
export const conditionsShown = (railOpen, schedulesDocked) => !!railOpen && !schedulesDocked;

/** What a click on Conditions does: show the column (closing the docked Schedules that covers it), or hide it. */
export function conditionsClick(railOpen, schedulesDocked) {
  if (schedulesDocked) return { railOpen: true, schedulesOpen: false };
  return { railOpen: !railOpen };
}
