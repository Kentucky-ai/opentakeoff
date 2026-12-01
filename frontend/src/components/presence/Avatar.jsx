// A teammate's avatar: initials on their identity colour (white text reads at >= 4.6:1 on every palette colour).
// The colour is never the only signal — the initials and the accessible name always come with it.
import { colorOf, initials } from "../../lib/identityColor.js";
import "./presence.css";

export function Avatar({ person, size = 24, ring = false, title, idle = false, className = "", style }) {
  if (!person) return null;
  const agent = person.actor_kind === "agent" || person.kind === "agent";
  return (
    <span className={`pr-avatar ${className}`} data-idle={idle || undefined} data-ring={ring || undefined}
      title={title === undefined ? person.name : title || undefined} aria-hidden={title === "" ? true : undefined}
      style={{ "--pr-color": colorOf(person), width: size, height: size, fontSize: Math.max(10, Math.round(size * 0.42)), ...style }}>
      {agent ? "AI" : initials(person.name)}
    </span>
  );
}

/** Up to `max` overlapping avatars and a "+N"; one accessible label names everyone. */
export function AvatarStack({ people = [], max = 3, size = 20, label, className = "" }) {
  if (!people.length) return null;
  const shown = people.slice(0, max), more = people.length - shown.length;
  const names = people.map((p) => p.name).join(", ");
  return (
    <span className={`pr-stack ${className}`} role="img" aria-label={label || `${names} ${people.length === 1 ? "is" : "are"} here`} title={label || names}>
      {shown.map((person) => <Avatar key={person.user_id || person.id} person={person} size={size} title="" />)}
      {more > 0 && <span className="pr-avatar pr-more" style={{ width: size, height: size, fontSize: Math.max(10, Math.round(size * 0.42)) }}>+{more}</span>}
    </span>
  );
}

/** A small identity dot with the person's name — uploads, activity, comments. */
export function PersonDot({ person, children }) {
  if (!person) return children || null;
  return (
    <span className="pr-person">
      <span className="pr-dot" aria-hidden="true" style={{ "--pr-color": colorOf(person) }} />
      {children ?? person.name}
    </span>
  );
}
