// Stamp — for decisive, final states only (Reviewed · Sent · Won · Lost · Approved): a thin double-rule rectangle,
// uppercase and letter-spaced, no rotation, no texture. Optional date and initials sit under the word like a
// reviewer's stamp. Tone follows the decision (teal for reviewed / approved / won, ink for sent, muted for lost)
// unless `tone` says otherwise. Use sparingly — a stamp on everything means nothing.
//
//   <Stamp kind="reviewed" date="Oct 31" by="DE" />   <Stamp kind="lost">Lost · price</Stamp>
import { stampTone } from "./setModel.js";

/**
 * @param {object} p
 * @param {"reviewed"|"sent"|"won"|"lost"|"approved"|string} [p.kind]
 * @param {React.ReactNode} [p.children]   the word (defaults to the kind)
 * @param {string} [p.date]
 * @param {string} [p.by]                  initials
 * @param {"accent"|"ink"|"muted"|"needs"} [p.tone]
 * @param {"sm"|"md"} [p.size]
 */
export default function Stamp({ kind = "reviewed", children, date, by, tone, size = "md", className = "" }) {
  const word = children ?? String(kind);
  const meta = [date, by].filter(Boolean).join(" · ");
  return (
    <span className={`set-stamp ${className}`.trim()} data-tone={stampTone(kind, tone)} data-size={size}>
      <span className="set-stamp-word">{word}</span>
      {meta && <span className="set-stamp-meta">{meta}</span>}
    </span>
  );
}
