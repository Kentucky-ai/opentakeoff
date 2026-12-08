// Delta — the revision triangle drawings use to flag a change: a small amber △ with the number inside it. It
// replaces generic "updated" badges. Hover or keyboard focus shows what changed ("Changed since reviewed: …");
// the same words are its accessible description. With `onClick` it becomes a button (e.g. open the inspector's
// History tab).
//
//   <Delta count={2} changes={["takeoff moved 412 → 447 LF", "unit price $3.10 → $3.35"]} />
import { useId } from "react";
import { deltaLabel, markCount } from "./setModel.js";
import { tx } from "../../i18n/index.js";

/**
 * @param {object} p
 * @param {number} [p.count]                 number in the triangle (omit for a bare △)
 * @param {string|string[]} [p.changes]      what changed, short phrases
 * @param {string} [p.since]                 "reviewed" (default), "sent", "addendum 2"…
 * @param {() => void} [p.onClick]
 * @param {"sm"|"md"} [p.size]
 */
export default function Delta({ count, changes, since = "reviewed", onClick, size = "md", className = "" }) {
  const id = useId();
  const n = markCount(count);
  const text = n == null ? "" : n > 99 ? "99+" : String(n);
  const words = deltaLabel(n, changes, since);
  const Tag = onClick ? "button" : "span";
  return (
    <Tag className={`set-delta ${className}`.trim()} data-size={size} data-wide={text.length > 1 ? "" : undefined}
      {...(onClick ? { type: "button", onClick } : { tabIndex: 0, role: "img" })}
      aria-label={n == null ? tx("Changed") : `${n} ${n === 1 ? tx("change") : tx("changes")}`} aria-describedby={`${id}-tip`}>
      <svg className="set-delta-tri" viewBox="0 0 22 18" aria-hidden="true" focusable="false">
        <path d="M11 1.6 L20.6 16.4 H1.4 Z" />
      </svg>
      {text && <span className="set-delta-n" aria-hidden="true">{text}</span>}
      <span className="set-tip" role="tooltip" id={`${id}-tip`}>{words}</span>
    </Tag>
  );
}
