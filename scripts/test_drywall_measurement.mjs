import assert from "node:assert/strict";
import { computeShapeMetrics } from "../frontend/src/lib/shapeMetrics.js";
import { drywallMetrics, conditionPatch, SCHEMA } from "../frontend/src/suites/drywall/measurement.js";
import { unionRectangleArea } from "../frontend/src/lib/wallSurface.js";
import { applyShapeCommand } from "../frontend/src/lib/shapeCommands.js";
const spec = { schema_version: SCHEMA, wall_type: "Authored test wall", sides: 2, layers: 2,
  sheet_width_ft: 4, sheet_length_ft: 8, opening_min_sf: 0, insulation_layers: 1, waste_pct: .1 };
const shape = { measure_role: "surface_area", verts_norm: [[0, 0], [1, 0]], height_ft: 8,
  drywall_openings: [{ id: "door", start_ft: 2, width_ft: 3, sill_ft: 0, head_ft: 7 }] };
const actual = drywallMetrics(shape, { w: 20, h: 8 }, 1, 8, spec);
assert.equal(actual.drywall_gross_sf, 160);
assert.equal(actual.drywall_deduction_sf, 21);
assert.equal(actual.area_sf, 139);
assert.equal(actual.drywall_board_sf, 556);
assert.equal(actual.drywall_insulation_sf, 139);
assert.equal(actual.drywall_framing_lf, 20);
assert.equal(actual.drywall_fractional_sheets, 17.375); // waste and job rounding belong to estimating
const overlapping = { ...shape, drywall_openings: [...shape.drywall_openings, { id: "window", start_ft: 3, width_ft: 3, sill_ft: 3, head_ft: 5 }] };
assert.equal(drywallMetrics(overlapping, { w: 20, h: 8 }, 1, 8, spec).area_sf, 137);
assert.equal(drywallMetrics(overlapping, { w: 20, h: 8 }, 1, 8, { ...spec, opening_min_sf: 22 }).area_sf, 160);
assert.equal(unionRectangleArea([[0, 0, 3, 7], [1, 3, 4, 5]]), 23);
assert.throws(() => drywallMetrics(shape, { w: 20, h: 8 }, 1, 0, spec));
assert.throws(() => drywallMetrics(shape, { w: 20, h: 8 }, 1, 8, { ...spec, layers: undefined }));
assert.throws(() => drywallMetrics({ ...shape, drywall_openings: [{ id: "bad", start_ft: 19, width_ft: 3, sill_ft: 0, head_ft: 7 }] }, { w: 20, h: 8 }, 1, 8, spec));
const condition = { trade: "drywall", height_ft: 8, drywall: spec };
assert.deepEqual(computeShapeMetrics(shape, { w: 20, h: 8 }, 1, condition), actual);
assert.deepEqual(computeShapeMetrics(shape, { w: 20, h: 8 }, 1, { height_ft: 8 }), { area_sf: 160, perimeter_lf: 20 });
const row = { key: "company-board", cost_item_ref: "fictional-company-item", qty_formula: "wall_sf * sides * layers / (sheet_width_ft * sheet_length_ft)", waste_pct: 0 };
const patch = conditionPatch(spec, { params: { existing: 1 }, buildup: [row] });
assert.equal(patch.buildup[0].cost_item_ref, row.cost_item_ref);
assert.equal(patch.buildup[0].waste_pct, .1);
assert.equal(patch.params.existing, 1);
assert.equal(patch.parameter_metadata.sheet_width_ft.unit, "ft");
const cited = { ...patch, parameter_metadata: { ...patch.parameter_metadata,
  layers: { ...patch.parameter_metadata.layers, source_refs: [{ sheet_id: "specification.pdf", sha256: "a".repeat(64) }] } } };
assert.deepEqual(conditionPatch(spec, cited).parameter_metadata.layers.source_refs, cited.parameter_metadata.layers.source_refs);
assert.equal(conditionPatch({ ...spec, layers: spec.layers + 1 }, cited).parameter_metadata.layers.source_refs, undefined);
const heightRef = { file: "wall-spec.pdf", page: 2 };
const heightCondition = { ...cited, height_ft: 8, parameter_metadata: { ...cited.parameter_metadata,
  height_ft: { dimension: "length", unit: "ft", origin: "user", source_refs: [heightRef] } } };
assert.deepEqual(conditionPatch(spec, heightCondition, 8).parameter_metadata.height_ft.source_refs, [heightRef]);
const taller = conditionPatch(spec, heightCondition, 10);
assert.equal(taller.height_ft, 10);
assert.equal(taller.parameter_metadata.height_ft.source_refs, undefined);
assert.equal(conditionPatch(spec, { ...heightCondition, params: { ...heightCondition.params, height_ft: 8 } }, 10).params.height_ft, 10);
assert.equal(heightCondition.height_ft, 8);
for (const height of [0, -1, NaN, Infinity, "8", null]) assert.throws(() => conditionPatch(spec, heightCondition, height), /height/);
const original = [{ id: "run", condition_id: "wall", measure_role: "surface_area", computed: { area_sf: 160 } }];
const edited = applyShapeCommand(original, { type: "patch", id: "run", set: { drywall_openings: shape.drywall_openings }, computed: actual });
assert.deepEqual(edited.shapes[0].drywall_openings, shape.drywall_openings);
assert.deepEqual(applyShapeCommand(edited.shapes, edited.inverse).shapes, original);
const ownedRun = { ...shape, id: "owned-run", computed: actual };
for (const verts of [[[1, 0], [0, 0]], [[0, 0], [.5, 0]]]) {
  assert.throws(() => applyShapeCommand([ownedRun], { type: "geom", targets: [{ id: ownedRun.id, verts_norm: verts }] }), /Remove the wall openings/);
  assert.throws(() => applyShapeCommand([ownedRun], { type: "erase", targets: [{ id: ownedRun.id, next: { verts_norm: verts } }] }), /Remove the wall openings/);
}
assert.deepEqual(ownedRun.verts_norm, shape.verts_norm); // Refused edits are pure.
const cleared = applyShapeCommand([ownedRun], { type: "patch", id: ownedRun.id, set: { drywall_openings: [] } });
const reshaped = applyShapeCommand(cleared.shapes, { type: "geom", targets: [{ id: ownedRun.id, verts_norm: [[1, 0], [0, 0]] }] });
assert.deepEqual(applyShapeCommand(reshaped.shapes, reshaped.inverse).shapes, cleared.shapes);
assert.deepEqual(applyShapeCommand(cleared.shapes, cleared.inverse).shapes, [ownedRun]);
assert.deepEqual(applyShapeCommand([ownedRun], { type: "delete", ids: [ownedRun.id] }).shapes, []);
console.log("Authored wall arithmetic, overlapping openings, threshold policy, shared ruler, Flooring compatibility and company row preservation passed.");
