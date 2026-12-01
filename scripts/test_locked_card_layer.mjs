// The floating "Add Plan Indexer" card (components/paidFeatureLocked.css .pf-locked-float) sits in the canvas card slot,
// never above a dialog: at z-index 230 it covered the lower half of the Add condition dialog (canvas dialogs open on an
// .ot-overlay at z-index 60), hiding the Count / Linear choices and the Create button (integration journey 2026-11-20).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const css = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");
const z = (text, selector) => {
  const at = text.indexOf(selector + " {");
  assert.ok(at >= 0, `${selector} not found`);
  const m = /z-index:\s*(\d+)/.exec(text.slice(at, text.indexOf("}", at)));
  assert.ok(m, `${selector} has no z-index`);
  return Number(m[1]);
};
const card = z(css("components/paidFeatureLocked.css"), ".pf-locked-float");
const overlay = z(css("styles/ui.css"), ".ot-overlay");
const dialogs = [...css("components/AddConditionDialog.jsx").matchAll(/className="ot-overlay" style=\{\{ zIndex: (\d+) \}\}/g)].map((m) => Number(m[1]));
assert.ok(dialogs.length, "the Add condition dialog's overlay layer");
assert.ok(card < overlay, `card ${card} under .ot-overlay ${overlay}`);
for (const d of dialogs) assert.ok(card < d, `card ${card} under the canvas dialog overlay ${d}`);
console.log(`test_locked_card_layer: ok (card ${card} < dialogs ${[overlay, ...dialogs].join(", ")})`);
