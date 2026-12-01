import { useRef, useState } from "react";
import { Icon } from "../../brand/icons.jsx";
import { SetEmpty } from "../../components/set/index.js";
import { tx } from "../../i18n/index.js";

// canvas_only is display-only (lib/projectNav.js scopeStatusKey): a measured tag no
// document names must not read "On plans". It is never stored on a scope item.
export const SCOPE_LABEL = { present: tx("On plans"), missing: tx("Missing"), conflict: tx("Conflict"), canvas_only: tx("Canvas only") };

export const SCOPE_COLOR = { present: "var(--c-positive)", missing: "var(--c-warning)", conflict: "var(--c-danger)", canvas_only: "var(--c-warning)" };

// FlooringType enum (backend model.py) — drives the Scope-tab type picker so an
// estimator can pin an "other"/unknown scope to the assembly that prices it.
export const FLOORING_TYPES = ["carpet_tile", "carpet", "lvt", "vct", "sheet_vinyl", "rubber", "ceramic", "porcelain", "stone", "terrazzo", "hardwood", "epoxy", "polished_concrete", "base", "stairs", "transition", "other", "unknown"];

export const PRIO_COLOR = { blocking: "var(--c-danger)", high: "var(--c-warning)", nice_to_have: "var(--ink-muted)" };

export const RESULT_COLOR = { pass: "var(--c-positive)", fail: "var(--c-danger)", needs_info: "var(--c-warning)" };

export const CHECK_LABEL = { warrantability: tx("Warrantability"), astm_match: tx("Standard"), ibc: tx("IBC / Code"), substitution: tx("Substitution"), owner_furnished: tx("Owner-furnished") };


export function Badge({ text, color }) {
  const t = String(text || "");
  return <span className="ot-badge no-dot" style={{ "--tone": color || "var(--ink-muted)" }}>{t.charAt(0).toUpperCase() + t.slice(1)}</span>;
}

export function SectionTitle({ children }) {
  return <h3 className="ot-section-title ot-project-section">{children}</h3>;
}

// A quiet one-line "nothing here yet" inside a section.
export function Empty({ children }) {
  return <p className="ot-empty-note">{children}</p>;
}

// A tab with nothing in it yet: what it is for, and the one thing to do next.
// The workspace's empty blocks use the one empty-state pattern (art direction): a fine line drawing on the drafting
// grid, one sentence, one action — not an icon on a tinted tile. `icon` (the old prop) picks the nearest drawing.
const DRAWING_FOR = { flag: "sheet", rfq: "inbox", product: "plan", approve: "search", inbox: "inbox", search: "search" };
export function EmptyState({ icon, drawing, title, children, actions }) {
  return (
    <SetEmpty size="panel" drawing={drawing || DRAWING_FOR[icon] || "sheet"} title={title} body={children || undefined} action={actions || undefined} />
  );
}

export function DropZone({ onFiles, accept, multiple = true, disabled, busy, title, hint }) {
  const [over, setOver] = useState(false);
  const inputRef = useRef(null);
  const handle = (files) => { const arr = Array.from(files || []); if (arr.length) onFiles(arr); };
  return (
    <div
      className={`ot-drop ot-drop-row${over ? " is-over" : ""}`}
      role="button" tabIndex={disabled ? -1 : 0} aria-disabled={disabled || undefined}
      onDragOver={(e) => { e.preventDefault(); if (!disabled) setOver(true); }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => { e.preventDefault(); setOver(false); if (!disabled) handle(e.dataTransfer.files); }}
      onClick={() => !disabled && inputRef.current?.click()}
      onKeyDown={(e) => { if (!disabled && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); inputRef.current?.click(); } }}
      style={{ opacity: disabled && !busy ? 0.6 : 1, cursor: disabled ? "default" : "pointer" }}
    >
      <input ref={inputRef} type="file" accept={accept} multiple={multiple} style={{ display: "none" }}
        onChange={(e) => { handle(e.target.files); e.target.value = ""; }} />
      <span className="ot-empty-art" aria-hidden="true"><Icon name="upload" size={22} /></span>
      <span className="ot-drop-text">
        <span className="ot-drop-title">{busy ? tx("Uploading…") : over ? tx("Drop to upload") : title}</span>
        {hint && <span className="ot-drop-hint">{hint}</span>}
      </span>
    </div>
  );
}

export const DOC_KIND = { plan: "Plans", spec: "Specs", attachment: "Reference" };
