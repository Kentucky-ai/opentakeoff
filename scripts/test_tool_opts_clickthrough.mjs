// The armed tool's settings card (.cv-tool-opts) floats over the top of the plan. Its background must pass clicks
// through to the sheet and only its controls take them (trade check 2026-11-21: two wall corners clicked under the
// card were swallowed and the traced wall closed with 3 of its 5 vertices).
import fs from "node:fs";
import assert from "node:assert/strict";
const css = fs.readFileSync(new URL("../frontend/src/styles/canvas.css", import.meta.url), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
const rules = [...css.matchAll(/([^{}]+)\{([^}]*)\}/g)].map((m) => ({ sel: m[1].trim(), body: m[2] }));
const card = rules.filter((r) => r.sel.split(",").some((s) => s.trim() === ".cv-tool-opts"));
assert(card.some((r) => /pointer-events:\s*none/.test(r.body)), ".cv-tool-opts passes clicks through to the sheet");
const controls = rules.find((r) => r.sel.startsWith(".cv-tool-opts :is(") && /pointer-events:\s*auto/.test(r.body));
assert(controls, "the card's controls take clicks");
for (const el of ["button", "select", "input"]) assert(controls.sel.includes(el), `${el} stays clickable`);
console.log("tool settings card click-through: ok");
