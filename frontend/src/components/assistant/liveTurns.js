// Turns whose answer arrived in this window: Turn marks a turn while it runs. A result card opens its panel by itself
// only for these. A card reloaded with an old conversation keeps its button but never moves the canvas: reopening a
// project put the person back on an old doors sheet with the Doors panel open (owner 2026-12-21).
const LIVE = new Set();

export function markLive(turnId) {
  if (turnId) LIVE.add(turnId);
}

export function isLive(turnId) {
  return !!turnId && LIVE.has(turnId);
}
