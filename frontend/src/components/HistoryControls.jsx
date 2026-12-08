// Visible Undo / Redo with a named history (UI rewrite 2026-10-30, audit #15). The canvas kept one gesture history
// that only ⌘Z could reach; these buttons say what they will undo ("Undo: delete CPT-1 area"), and the list shows the
// recent steps so a run of edits can be stepped back to a chosen point. Glyphs follow the platform (lib/canvasFeedback).
import { Icon } from "../brand/icons.jsx";
import ToolMenu from "./ToolMenu.jsx";
import { keyGlyphs } from "../lib/canvasFeedback.js";
import { entryLabel } from "../lib/canvasHistory.js";
import { tx } from "../i18n/index.js";

const SHOWN = 12;   // the list is a recent-steps view, not an archive (Revisions is the archive)

export default function HistoryControls({ undo = [], redo = [], onUndo, onRedo, onUndoTo, disabled = false, onMenuOpenChange }) {
  const keys = keyGlyphs();
  const nextUndo = undo[undo.length - 1], nextRedo = redo[redo.length - 1];
  const undoName = nextUndo ? tx("Undo: {{entryLabel}}", { entryLabel: entryLabel(nextUndo) }) : tx("Nothing to undo");
  const redoName = nextRedo ? tx("Redo: {{entryLabel}}", { entryLabel: entryLabel(nextRedo) }) : tx("Nothing to redo");
  const recent = undo.slice(-SHOWN).reverse();
  const items = recent.length
    ? [{ section: tx("Undo back to") },
        ...recent.map((e, i) => ({ id: `u${undo.length - i}`, icon: "undo", label: entryLabel(e), title: i ? tx("Undo {{v1}} steps, through this one", { v1: i + 1 }) : undoName,
          onSelect: () => onUndoTo(i + 1) })),
        ...(undo.length > SHOWN ? [{ note: tx("{{v1}} older step{{v2}} — keep pressing Undo, or restore a revision.", { v1: undo.length - SHOWN, v2: undo.length - SHOWN === 1 ? "" : "s" }) }] : []),
        ...(redo.length ? ["divider", { id: "redo", icon: "redo", label: tx("Redo: {{entryLabel}}", { entryLabel: entryLabel(nextRedo) }), shortcut: keys.redo, onSelect: onRedo }] : [])]
    : [{ note: tx("No edits yet in this session. Shapes, cuts, flips, seals and condition deletes appear here as you work.") }];
  return (
    <span className="cv-history" role="group" aria-label={tx("Undo history")}>
      <button type="button" className="ot-icon-btn cv-history-btn" onClick={onUndo} disabled={disabled || !nextUndo}
        aria-label={undoName} title={`${undoName} (${keys.undo})`}><Icon name="undo" size={16} /></button>
      <button type="button" className="ot-icon-btn cv-history-btn" onClick={onRedo} disabled={disabled || !nextRedo}
        aria-label={redoName} title={`${redoName} (${keys.redo})`}><Icon name="redo" size={16} /></button>
      <ToolMenu title={tx("History — recent steps, newest first")} face={<><Icon name="revisions" size={15} /><span className="cv-sr">{tx("History")}</span></>} items={items}
        faceClassName="cv-history-menu"
        menuStyle={{ minWidth: 260 }} onOpenChange={onMenuOpenChange} disabled={disabled}
        faceStyle={{ padding: "6px 6px", border: "1px solid transparent" }} />
    </span>
  );
}
