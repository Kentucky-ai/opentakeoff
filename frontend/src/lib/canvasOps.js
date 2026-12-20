// Canvas documents remain the rendering interface; the wire carries entity patches.
const lists = { sheets: ["sheet", "sheet_id"], conditions: ["condition", "id"], shapes: ["shape", "id"], markups: ["markup", "id"], approvals: ["approval", "id"] };
const maps = { sheet_levels: ["sheet_level", "level"] };
const owned = new Set(["schema", "project_id", "rev", "base_rev", "agent_correction_permission", "agent_correction_history"]);
// Underscore-prefixed top-level keys are server ledgers the canvas never builds (e.g. `_agent_receipts`, the
// proposal-receipt map). A snapshot carries them, a payload does not, so diffing them would read as "delete the
// ledger" on every unedited open (and wipe idempotency receipts on a real edit).
const serverLedger = (id) => typeof id === "string" && id.startsWith("_");
const copy = (value) => JSON.parse(JSON.stringify(value));
// What a canvas DERIVES is not an edit to shared state (three open canvases, 2026-11-01: 400 change-log rows with
// nobody drawing). Per record kind, the fields an update never carries:
//   shape: gid (a legacy shape's identity is backfilled locally; a new shape is born with one), text_spans /
//     vector_segs_norm (the PDF context a commit captures — sent with the commit, never saved), quantity_status (the
//     server's shared ruler sets it on every save).
//   condition: committed_fp / committed_at (stamped by the server's commit on exactly what it committed).
const DERIVED_FIELDS = { shape: new Set(["gid", "text_spans", "vector_segs_norm", "quantity_status"]),
  condition: new Set(["committed_fp", "committed_at"]) };
// Fields an update carries only alongside a real edit of the same record: a shape's `computed` goes with the outline
// (or height, role …) that moved it, so the server's re-figure matches and the canvas sees no foreign echo — but a
// re-figure on its own is this canvas's derivation (a canvas without a sheet's page size figures `computed: {}`).
const WITH_EDIT = { shape: new Set(["computed"]) };
// What a shape's quantity is figured FROM (lib/shapeMetrics.js): its geometry — one unit, the outline and everything
// that defines the measured figure — plus the record fields the ruler reads. `computed` travels only with an edit of
// one of these. A relabel / note / colour used to send this canvas's copy of the numbers too, so a teammate's move
// that landed first was left holding numbers figured from the old outline (2026-11-01, FIX5).
export const SHAPE_GEOMETRY = ["verts_norm", "verts_norm_holes", "curved"];
export const SHAPE_QTY_INPUTS = ["measure_role", "height_ft", "height_override", "stair", "wall", "drywall_openings", "condition_id", "origin.derived", "origin.openings"];
// What is figured from the geometry and so travels with it, never apart (gid is identity, not derived from it).
export const SHAPE_FOLLOWS_GEOMETRY = ["computed", "quantity_status", "text_spans", "vector_segs_norm"];
const qtyPath = (path) => [...SHAPE_GEOMETRY, ...SHAPE_QTY_INPUTS].some((key) => path === key || path.startsWith(key + ".") || key.startsWith(path + "."));
const CREATE_STRIP = { shape: ["text_spans", "vector_segs_norm"] };
// Kinds whose list position means nothing (sheet records are keyed by sheet id) and that a canvas never removes:
// each canvas lists the sheets IT knows, in the order it learned them.
const UNORDERED = new Set(["sheet"]);
// Only the condition list has an order a person sets (the rail). A canvas's local array of shapes / markups /
// approvals is in whatever order it learned them (a teammate's shape arrives at the end here, sorted by key there):
// re-keying every row whenever the two disagreed moved ~145 shapes per new shape in the drawer's name (2026-11-01).
const ORDERED = new Set(["condition"]);
// Per-person view state that lived in the shared document: who has which tabs open is not the project's business.
const VIEW_SETTINGS = new Set(["session", "sheet_tabs", "sheet_group", "last_group", "split_view"]);   // split_view: the reference pane, per person (phase 5)
// Figured plans (lib/derivedSave.js) travel only with a send, which figures them on purpose.
const DERIVED_SETTINGS = new Set(["roll_plans", "roll_seams", "membrane_plans", "tile_plans"]);
export function sameCanvasValue(a, b) {
  if (a === b) return true;
  if (!a || !b || typeof a !== "object" || typeof b !== "object" || Array.isArray(a) !== Array.isArray(b)) return false;
  const left = Object.keys(a).filter((key) => a[key] !== undefined), right = Object.keys(b).filter((key) => b[key] !== undefined);
  return left.length === right.length && left.every((key) => Object.hasOwn(b, key) && sameCanvasValue(a[key], b[key]));
}
const equal = sameCanvasValue;

function patch(old, value, prefix = "", fields = {}, unset = [], skip = null) {
  for (const key of new Set([...Object.keys(old), ...Object.keys(value)])) {
    const path = prefix ? `${prefix}.${key}` : key;
    if (key === "roll_setup_revision" || key === "last_canvas_put_ts" || path === "origin.agent_correction") continue;
    if (!prefix && skip?.has(key)) continue;
    if (!(key in value)) unset.push(path);
    else if (!equal(old[key], value[key])) {
      if (old[key] && value[key] && typeof old[key] === "object" && typeof value[key] === "object" && !Array.isArray(old[key]) && !Array.isArray(value[key]) && !Object.keys({ ...old[key], ...value[key] }).some((child) => child.includes("."))) patch(old[key], value[key], path, fields, unset);
      else fields[path] = copy(value[key]);
    }
  }
  return { fields, unset };
}

// `derived`: this save is a send (Send to estimate / auto-send) and carries the figured plans.
// `refigured`: shape ids whose numbers a merge re-figured because their outline and another quantity input came from
// two people (annReconcile.mergeServerDoc) — the one re-figure that is shared state, so it goes even on its own.
export function diffAnnotations(base, desired, { derived = false, refigured = null } = {}) {
  const ops = [];
  for (const [field, [kind, idField]] of Object.entries(lists)) {
    const old = new Map((base[field] || []).map((row) => [row[idField], row]));
    const rows = desired[field] || [], next = new Map(rows.map((row) => [row[idField], row]));
    for (const row of rows) {
      const id = row[idField];
      if (!old.has(id)) {
        const fields = copy(row);
        for (const key of CREATE_STRIP[kind] || []) delete fields[key];
        ops.push({ kind, id, op: "create", fields, order_key: `a${String(rows.indexOf(row)).padStart(12, "0")}V` });
      } else {
        const skip = new Set([...(DERIVED_FIELDS[kind] || []), ...(WITH_EDIT[kind] || [])]);
        const { fields, unset: removed } = patch(old.get(id), row, "", {}, [], skip);
        const edits = [...Object.keys(fields), ...removed];
        if (kind === "shape" ? edits.some(qtyPath) || refigured?.has(id) : edits.length) {
          for (const key of WITH_EDIT[kind] || []) {
            if (!equal(old.get(id)[key], row[key])) { if (key in row) fields[key] = copy(row[key]); else removed.push(key); }
          }
        }
        // a sheet's scale origin is stamped by the server when its scale is set; it goes only with the scale
        const unset = kind === "sheet" && !("units_per_px" in fields) && !removed.includes("units_per_px") ? removed.filter((path) => path !== "scale_origin") : removed;
        if (Object.keys(fields).length || unset.length) ops.push({ kind, id, op: "update", fields, ...(unset.length ? { unset } : {}) });
      }
    }
    if (UNORDERED.has(kind)) continue;
    for (const id of old.keys()) if (!next.has(id)) ops.push({ kind, id, op: "delete" });
    const retainedOld = [...old.keys()].filter((id) => next.has(id)), retainedNew = [...next.keys()].filter((id) => old.has(id));
    if (ORDERED.has(kind) && !equal(retainedOld, retainedNew)) rows.forEach((row, index) => ops.push({ kind, id: row[idField], op: "move", order_key: `a${String(index).padStart(12, "0")}V` }));
  }
  for (const [field, [kind, valueField]] of Object.entries(maps)) {
    const old = base[field] || {}, next = desired[field] || {};
    for (const id of new Set([...Object.keys(old), ...Object.keys(next)])) {
      if (!(id in next)) ops.push({ kind, id, op: "delete" });
      else if (!(id in old)) ops.push({ kind, id, op: "create", fields: { [valueField]: copy(next[id]) } });
      else if (!equal(old[id], next[id])) ops.push({ kind, id, op: "update", fields: { [valueField]: copy(next[id]) } });
    }
  }
  for (const id of new Set([...Object.keys(base), ...Object.keys(desired)])) {
    if (owned.has(id) || serverLedger(id) || VIEW_SETTINGS.has(id) || id in lists || id in maps) continue;
    if (DERIVED_SETTINGS.has(id) && !derived) continue;
    if (!(id in desired)) ops.push({ kind: "annotation_setting", id, op: "delete" });
    else if (!(id in base)) ops.push({ kind: "annotation_setting", id, op: "create", fields: { value: copy(desired[id]) } });
    else if (!equal(base[id], desired[id])) {
      const { fields, unset } = patch({ value: base[id] }, { value: desired[id] });
      ops.push({ kind: "annotation_setting", id, op: "update", fields, ...(unset.length ? { unset } : {}) });
    }
  }
  return ops;
}

function compareIds(a, b) {
  const left = Array.from(String(a), (char) => char.codePointAt(0)), right = Array.from(String(b), (char) => char.codePointAt(0));
  for (let index = 0; index < Math.min(left.length, right.length); index++) if (left[index] !== right[index]) return left[index] - right[index];
  return left.length - right.length; // PostgreSQL's C collation orders UTF-8 IDs by code point
}

function assign(data, path, value, remove = false) {
  const parts = path.split(".");
  if (parts.some((key) => ["__proto__", "constructor", "prototype", ""].includes(key))) throw new Error("Invalid server field path");
  for (const key of parts.slice(0, -1)) { if (!data[key] || typeof data[key] !== "object") data[key] = {}; data = data[key]; }
  if (remove) delete data[parts.at(-1)]; else data[parts.at(-1)] = copy(value);
}

export function applyCanvasOps(document, operations, orderKeys = {}) {
  const result = copy(document);
  for (const change of operations) {
    const list = Object.entries(lists).find(([, [kind]]) => kind === change.kind);
    const map = Object.entries(maps).find(([, [kind]]) => kind === change.kind);
    const key = `${change.kind}:${change.id}`;
    if (change.op === "move") { if (list) orderKeys[key] = change.after.order_key; continue; }
    if (change.kind === "annotation_setting") {
      if (change.op === "delete") delete result[change.id];
      else {
        const data = { value: result[change.id] };
        for (const [path, value] of Object.entries(change.after || {})) if (path !== "__unset_fields") assign(data, path, value, change.after?.__unset_fields?.includes(path));
        for (const path of change.after?.__unset_fields || []) assign(data, path, null, true);
        result[change.id] = data.value;
      }
    } else if (list || map) {
      const [field, [, idField]] = list || map;
      const previous = list ? (result[field] || []).find((row) => row[idField] === change.id) : { [idField]: result[field]?.[change.id] };
      const data = change.op === "create" ? {} : copy(previous || {});
      for (const [path, value] of Object.entries(change.after || {})) if (path !== "__unset_fields") assign(data, path, value, change.after?.__unset_fields?.includes(path));
      for (const path of change.after?.__unset_fields || []) assign(data, path, null, true);
      if (list) {
        const rows = (result[field] || []).filter((row) => row[idField] !== change.id);
        if (change.op !== "delete") rows.push(data);
        result[field] = rows;
      } else {
        result[field] ||= {};
        if (change.op === "delete") delete result[field][change.id]; else result[field][change.id] = data[idField];
      }
      if (change.op === "create") orderKeys[key] = change.order_key ?? null;
      if (change.op === "delete") delete orderKeys[key];
    }
  }
  for (const [field, [kind, idField]] of Object.entries(lists)) {
    if (!result[field]) continue;
    result[field].sort((a, b) => {
      const left = orderKeys[`${kind}:${a[idField]}`], right = orderKeys[`${kind}:${b[idField]}`];
      if (left == null && right == null) return compareIds(a[idField], b[idField]);
      if (left == null) return 1; if (right == null) return -1;
      return left < right ? -1 : left > right ? 1 : compareIds(a[idField], b[idField]);
    });
  }
  return result;
}
