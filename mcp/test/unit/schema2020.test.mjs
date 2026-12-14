// Every tool schema tools/list serves must be a valid JSON Schema draft 2020-12 document. Claude clients drop a tool
// whose schema is not ("schema/properties/calibrate/properties/p1/items must be object,boolean" took set_scale away;
// stitch_sheets' align.anchor and view_sheet's marks.question went the same way): a draft-07 tuple `"items": [...]`.
import { test } from "node:test";
import assert from "node:assert/strict";
import Ajv2020 from "ajv/dist/2020.js";
import { connect, fakeApp } from "./helpers.mjs";

const ajv = new Ajv2020({ strict: false, validateSchema: true });

const invalid = (tools) => tools.flatMap((t) => {
  if (ajv.validateSchema(t.inputSchema)) return [];
  return [`${t.name}: ${ajv.errorsText(ajv.errors)}`];
});

test("the tuple schemas the client refused are invalid as served before the fix", () => {
  const p1 = { type: "object", properties: { p1: { type: "array", items: [{ type: "number" }, { type: "number" }] } } };
  assert.equal(ajv.validateSchema(p1), false);
});

for (const [label, env] of [["with the open-source tools", {}], ["without", { OPENTAKEOFF_LEGACY_TOOLS: "0" }]]) {
  test(`every listed tool schema validates against draft 2020-12 (${label})`, async () => {
    const m = await connect({ client: fakeApp(), staged: false, env });
    const { tools } = await m.client.listTools();
    assert.ok(tools.length > 50, `only ${tools.length} tools listed`);
    assert.deepEqual(invalid(tools), []);
    if (label !== "without") {
      for (const name of ["set_scale", "stitch_sheets", "view_sheet"]) assert.ok(tools.some((t) => t.name === name), `${name} missing`);
      const byName = Object.fromEntries(tools.map((t) => [t.name, t.inputSchema]));
      const p1 = byName.set_scale.properties.calibrate.properties.p1;
      assert.deepEqual([p1.items, p1.minItems, p1.maxItems], [{ type: "number" }, 2, 2]);
      assert.ok(!Array.isArray(byName.stitch_sheets.properties.align.properties.anchor.items));
      assert.ok(!Array.isArray(byName.view_sheet.properties.marks.properties.question.items.items));
    }
    await m.close?.();
  });
}
