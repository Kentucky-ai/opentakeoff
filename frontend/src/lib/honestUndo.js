// Honest per-user undo in collaboration: your ⌘Z never erases a teammate's later change to the same thing.
// The canvas's undo stack is per tab (lib/shapeCommands.js). When a teammate's operation arrives on the live channel
// for a shape this person's undo entry would revert, and the shape no longer looks the way this person left it,
// that shape is skipped and the person is told who changed it. Pure (scripts/test_honest_undo.mjs).
import { tx } from "../i18n/index.js";

// What a shape "is" for this purpose: the fields a person edits, not server-stamped bookkeeping.
const VOLATILE = new Set(["computed", "quantity_status", "text_spans", "vector_segs_norm", "gid"]);
export function shapeFace(shape) {
  if (!shape) return null;
  const out = {};
  for (const key of Object.keys(shape).sort()) if (!VOLATILE.has(key) && shape[key] !== undefined) out[key] = shape[key];
  return JSON.stringify(out);
}

// Remember the latest writer of each record that was NOT this tab: key "shape:<id>" → { by, seq }. Our own echo
// leaves it alone: an older undo entry of ours still predates the teammate's change. Entries recorded after their
// change carry a later seenSeq, so teammateChanges lets those undo freely.
export function recordForeign(foreign, ops, isOwn = () => false) {
  for (const op of ops || []) {
    if (!op || !op.kind) continue;
    const id = op.entity_id ?? op.id;
    if (typeof id !== "string") continue;
    const key = `${op.kind}:${id}`;
    if (op.client_op_id && isOwn(op.client_op_id)) continue;
    if (op.actor_kind === "system") continue;   // server bookkeeping (quantity refresh) is nobody's edit
    foreign.set(key, { by: op.actor_kind === "agent" ? (op.on_behalf_of ? `Assistant for ${op.on_behalf_of}` : "Assistant") : (op.actor || "A teammate"), seq: op.seq || 0 });
  }
  return foreign;
}

// The ids a shape history entry would put back, read from its revert command.
export function revertIds(revert) {
  if (!revert) return [];
  switch (revert.type) {
    case "add": case "ruleApply": return (revert.shapes || []).map((s) => s.id);
    case "delete": case "reassign": case "review": case "label": return revert.ids || (revert.restore || []).map((r) => r.id) || [];
    case "geom": return (revert.targets || []).map((t) => t.id);
    case "patch": case "wall": case "surround": case "rollcut": case "stack": return [revert.id, ...((revert.rows || []).map((r) => r.id))].filter(Boolean);
    case "cutout": return [revert.parentId, revert.childId].filter(Boolean);
    case "erase": return (revert.targets || []).map((t) => t.id).concat(revert.deleteIds || [], (revert.resurrect?.shapes || []).map((s) => s.id));
    case "derived": return (revert.commands || []).flatMap(revertIds);
    default: return [];
  }
}

// Stamp an entry as it is recorded: how each shape it touched looked right after, and the live sequence it saw.
export function stampEntry(entry, shapesAfter = [], seq = 0) {
  const ids = new Set(revertIds(entry?.revert));
  const faces = {};
  for (const shape of shapesAfter || []) if (ids.has(shape.id)) faces[shape.id] = shapeFace(shape);
  for (const id of ids) if (!(id in faces)) faces[id] = null;   // it did not exist after (the entry deleted it)
  return { ...entry, faces, seenSeq: seq };
}

// Which of the entry's shapes a teammate has changed since: [{ id, by }].
export function teammateChanges(entry, currentShapes = [], foreign = new Map()) {
  if (!entry?.faces) return [];
  const now = new Map((currentShapes || []).map((shape) => [shape.id, shape]));
  const out = [];
  for (const [id, face] of Object.entries(entry.faces)) {
    const writer = foreign.get(`shape:${id}`);
    if (!writer || writer.seq <= (entry.seenSeq || 0)) continue;
    if (shapeFace(now.get(id)) === face) continue;   // they changed it and changed it back: nothing to protect
    out.push({ id, by: writer.by });
  }
  return out;
}

// The revert with the protected shapes taken out, or null when nothing coherent is left to do (then the whole entry
// is skipped — a half-applied compound command would be worse than an honest "left as it is").
export function withoutShapes(revert, skip) {
  const drop = new Set(skip || []);
  if (!drop.size) return revert;
  const keep = (id) => !drop.has(id);
  switch (revert?.type) {
    case "add": case "ruleApply": { const shapes = (revert.shapes || []).filter((s) => keep(s.id)); return shapes.length ? { ...revert, shapes } : null; }
    case "delete": case "reassign": case "review": case "label": {
      const next = { ...revert };
      if (revert.ids) next.ids = revert.ids.filter(keep);
      if (revert.restore) next.restore = revert.restore.filter((r) => keep(r.id));
      if (Array.isArray(revert.prev)) next.prev = revert.prev.filter((p) => keep(p?.id));
      const left = next.ids || next.restore || [];
      return left.length ? next : null;
    }
    case "geom": { const targets = (revert.targets || []).filter((t) => keep(t.id)); return targets.length ? { ...revert, targets } : null; }
    default: return null;
  }
}

// One honest sentence for the toast.
export function skippedMessage(skipped, describe = () => "shape") {
  if (!skipped?.length) return "";
  const people = [...new Set(skipped.map((s) => s.by))];
  const who = people.length === 1 ? people[0] : `${people.slice(0, -1).join(", ")} and ${people.at(-1)}`;
  const what = skipped.length === 1 ? describe(skipped[0].id) : `${skipped.length} shapes`;
  return tx("Left {{what}} as {{who}} changed {{v1}} after you — your undo did not erase their work.", { what, who, v1: skipped.length === 1 ? "it" : "them" });
}
