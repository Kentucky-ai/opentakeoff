// takeoff_summary and export_report page compact shapes. A deduct with cuts_shape_id
// was already netted into its parent (the canvas rule in totals.js shapeFloorDelta);
// counting it again double-subtracts. Standalone deducts still subtract. A stale
// parent id follows the same canvas rule: truthy cuts_shape_id contributes 0.
import { test } from "node:test";
import assert from "node:assert/strict";
import { connect, fakeApp } from "./helpers.mjs";

const shapes = [
  { id: "room-a", sheet_id: "plan.pdf", condition_id: "c1", measure_role: "floor_area",
    computed: { area_sf: 100 }, origin: { reviewed: true } },
  { id: "room-b", sheet_id: "plan.pdf", condition_id: "c1", measure_role: "floor_area",
    computed: { area_sf: 50 }, origin: { reviewed: true } },
  { id: "hole", sheet_id: "plan.pdf", condition_id: "c1", measure_role: "deduct",
    cuts_shape_id: "room-b", computed: { area_sf: 10 }, origin: { reviewed: true } },
  { id: "gap", sheet_id: "plan.pdf", condition_id: "c1", measure_role: "deduct",
    computed: { area_sf: 4 }, origin: { reviewed: true } },
  { id: "stale", sheet_id: "plan.pdf", condition_id: "c1", measure_role: "deduct",
    cuts_shape_id: "missing-parent", computed: { area_sf: 7 }, origin: { reviewed: true } },
  { id: "pencil-hole", sheet_id: "plan.pdf", condition_id: "c1", measure_role: "deduct",
    cuts_shape_id: "room-a", computed: { area_sf: 3 }, origin: { reviewed: false } },
  { id: "vct", sheet_id: "plan.pdf", condition_id: "c2", measure_role: "floor_area",
    computed: { area_sf: 40 }, origin: { reviewed: true } },
];

const doc = {
  schema: "spline.takeoff_canvas.v1", project_id: "p1", rev: 1,
  sheets: [{ sheet_id: "plan.pdf", units_per_px: 0.1 }],
  conditions: [
    { id: "c1", finish_tag: "CPT-1", measure_kind: "area", multiplier: 2 },
    { id: "c2", finish_tag: "VCT-1", measure_kind: "area", multiplier: 1 },
  ],
  shapes,
};

const setup = () => {
  const app = fakeApp({ answers: {
    get_annotations: (a) => ({ is_error: false, json: a.compact_shapes
      ? { shapes: shapes.slice(a.offset || 0, (a.offset || 0) + (a.limit || 100)) }
      : a.summary ? { ...doc, shapes: undefined, project_name: "Fictional rooms" } : doc }),
  } });
  return app;
};

test("takeoff_summary and export_report skip reconciled cutouts and keep standalone deducts", async () => {
  const app = setup();
  const m = await connect({ client: app, staged: false });
  const summary = await m.call("takeoff_summary", { project_id: "p1" });
  assert.equal(summary.isError, undefined, summary.text);
  const cpt = summary.data.conditions.find((c) => c.finish_tag === "CPT-1");
  const vct = summary.data.conditions.find((c) => c.finish_tag === "VCT-1");
  // 100 + 50 - 4 standalone = 146; linked 10 and stale 7 add 0; pencil linked 3 stays in pencil as 0
  assert.equal(cpt.accepted, 146);
  assert.equal(cpt.pencil, 0);
  assert.equal(cpt.total, 146);
  assert.equal(cpt.shapes, 6);
  assert.equal(cpt.pencil_shapes, 1);
  assert.equal(vct.accepted, 40);
  assert.equal(summary.data.shapes, 7);

  const report = await m.call("export_report", { project_id: "p1" });
  assert.equal(report.isError, undefined, report.text);
  const rcpt = report.data.conditions.find((c) => c.finish_tag === "CPT-1");
  const rvct = report.data.conditions.find((c) => c.finish_tag === "VCT-1");
  assert.equal(rcpt.total, 146);
  assert.equal(rcpt.multiplier, 2);
  assert.equal(rcpt.total_net, 292);
  assert.equal(rvct.total, 40);
  assert.equal(rvct.total_net, 40);
  const compactCalls = app.calls.filter((c) => c.name === "get_annotations" && c.args?.compact_shapes);
  assert.ok(compactCalls.length >= 1, "totals still page compact shapes");
  assert.equal(compactCalls[0].args.limit, 100);
});
