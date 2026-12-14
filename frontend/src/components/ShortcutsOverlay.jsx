// "?" on the canvas (UI rewrite 2026-10-30, audit #52): the keyboard map over the drawing instead of a trip to the user
// guide that lost the sheet, zoom and solo. Names match the toolbar (D = Polygon cutout), glyphs match the platform, and
// every binding listed here is a real one wired in TakeoffCanvas.
import { useEffect, useRef, useState } from "react";
import { getSingleKeys, setSingleKeys } from "../lib/singleKeys.js";
import { keyGlyphs } from "../lib/canvasFeedback.js";
import { tx } from "../i18n/index.js";
import { Tx } from "../i18n/Tx.jsx";

export function canvasShortcuts(mac) {
  const k = keyGlyphs(mac), m = (key) => (mac ? `${k.mod}${key}` : `${k.mod}+${key}`), sh = (key) => (mac ? `${k.shift}${key}` : `${k.shift}+${key}`);
  return [
    ["Tools", [["V", "Select"], ["A", "Area"], ["L", "Linear"], ["C", "Count"], ["R", "Rectangle"], [sh("L"), tx("Trace line")],
      ["S", tx("Surface (wall) area")], ["D", tx("Polygon cutout")], [sh("D"), tx("Rectangle cutout")], ["K", tx("Check a dimension")], [sh("K"), tx("Calibrate scale")],
      ["H", "Highlighter"], ["N", tx("Dimension line")]]],
    [tx("While drawing"), [["↵ / double-click", tx("Finish the shape")], ["⌫", tx("Take back the last point")], ["Esc", "Cancel"], ["Tab", tx("Exact dimensions")],
      ["Q", tx("Straight / curve")], [mac ? tx("⇧ (hold)") : tx("Shift (hold)"), tx("Lock to 45°")], [tx("Space + drag"), tx("Pan without leaving the tool")]]],
    ["Edit", [[m("Z"), "Undo"], [mac ? `${k.shift}${k.mod}Z` : "Ctrl+Y", "Redo"], [m("C"), "Copy"], [m("V"), "Paste"], [mac ? `${k.shift}${k.mod}V` : "Ctrl+Shift+V", tx("Place copies")],
      [m("D"), "Duplicate"], ["⌫ / Delete", tx("Delete selected")], [sh("H"), tx("Flip horizontally")], [sh("V"), tx("Flip vertically")], ["T", tx("Another like the selected shape")]]],
    [tx("View & sheets"), [["+ / −", tx("Zoom in / out")], ["0", tx("Fit the sheet")], [tx("Page Up / Page Down"), tx("Previous / next sheet")], ["G", tx("All sheets (gallery)")],
      ["F", tx("Focus mode")], [m("F"), tx("Find in drawings")], [m("P"), tx("Print (marked set PDF)")], ["1 – 9", tx("Make a condition active")], ["?", tx("This list")]]],
  ];
}

export default function ShortcutsOverlay({ onClose, mac }) {
  const ref = useRef(null);
  const [single, setSingle] = useState(getSingleKeys);
  useEffect(() => {
    const opener = document.activeElement;
    ref.current?.focus();
    return () => { if (opener?.isConnected) opener.focus?.({ preventScroll: true }); };
  }, []);
  const onKey = (e) => {
    if (e.key === "Escape" || e.key === "?") { e.preventDefault(); e.stopPropagation(); onClose(); }
    // Tab stays inside the dialog (its close button and the shortcuts switch): lib/modalFocus.js wraps it
  };
  return (
    <div className="ot-overlay cv-keys-overlay" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div ref={ref} tabIndex={-1} role="dialog" aria-modal="true" aria-labelledby="cv-keys-title" className="ot-dialog cv-keys" onKeyDown={onKey}>
        <div className="cv-add-head">
          <strong id="cv-keys-title">{tx("Keyboard shortcuts")}</strong>
          <button type="button" className="ot-icon-btn cv-add-close" aria-label={tx("Close shortcuts")} onClick={onClose}>×</button>
        </div>
        <div className="cv-keys-grid">
          {canvasShortcuts(mac).map(([group, rows]) => (
            <section key={group} aria-label={group}>
              <h3>{group}</h3>
              <dl>{rows.map(([key, what]) => <div key={what}><dt><kbd className="ot-kbd">{key}</kbd></dt><dd>{what}</dd></div>)}</dl>
            </section>
          ))}
        </div>
        <label className="cv-keys-switch" style={{ display: "flex", gap: 8, alignItems: "flex-start", margin: "10px 0 4px" }}>
          <input type="checkbox" checked={single} onChange={(e) => { setSingle(e.target.checked); setSingleKeys(e.target.checked); }} style={{ marginTop: 3 }} />
          <span><Tx k={"<0>Single-key shortcuts</0> (V, A, L, C, R, 0–9 and the other bare keys). Turn off if they fire by accident or clash with speech input or a screen reader; the toolbar and Ctrl+K reach every tool."} c={[<b />]} /></span>
        </label>
        <p className="cv-keys-foot">{tx("Shortcuts pause while you type in a field or a menu is open. The full user guide is under Help.")}</p>
      </div>
    </div>
  );
}
