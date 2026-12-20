// The expanded tool rail (layout 2026-10-30): every tool the rail's menus hold — More tools, Mark up, Scale, Aids —
// laid out at once with its name and shortcut, so an estimator can see the whole kit without opening a menu. It takes
// the very item lists the menus render (same handlers, same disabled rules), so the two views can never disagree.
import { Icon } from "../brand/icons.jsx";
import { platformShortcut } from "../lib/canvasFeedback.js";
import { tx } from "../i18n/index.js";

// the tray's tile names: short enough to sit under an icon (the full name is the tile's tooltip), and each says what the
// tool does in plain words — "Pick run" or "Zone check" left the estimator guessing
// i18n: translate values
const SHORT = { trace: "Follow a line", surface: "Vertical surface", deduct: "Polygon cutout", "deduct-rect": "Rectangle cutout",
  check: "Check a dimension", multiSelect: "Multi-select", sweep: "Count all like this", runpick: "Take a drawn run", runpoint: "Run between 2 ends",
  approve: "Approval stamp", "ai-takeoff": "AI takeoff", propose: "Rooms from schedule", transitions: "Make transitions", schedule: "Import a schedule",
  questions: "Questions",
  "m-arrow": "Arrow", "m-highlight": "Highlight", "m-callout": "Callout", "m-cloud": "Cloud", "m-text": "Text",
  "m-dimension": "Dimension", "m-image": "Image", "m-sweep": "Mark all like this", "m-select": "Select markups", Stamps: "Stamp library", "m-favorites": "Saved styles",
  calibrate: "Set scale by length", snap: "Snap to lines", angle: "45° / 90° guides" };

export default function ToolPalette({ groups, short = false, onPicked = null }) {
  return groups.map(([heading, items]) => (
    <div key={heading} className="cv-pal-group" role="group" aria-label={heading}>
      <div className="cv-pal-h">{heading}</div>
      <div className="cv-pal-items">
      {items.map((it, i) => {
        if (!it || it === "divider") return <div key={i} className="cv-pal-div" role="separator" />;
        if (it.section) return it.section.startsWith(heading) ? null : <div key={i} className="cv-pal-sub">{it.section}</div>;
        if (it.note) return <div key={i} role="note" className="cv-pal-note">{it.note}</div>;
        if (it.custom) return <div key={it.id || i} className="cv-pal-custom">{it.custom}</div>;
        const checkable = "checked" in it;
        return (
          <button key={it.id || i} type="button" className="cv-pal-item" data-active={it.active || undefined} data-locked={it.locked ? "" : undefined} data-questions-toggle={it.id === "questions" ? "" : undefined} disabled={!!it.disabled}
            title={`${it.title || (short && typeof it.label === "string" ? it.label : "")}${short && it.shortcut ? ` (${platformShortcut(it.shortcut)})` : ""}`} aria-pressed={checkable ? !!it.checked : it.active ? true : undefined}
            onClick={() => { if (!it.disabled) { it.onSelect?.(); onPicked?.(it); } }}
            onMouseEnter={() => { if (!it.disabled) it.onHover?.(true); }} onMouseLeave={() => { if (!it.disabled) it.onHover?.(false); }}>
            <span className="cv-pal-ic" aria-hidden="true">{typeof it.icon === "string" ? <Icon name={it.icon} size={15} /> : it.icon}</span>
            <span className="cv-pal-label">{short ? ((SHORT[it.id] && tx(SHORT[it.id])) || (typeof it.label === "string" ? it.label.split(" — ")[0].replace(/…$/, "") : it.label)) : it.label}</span>
            {it.locked && <span className="cv-pal-lock" title={it.locked.action}>{it.locked.note}</span>}
            {it.count > 0 && <span className="cv-pal-n">{it.count}</span>}
            {it.shortcut && <kbd className="cv-kbd" aria-hidden="true">{platformShortcut(it.shortcut)}</kbd>}
            {checkable && <span className="cv-pal-check" aria-hidden="true" style={{ visibility: it.checked ? "visible" : "hidden" }}><Icon name="check" size={13} /></span>}
          </button>
        );
      })}
      </div>
    </div>
  ));
}
