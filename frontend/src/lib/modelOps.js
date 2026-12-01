// Project the committed entity stream onto the worksheet's existing document shape.
import { sameCanvasValue } from "./canvasOps.js";
import { initialKeys } from "./fracIndex.js";

export const modelLists = {
  spec_lines: ["spec_line", "id"],
  finish_schedule: ["schedule_row", "id"],
  buildings: ["building", "id"],
  rooms: ["room", "id"],
  unit_types: ["unit_type", "id"],
  scope_items: ["scope_item", "id"],
  products: ["product", "id"],
  assemblies: ["assembly", "id"],
  standards: ["standard", "id"],
  risks: ["risk", "id"],
  flags: ["flag", "id"],
  rfis: ["rfi", "id"],
  questions: ["question", "id"],
  compliance: ["compliance", "id"],
  estimate_lines: ["estimate_line", "id"],
  scratch: ["scratch", "id"],
  addons: ["addon", "id"],
  alternates: ["alternate", "id"],
};
export const modelMaps = {
  labor_rate_overrides: ["labor_override", "rate"],
  finish_price_overrides: ["finish_price_override", "price"],
  issue_desk: ["issue", null],
};
const clone = (value) => JSON.parse(JSON.stringify(value));
function patch(data, after) {
  for (const [path, value] of Object.entries(after || {})) {
    if (path === "__unset_fields") continue;
    const keys = path.split(".");
    if (keys.some((key) => ["__proto__", "constructor", "prototype", ""].includes(key)))
      throw new Error("Invalid worksheet field path");
    let target = data;
    for (const key of keys.slice(0, -1)) {
      if (!target[key] || typeof target[key] !== "object") target[key] = {};
      target = target[key];
    }
    if (after.__unset_fields?.includes(path)) delete target[keys.at(-1)];
    else target[keys.at(-1)] = clone(value);
  }
  return data;
}
function compareIds(a, b) {
  const left = [...String(a)].map((char) => char.codePointAt(0)),
    right = [...String(b)].map((char) => char.codePointAt(0));
  for (let i = 0; i < Math.min(left.length, right.length); i++)
    if (left[i] !== right[i]) return left[i] - right[i];
  return left.length - right.length;
}

export function applyModelOps(document, operations, orderKeys = {}) {
  if (document == null && !operations.some((op) => op.kind === "model_meta" && op.op === "create"))
    return null;
  const result = clone(document || {});
  const auditIds = Object.keys(orderKeys)
    .filter((key) => key.startsWith("model_audit_decision:"))
    .sort((a, b) => {
      const left = orderKeys[a],
        right = orderKeys[b];
      return left < right ? -1 : left > right ? 1 : compareIds(a, b);
    })
    .map((key) => key.slice("model_audit_decision:".length));
  const auditRows = new Map(
    (result.audit?.decisions || []).map((record, index) => [
      auditIds[index] || `audit-${index}`,
      record,
    ]),
  );
  // Anonymous legacy lists remain settings until the metadata declares entities.
  const meta = operations.filter((op) => op.kind === "model_meta").at(-1)?.after;
  for (const field of Object.keys(meta?.lists || {})) result[field] ||= [];
  for (const field of Object.keys(meta?.maps || {})) result[field] ||= {};
  for (const change of operations) {
    const list = Object.entries(modelLists).find(([, [kind]]) => kind === change.kind),
      map = Object.entries(modelMaps).find(([, [kind]]) => kind === change.kind);
    if (change.kind === "model_meta" && change.op === "delete") return null;
    if (change.op === "move") {
      if (list) orderKeys[`${change.kind}:${change.id}`] = change.after.order_key;
      continue;
    }
    if (change.kind === "model_setting") {
      if (change.op === "delete") {
        if (!meta?.lists?.[change.id]) delete result[change.id];
      } else {
        const data = patch({ value: result[change.id] }, change.after);
        if (change.id === "audit")
          data.value = { ...data.value, decisions: result.audit?.decisions || [] };
        result[change.id] = data.value;
      }
    } else if (change.kind === "model_audit_decision") {
      if (!/^audit-[0-9]+$/.test(change.id)) throw new Error("Invalid audit row");
      if (change.op === "delete") {
        auditRows.delete(change.id);
        delete orderKeys[`model_audit_decision:${change.id}`];
      } else {
        auditRows.set(change.id, patch({ record: auditRows.get(change.id) }, change.after).record);
        if (change.op === "create")
          orderKeys[`model_audit_decision:${change.id}`] = change.order_key ?? null;
      }
    } else if (list || map) {
      const [field, [, idField]] = list || map;
      const previous = list
        ? (result[field] || []).find((row) => row[idField] === change.id)
        : idField == null
          ? result[field]?.[change.id]
          : { [idField]: result[field]?.[change.id] };
      const data = patch(change.op === "create" ? {} : clone(previous || {}), change.after);
      if (list) {
        result[field] = (result[field] || []).filter((row) => row[idField] !== change.id);
        if (change.op !== "delete") result[field].push(data);
      } else {
        result[field] ||= {};
        if (change.op === "delete") delete result[field][change.id];
        else
          Object.defineProperty(result[field], change.id, {
            value: idField == null ? data : data[idField],
            enumerable: true,
            writable: true,
            configurable: true,
          });
      }
      if (change.op === "create")
        orderKeys[`${change.kind}:${change.id}`] = change.order_key ?? null;
      if (change.op === "delete") delete orderKeys[`${change.kind}:${change.id}`];
    }
  }
  for (const [field, [kind, idField]] of Object.entries(modelLists)) {
    if (
      !Array.isArray(result[field]) ||
      !result[field].every((row) => typeof row[idField] === "string" && row[idField])
    )
      continue;
    // Supply dense local keys only for older snapshots without order metadata.
    const fallback = initialKeys(result[field], idField);
    result[field].sort((a, b) => {
      const aKey = `${kind}:${a[idField]}`,
        bKey = `${kind}:${b[idField]}`;
      const left = Object.hasOwn(orderKeys, aKey) ? orderKeys[aKey] : fallback[a[idField]],
        right = Object.hasOwn(orderKeys, bKey) ? orderKeys[bKey] : fallback[b[idField]];
      if (left == null && right == null) return compareIds(a[idField], b[idField]);
      if (left == null) return 1;
      if (right == null) return -1;
      return left < right ? -1 : left > right ? 1 : compareIds(a[idField], b[idField]);
    });
  }
  if (result.audit)
    result.audit.decisions = [...auditRows]
      .sort(([a], [b]) => {
        const left = orderKeys[`model_audit_decision:${a}`],
          right = orderKeys[`model_audit_decision:${b}`];
        if (left == null && right == null) return compareIds(a, b);
        if (left == null) return 1;
        if (right == null) return -1;
        return left < right ? -1 : left > right ? 1 : compareIds(a, b);
      })
      .map(([, record]) => record);
  return result;
}

export function changeActors(previous, operations) {
  const actors = { ...previous };
  for (const op of operations) {
    for (const field of Object.keys(op.after || {}))
      if (!field.startsWith("__"))
        actors[`${op.kind}:${op.id}:${field}`] = { name: op.actor, seq: op.seq };
  }
  return actors;
}
export { sameCanvasValue };

export function applyProjectOps(project, operations) {
  const wrapped = { record: clone(project) };
  for (const op of operations)
    if (op.kind === "project_meta" && op.id === "root" && op.op !== "delete")
      patch(wrapped, op.after);
  return wrapped.record;
}
