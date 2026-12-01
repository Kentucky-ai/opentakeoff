// lib/proposalBuilder.js — the proposal section builder's client half (audit #74). The sections and detail levels
// must be the server's (backend/proposal_export.py SECTIONS / DETAIL_LEVELS) in the same order, or a toggle would
// switch a section the server does not know.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { DETAIL_LEVELS, PROPOSAL_SECTIONS, asAdvanced, defaultLayout, layoutOf, withDetail, withSection } from "../frontend/src/lib/proposalBuilder.js";

const py = readFileSync(new URL("../backend/proposal_export.py", import.meta.url), "utf8");
const block = py.slice(py.indexOf("SECTIONS = ("), py.indexOf("DEFAULT_LAYOUT"));
const server = [...block.matchAll(/\("([a-z_]+)", "([^"]+)", (True|False)\)/g)].map((m) => ({ key: m[1], label: m[2], fixed: m[3] === "True" }));
assert.ok(server.length >= 10, "server sections parsed");
assert.deepEqual(PROPOSAL_SECTIONS.map((s) => [s.key, s.label, !!s.fixed]), server.map((s) => [s.key, s.label, s.fixed]));
const levels = py.slice(py.indexOf("DETAIL_LEVELS = {"), py.indexOf("SECTIONS = ("));
assert.deepEqual(Object.keys(DETAIL_LEVELS), [...levels.matchAll(/"([a-z_]+)": "/g)].map((m) => m[1]));

// defaults: builder, itemized, every section on
const d = defaultLayout();
assert.equal(d.mode, "builder");
assert.equal(d.detail, "itemized");
assert.ok(Object.values(d.sections).every(Boolean));

// a raw template (no layout, its own body) is advanced: the builder steps aside
assert.equal(layoutOf({ body: "# x" }), null);
assert.equal(layoutOf({ body: "# x", layout: { mode: "advanced" } }), null);
assert.deepEqual(layoutOf({}), d);

// toggles; the price is never optional; unknown keys are dropped
let t = withSection({ layout: d }, "terms", false);
assert.equal(layoutOf(t).sections.terms, false);
assert.equal(withSection(t, "price", false), t);
assert.equal(layoutOf({ layout: { sections: { price: false, bogus: true } } }).sections.price, true);
assert.equal("bogus" in layoutOf({ layout: { sections: { bogus: true } } }).sections, false);
t = withDetail(t, "lump_sum");
assert.equal(layoutOf(t).detail, "lump_sum");
assert.equal(withDetail(t, "nope"), t);

// Edit as code keeps the toggles it had and hands the body over
const adv = asAdvanced(t, "# body");
assert.equal(adv.body, "# body");
assert.equal(adv.layout.mode, "advanced");
assert.equal(layoutOf(adv), null);

console.log("proposal builder: ok");
