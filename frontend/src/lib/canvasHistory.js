// Named undo history (UI rewrite 2026-10-30, audit #15). The canvas keeps one gesture history (lib/shapeCommands.js
// recordCommand); each entry now carries a label written in the estimator's words — "delete CPT-1 area",
// "add 3 RF-1 linears" — so the Undo button, its history list and the Undo toast can say what they will do.
// Pure: no React, no DOM (scripts/test_canvas_history.mjs).
import { tx } from "../i18n/index.js";
import { plural } from "./vocabulary.js";

const ROLE_NOUN = { floor_area: "area", deduct: "cutout", linear: "linear", surface_area: "wall", count: "count" };
const VERB = {
  add: "add", ruleApply: "add", delete: "delete", geom: "edit", reassign: "move", label: "relabel", review: "keep",
  patch: "change", cutout: "cut out", erase: "cut", wall: "edit openings on", surround: "edit surround on",
  stack: "edit wall band on", rollcut: "edit roll cut on", derived: "update linked transitions on",
};
const GEOM_VERB = { flip: "flip", tidy: "tidy", move: "move", vertex: "reshape", nudge: "nudge" };

// condById may be a Map or a plain id → condition object (the canvas keeps the latter)
const condOf = (condById, id) => (condById?.get ? condById.get(id) : condById?.[id]);
const roleNoun = (s) => ROLE_NOUN[s?.measure_role || "floor_area"] || "shape";

// "CPT-1 area", "3 RF-1 linears", "2 shapes" — the object of the verb.
export function describeShapes(list, condById = new Map()) {
  const shapes = (list || []).filter(Boolean);
  if (!shapes.length) return "shape";
  const tags = new Set(shapes.map((s) => condOf(condById, s.condition_id)?.finish_tag || ""));
  const nouns = new Set(shapes.map(roleNoun));
  const tag = tags.size === 1 ? [...tags][0] : "";
  const noun = nouns.size === 1 ? [...nouns][0] : "shape";
  if (shapes.length === 1) return `${tag ? `${tag} ` : ""}${noun}`;
  return `${shapes.length} ${tag ? `${tag} ` : ""}${noun}s`;
}

// The canvas's delete toast: "Deleted 2 shapes — 2 CPT-1 areas.", or the count alone when what they are is only the
// count again (tester: "Deleted 7 shapes — 7 shapes."). `dismissed`: every one was a pending suggestion.
export function deletedText(doomed, what, dismissed) {
  const n = (doomed || []).length;
  const count = dismissed ? (n === 1 ? tx("1 suggestion") : `${n} suggestions`) : (n === 1 ? tx("1 shape") : `${n} shapes`);
  if (!what || what === "shape" || what === `${n} shapes`) {
    return dismissed ? tx("Dismissed {{pluralWord}}.", { pluralWord: plural(n, "suggestion") }) : tx("Deleted {{replaceN}}.", { replaceN: plural(n, "shape") });
  }
  return dismissed ? tx("Dismissed {{v1}} — {{what}}.", { v1: count, what }) : tx("Deleted {{v1}} — {{what}}.", { v1: count, what });
}

// The shapes a command acts on, found in the array it is applied to (`before`) or carried by the command itself.
function touched(cmd, before) {
  const byId = new Map((before || []).map((s) => [s.id, s]));
  const pick = (ids) => (ids || []).map((id) => byId.get(id)).filter(Boolean);
  switch (cmd?.type) {
    case "add": case "ruleApply": return cmd.shapes || [];
    case "delete": case "reassign": case "review": case "label": return pick(cmd.ids || (cmd.restore || []).map((r) => r.id));
    case "geom": return pick((cmd.targets || []).map((t) => t.id));
    case "patch": case "wall": case "surround": case "rollcut": return pick([cmd.id, ...((cmd.rows || []).map((r) => r.id))]);
    case "cutout": return pick([cmd.parentId]);
    case "erase": return pick((cmd.targets || []).map((t) => t.id).concat(cmd.deleteIds || []));
    case "derived": return touched((cmd.commands || [])[0], before);
    default: return [];
  }
}

// One history line for a shape command. `toCond` names the reassign target.
export function historyLabel(cmd, before = [], condById = new Map()) {
  if (!cmd?.type) return "change";
  if (cmd.type === "derived") return historyLabel((cmd.commands || [])[0], before, condById);
  const verb = cmd.type === "geom" ? (GEOM_VERB[cmd.editKind] || "edit") : (VERB[cmd.type] || cmd.type);
  const obj = describeShapes(touched(cmd, before), condById);
  if (cmd.type === "reassign" && cmd.condition) {
    const to = condOf(condById, cmd.condition)?.finish_tag;
    if (to) return `${verb} ${obj} to ${to}`;
  }
  return `${verb} ${obj}`;
}

// Non-shape families share the same stack.
export const FAMILY_LABEL = { markup: tx("annotation edit"), approval: tx("approval seal") };
export const entryLabel = (e) => e?.label || FAMILY_LABEL[e?.family] || (e?.kind ? `${VERB[e.kind] || e.kind} shape` : "change");

// ⌘Z / Ctrl+Z, ⇧⌘Z / Ctrl+Shift+Z and Ctrl+Y / ⌘Y. Returns "undo" | "redo" | null.
export function historyKey(e) {
  if (!(e?.metaKey || e?.ctrlKey) || e.altKey) return null;
  const k = String(e.key || "").toLowerCase();
  if (k === "z") return e.shiftKey ? "redo" : "undo";
  if (k === "y" && !e.shiftKey) return "redo";
  return null;
}

// ── condition settings on the undo stack (owner decision 2026-11-21, electrical trade check) ──────────────────────
// A settings edit (multiplier, waste, height, ...) is an entry { family: "condsettings", id, before, after, label, ts }.
// Typing in one box makes many patches: an edit of the same fields of the same condition within `mergeMs` of the last
// one folds into it (its `before` stays the value before the first keystroke), so ⌘Z puts the box back in one step.
export function conditionEditEntry(cond, patch, { ts = Date.now(), label = "" } = {}) {
  if (!cond || !patch) return null;
  const keys = Object.keys(patch).filter((k) => JSON.stringify(cond[k] ?? null) !== JSON.stringify(patch[k] ?? null));
  if (!keys.length) return null;
  const before = Object.fromEntries(keys.map((k) => [k, cond[k] ?? null]));
  const after = Object.fromEntries(keys.map((k) => [k, patch[k] ?? null]));
  const name = label || `${cond.finish_tag || "condition"} ${keys.map((k) => k.replace(/_(ft|in|pct)$/, "").replace(/_/g, " ")).join(", ")}`;
  return { family: "condsettings", id: cond.id, before, after, label: `edit ${name}`, ts };
}
export function foldConditionEdit(undo, entry, { mergeMs = 1500 } = {}) {
  const top = undo[undo.length - 1];
  const same = top && top.family === "condsettings" && top.id === entry.id && entry.ts - top.ts <= mergeMs
    && Object.keys(entry.after).every((k) => k in top.after);
  return same ? [...undo.slice(0, -1), { ...top, after: { ...top.after, ...entry.after }, ts: entry.ts }] : null;
}
export function applyConditionEdit(conditions, entry, dir) {
  const values = dir === "undo" ? entry.before : entry.after;
  return conditions.map((c) => (c.id === entry.id ? { ...c, ...values } : c));
}
