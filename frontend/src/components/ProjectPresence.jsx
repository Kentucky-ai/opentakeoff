import { presenceColor } from "../lib/presence.js";
import { tx } from "../i18n/index.js";

export default function ProjectPresence({
  people,
  onFollow,
  following,
  compact = false,
}) {
  if (!people.length) return null;
  return (
    <div
      aria-label={tx("People on this project")}
      style={{
        display: "inline-flex",
        gap: 6,
        alignItems: "center",
        flexWrap: "wrap",
      }}
    >
      {people.map((person) => {
        const canFollow =
          !compact &&
          onFollow &&
          person.where.page === "canvas" &&
          person.where.sheet_id;
        const Avatar = canFollow ? "button" : "span";
        return (
          <Avatar
            key={person.user_id}
            type={canFollow ? "button" : undefined}
            onClick={canFollow ? () => onFollow(person.user_id) : undefined}
            aria-pressed={canFollow ? following === person.user_id : undefined}
            aria-label={
              canFollow
                ? tx("Follow {{name}}", { name: person.name })
                : `${person.name} on ${person.where.page}`
            }
            title={`${person.name} · ${person.where.page}${canFollow ? " " + tx("· Click to follow") : ""}`}
            style={{
              display: "inline-flex",
              alignItems: "center",
              justifyContent: "center",
              width: compact ? 18 : 26,
              height: compact ? 18 : 26,
              padding: 0,
              border:
                following === person.user_id
                  ? "2px solid var(--ink)"
                  : "1px solid transparent",
              borderRadius: "50%",
              background: presenceColor(person.user_id, person),
              color: "#fff",
              fontSize: compact ? 9 : 11,
              fontWeight: 600,
              cursor: canFollow ? "pointer" : "default",
            }}
          >
            {person.actor_kind === "agent"
              ? "AI"
              : person.name
                  .split(/\s+/)
                  .map((part) => part[0])
                  .slice(0, 2)
                  .join("")}
          </Avatar>
        );
      })}
    </div>
  );
}
