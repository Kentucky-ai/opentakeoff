// StatusMark — the drawing-index status glyph: ○ not started, ◐ in progress, ● done, △ needs you (amber, with a count).
// Drawn as SVG so every look and font renders the same shape; the state is always in words for screen readers
// (and in `title` for a pointer), never by colour alone.
//
//   <StatusMark status="needs" count={3} />          → △3, read as "Needs you: 3"
//   <StatusMark status="done" label="Documents read" />  → ●, read as "Documents read: Done"
import { statusMeta } from "./setModel.js";

const SHAPES = {
  none: <circle cx="6" cy="6" r="4.4" fill="none" stroke="currentColor" strokeWidth="1.3" />,
  progress: (
    <>
      <circle cx="6" cy="6" r="4.4" fill="none" stroke="currentColor" strokeWidth="1.3" />
      <path d="M6 1.6 A4.4 4.4 0 0 0 6 10.4 Z" fill="currentColor" />
    </>
  ),
  done: <circle cx="6" cy="6" r="5" fill="currentColor" />,
  needs: <path d="M6 1.7 L10.9 10.3 H1.1 Z" fill="var(--set-needs-tint)" stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round" />,
};

/**
 * @param {object} p
 * @param {"none"|"progress"|"done"|"needs"|string} p.status  any status word (normalised; unknown → none)
 * @param {number} [p.count]   shown beside a needs mark (e.g. 3 open questions)
 * @param {string} [p.label]   what the mark is about — prefixed to the spoken state ("Estimate: In progress")
 * @param {boolean} [p.decorative]  hide from assistive tech when the surrounding text already says the state
 * @param {"sm"|"md"} [p.size]
 */
export default function StatusMark({ status, count, label, decorative = false, size = "md", className = "" }) {
  const m = statusMeta(status, count);
  const spoken = label ? `${label}: ${m.label}` : m.label;
  return (
    <span className={`set-mark ${className}`.trim()} data-status={m.status} data-tone={m.tone} data-size={size}
      title={spoken} {...(decorative ? { "aria-hidden": true } : { role: "img", "aria-label": spoken })}>
      <svg viewBox="0 0 12 12" width="12" height="12" aria-hidden="true" focusable="false">{SHAPES[m.status]}</svg>
      {m.count != null && m.status === "needs" && <span className="set-mark-n" aria-hidden="true">{m.count}</span>}
    </span>
  );
}
