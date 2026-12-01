// A floating card over the sheet must never swallow a takeoff click (HVAC pass 2, 2026-11-21): the double-count warning
// (.qq-card, docked in the canvas float zone) and the "Add Plan Indexer" card (.pf-locked-float) sit over the lower
// middle of the sheet. Five Count clicks that landed on the opened card did nothing at all: no marker, no message, and
// the counts came out short. The card's body now lets a click through to the sheet; only its own controls take clicks.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const css = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");
const rules = (text) => [...text.replace(/\/\*[\s\S]*?\*\//g, "").matchAll(/([^{}]+)\{([^{}]*)\}/g)].map((m) => ({ sel: m[1].trim(), body: m[2] }));
const throughCard = (text, card) => rules(text).some((r) => r.sel.split(",").some((s) => s.trim() === card) && /pointer-events:\s*none/.test(r.body));
const controlsTakeClicks = (text, card) => rules(text).some((r) => r.sel.includes(`${card} :is(`) && /button/.test(r.sel) && /pointer-events:\s*auto/.test(r.body));

for (const [file, card] of [["styles/quantityQa.css", ".qq-card.is-docked"], ["components/paidFeatureLocked.css", ".pf-locked-float"]]) {
  const text = css(file);
  assert.ok(throughCard(text, card), `${card}: the card body must pass clicks to the sheet (pointer-events: none)`);
  assert.ok(controlsTakeClicks(text, card), `${card}: its buttons, inputs and links must still take clicks`);
}
// While a takeoff tool is armed the card fades so the sheet under it can be seen (coordinator 2026-11-21), and comes back to
// full strength when the pointer is on one of its controls. The canvas marks the armed state on its root.
const fades = (text, card) => rules(text).some((r) => r.sel.includes("[data-placing]") && r.sel.includes(card) && /opacity:\s*0?\.4/.test(r.body));
const full = (text, card) => rules(text).some((r) => r.sel.includes("[data-placing]") && r.sel.includes(card) && /:hover/.test(r.sel) && /opacity:\s*1/.test(r.body));
for (const [file, card] of [["styles/quantityQa.css", ".qq-card.is-docked"], ["components/paidFeatureLocked.css", ".pf-locked-float"]]) {
  const text = css(file);
  assert.ok(fades(text, card), `${card}: fades to about 40% while [data-placing]`);
  assert.ok(full(text, card), `${card}: full opacity while a control is hovered`);
}
assert.ok(/data-placing=\{tool !== "select"/.test(readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "latin1")), "the canvas root carries data-placing while a tool other than Select is armed");
console.log("test_cards_pass_clicks_to_the_sheet: ok");
