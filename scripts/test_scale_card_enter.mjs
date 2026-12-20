// Enter in Calibrate's "Real length" did nothing whenever the calibration needed a yes first (tester W16; a length that
// disagrees with the printed scale, or a new scale over measured takeoffs): Enter opened the confirm, the confirm put
// focus on its first button (Cancel), and the same key press then clicked it, so the card stayed as it was. Checked in
// a browser: Apply showed the confirm, Enter did not. The card's Enter now consumes the key press (preventDefault) before
// it applies, so the confirm stays open for its own Enter / click; the Viewport card's length box the same.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const src = readFileSync(new URL("../frontend/src/components/ScaleCards.jsx", import.meta.url), "utf8");
const enterHandlers = [...src.matchAll(/onKeyDown=\{\(e\) => \{([^\n]*?)\}\}/g)].map((m) => m[1]).filter((h) => h.includes('"Enter"'));
assert.equal(enterHandlers.length, 2, "Calibrate's and the Viewport card's length boxes");
for (const h of enterHandlers) {
  assert.match(h, /if \(e\.key === "Enter"\) \{ e\.preventDefault\(\);/, `Enter is consumed before it applies: ${h}`);
  assert.ok(h.indexOf("preventDefault") < h.indexOf("onApply"), h);
}
console.log("scale card Enter: ok");
