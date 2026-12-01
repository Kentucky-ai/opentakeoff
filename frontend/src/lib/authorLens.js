// Pure helpers for the author lens (components/presence/AuthorLens.jsx). `authors` is Map<shape id, author id>
// from the op log; a shape with no entry came from before team attribution ("imported").
import { UNATTRIBUTED_COLOR } from "./identityColor.js";

/** Count each author's shapes among `shapes`; people with none are left out. */
export function lensPeople(shapes, authors, people) {
  const counts = new Map();
  for (const shape of shapes) {
    const who = authors.get(shape.id) || "imported";
    counts.set(who, (counts.get(who) || 0) + 1);
  }
  const known = new Map(people.map((p) => [p.id, p]));
  if (counts.has("imported") && !known.has("imported")) known.set("imported", { id: "imported", name: "Earlier work", kind: "system", color: UNATTRIBUTED_COLOR });
  return [...counts.entries()].map(([id, count]) => ({ ...(known.get(id) || { id, name: "Teammate", kind: "user" }), count }))
    .sort((a, b) => (a.kind === "system") - (b.kind === "system") || b.count - a.count || a.name.localeCompare(b.name));
}

/** Is this shape dimmed by the lens? (Filtering to one author dims everyone else's work.) */
export const lensDims = (lens, authors, shapeId) => lens?.who != null && (authors.get(shapeId) || "imported") !== lens.who;

