// Every listed tool schema must be one the Anthropic API accepts: a tuple array ("items": [...]) makes Claude drop the
// whole tool, which took set_scale, measure_* and place_count away from the agent in the 2026-12-02 demo.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { connect, fakeApp } from "./helpers.mjs";
import { apiSafeSchema } from "../../app/schemafix.js";

const tuples = (n, path = "", out = []) => {
  if (Array.isArray(n)) n.forEach((v, i) => tuples(v, `${path}[${i}]`, out));
  else if (n && typeof n === "object") {
    if (Array.isArray(n.items)) out.push(path || "(root)");
    if ("additionalItems" in n) out.push(`${path}.additionalItems`);
    for (const [k, v] of Object.entries(n)) tuples(v, `${path}.${k}`, out);
  }
  return out;
};

// what the Anthropic API needs of every array (Michael's review 2026-12-03: "every nested items a {type} schema"): one
// items schema that names its type (or anyOf/$ref/enum), never a tuple list, never additionalItems
const untyped = (n, path = "", out = []) => {
  if (Array.isArray(n)) n.forEach((v, i) => untyped(v, `${path}[${i}]`, out));
  else if (n && typeof n === "object") {
    if (n.type === "array" || "items" in n) {
      const it = n.items;
      if (!it || Array.isArray(it) || typeof it !== "object" || !(it.type || it.anyOf || it.oneOf || it.$ref || it.enum))
        out.push(`${path || "(root)"}.items`);
    }
    for (const [k, v] of Object.entries(n)) untyped(v, `${path}.${k}`, out);
  }
  return out;
};

test("a point pair becomes numbers, two of them", () => {
  const p = { type: "array", items: [{ type: "number" }, { type: "number" }], additionalItems: false, minItems: 2, maxItems: 2 };
  assert.deepEqual(apiSafeSchema(p), { type: "array", items: { type: "number" }, minItems: 2, maxItems: 2 });
  assert.deepEqual(apiSafeSchema({ type: "array", items: [{ type: "number" }, { type: "number" }, { type: "number" }] }),
    { type: "array", items: { type: "number" }, minItems: 3, maxItems: 3 });
  const mixed = apiSafeSchema({ type: "array", items: [{ type: "string" }, { type: "number" }] });
  assert.deepEqual(mixed.items, { anyOf: [{ type: "string" }, { type: "number" }] });
  const nested = apiSafeSchema({ type: "object", properties: { pts: { type: "array", items: p } } });
  assert.deepEqual(nested.properties.pts.items.items, { type: "number" });
  assert.deepEqual(apiSafeSchema({ type: "array", items: { type: "string" } }), { type: "array", items: { type: "string" } });
});

for (const [label, env] of [["with the open-source tools", {}], ["without", { OPENTAKEOFF_LEGACY_TOOLS: "0" }]]) {
  test(`tools/list has no tuple arrays (${label})`, async () => {
    const m = await connect({ client: fakeApp(), staged: false, env });
    const { tools } = await m.client.listTools();
    const bad = tools.flatMap((t) => tuples(t.inputSchema).map((p) => `${t.name}${p}`));
    assert.deepEqual(bad, []);
    assert.deepEqual(tools.flatMap((t) => untyped(t.inputSchema).map((p) => `${t.name}${p}`)), []);
    for (const name of ["set_scale", "measure_polygon", "place_count", "view_sheet"]) {
      if (tools.some((t) => t.name === name)) continue;
      if (label === "without") continue;
      assert.fail(`${name} missing from tools/list`);
    }
    await m.close?.();
  });
}

test("every open-source tool schema, as served, names each array's item type", () => {
  // app/os_tools.json pins the open-source server's own schemas (tuples and all): each must come out API-safe
  const os = JSON.parse(readFileSync(new URL("../../app/os_tools.json", import.meta.url), "utf8")).tools;
  const bad = os.flatMap((t) => untyped(apiSafeSchema(t.inputSchema || {})).map((p) => `${t.name}${p}`));
  assert.deepEqual(bad, []);
  const raw = os.filter((t) => untyped(t.inputSchema || {}).length).map((t) => t.name);
  assert.ok(raw.includes("set_scale") && raw.includes("revise_proposal"), "the pinned tuples are still there to fix");
});
