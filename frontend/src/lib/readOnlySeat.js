// The read-only OWNER seat (company view) may look at a plan but not change it:
// the server refuses every write with 403. The canvas used to offer the drawing
// tools anyway, so an owner could draw a shape that was never saved, while
// autosave PUT and the capture stream threw 403s into the console.
//
// What stays: select (click to pick a shape and read its quantities, drag to pan),
// the distance check, the zone check and pointing at a run for the Assistant (ephemeral, never stored), and everything that
// is not a tool at all — zoom, sheets, search, gallery.
import { tx } from "../i18n/index.js";
export const READ_ONLY_TOOLS = new Set(["select", "check", "zone", "runpoint", "runpick"]);
export const READ_ONLY_HINT = tx("Read-only seat — you can view, zoom and measure a distance, but drawing and editing are off.");

export const toolAllowedFor = (readOnly, tool) => !readOnly || READ_ONLY_TOOLS.has(tool);

// Condition-panel handlers that change data. Everything else the panel calls
// (activate, locate, hide, open source, refresh a list) is view-only.
export const PANEL_WRITE_HANDLERS = [
  "onTogglePin", "onBulkWaste", "onBulkColor", "onBulkDelete", "onUpdateCond", "onBaseDoors", "onSetCondParam",
  "onSetFlooringType", "onAddCondition", "onDeleteCondition", "onUpdateBuildupRow", "onRemoveBuildupRow",
  "onAcceptBuildupEdit", "onRejectBuildupEdit", "onAcceptAllBuildupEdits", "onAddSupportRow", "onApplyTradeRows", "onSetEdgeRole",
  "onAddWaterproofing", "onSetFinishWaste", "onPopulateTypical", "onUseWasteDefault", "onFollowFamilyRow",
  "onRestoreDroppedRow", "onSplitCondition", "onSavePlay", "onApplyPlay", "onDeletePlay", "onAddLabel",
  "onRenameLabel", "onRemoveLabel", "onAddLibraryMaterial", "onDeleteLibMaterial",
];

// Returns the handler map with every writing handler replaced by `refuse`.
export function lockPanelHandlers(handlers, refuse) {
  const out = { ...handlers };
  for (const k of PANEL_WRITE_HANDLERS) if (k in out) out[k] = refuse;
  return out;
}

// Shape commands the canvas may still apply on a read-only seat: loading the
// saved document and folding in a live update from the server. Every other
// command is a user edit.
export const READ_ONLY_SHAPE_COMMANDS = new Set(["replace", "sync"]);
