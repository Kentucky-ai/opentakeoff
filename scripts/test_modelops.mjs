import assert from "node:assert/strict";
import { applyModelOps, changeActors } from "../frontend/src/lib/modelOps.js";
const original = {
  project_id: "p1",
  rev: 1,
  scope_items: [
    { id: "s1", measure: { area_sf: 10, perimeter_lf: 5 } },
    { id: "s2", measure: { area_sf: 20 } },
  ],
  labor_rate_overrides: { labor: 3 },
  audit: { decisions: [] },
};
const order = { "scope_item:s1": "V", "scope_item:s2": "k" };
const ops = [
  {
    kind: "scope_item",
    id: "s1",
    op: "update",
    after: { "measure.area_sf": 12 },
    actor: "Dana",
    seq: 1,
  },
  { kind: "model_setting", id: "rev", op: "update", after: { value: 2 }, actor: "Dana", seq: 2 },
  { kind: "labor_override", id: "labor", op: "update", after: { rate: 4 }, actor: "Dana", seq: 3 },
  {
    kind: "model_audit_decision",
    id: "audit-0",
    op: "create",
    after: { record: { id: "s1", by: "Dana", fields: { area_sf: 12 } } },
  },
];
const result = applyModelOps(original, ops, { ...order });
assert.equal(result.scope_items[0].measure.area_sf, 12);
assert.equal(result.scope_items[0].measure.perimeter_lf, 5);
assert.equal(result.scope_items[1].measure.area_sf, 20);
assert.equal(result.rev, 2);
assert.equal(result.labor_rate_overrides.labor, 4);
assert.equal(result.audit.decisions[0].by, "Dana");
assert.equal(original.scope_items[0].measure.area_sf, 10);
assert.deepEqual(applyModelOps(result, ops, { ...order }), result);
assert.equal(changeActors({}, ops)["scope_item:s1:measure.area_sf"].name, "Dana");
const moved = applyModelOps(
  result,
  [{ kind: "scope_item", id: "s2", op: "move", after: { order_key: "F" } }],
  { ...order },
);
assert.deepEqual(
  moved.scope_items.map((row) => row.id),
  ["s2", "s1"],
);
const removed = applyModelOps(
  result,
  [{ kind: "scope_item", id: "s1", op: "delete", after: null }],
  { ...order },
);
assert.deepEqual(
  removed.scope_items.map((row) => row.id),
  ["s2"],
);
assert.equal(
  applyModelOps(null, [{ kind: "addon", id: "a", op: "create", after: { id: "a" } }]),
  null,
);
const initial = applyModelOps(null, [
  {
    kind: "model_meta",
    id: "root",
    op: "create",
    after: { fields: ["project_id"], lists: { scope_items: "scope_item" } },
  },
  { kind: "model_setting", id: "project_id", op: "create", after: { value: "p1" } },
  { kind: "scope_item", id: "s1", op: "create", after: { id: "s1" }, order_key: "V" },
]);
assert.equal(initial.project_id, "p1");
assert.equal(initial.scope_items[0].id, "s1");
assert.throws(() =>
  applyModelOps(result, [
    { kind: "scope_item", id: "s1", op: "update", after: { "__proto__.polluted": true } },
  ]),
);
assert.equal({}.polluted, undefined);
console.log(
  "Model ops: partial nested fields, maps/audit, immutable replay, dense ordering, deletion and model initialization passed",
);

const nullable = applyModelOps({ addons: [{ id: "late" }, { id: "early" }] }, [], {
  "addon:late": null,
  "addon:early": "V",
});
assert.deepEqual(
  nullable.addons.map((row) => row.id),
  ["early", "late"],
);
const proto = applyModelOps(original, [
  { kind: "labor_override", id: "__proto__", op: "create", after: { rate: 8 } },
]);
assert.equal(Object.getOwnPropertyDescriptor(proto.labor_rate_overrides, "__proto__").value, 8);
assert.equal({}.rate, undefined);

const auditOrder = {
  "model_audit_decision:audit-0": "F",
  "model_audit_decision:audit-1": "V",
  "model_audit_decision:audit-2": "k",
};
const auditDoc = {
  audit: { decisions: [{ name: "first" }, { name: "second" }, { name: "third" }] },
};
const auditDeleted = applyModelOps(
  auditDoc,
  [{ kind: "model_audit_decision", id: "audit-1", op: "delete", after: null }],
  auditOrder,
);
assert.deepEqual(
  auditDeleted.audit.decisions.map((row) => row.name),
  ["first", "third"],
);
const auditPatched = applyModelOps(
  auditDeleted,
  [
    {
      kind: "model_audit_decision",
      id: "audit-2",
      op: "update",
      after: { "record.name": "updated" },
    },
  ],
  auditOrder,
);
assert.deepEqual(
  auditPatched.audit.decisions.map((row) => row.name),
  ["first", "updated"],
);
