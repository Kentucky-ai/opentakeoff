import assert from "node:assert/strict";
import { isPhoneWidth, panelOpen } from "../frontend/src/lib/phonePanel.js";

assert.ok(isPhoneWidth(390) && isPhoneWidth(600) && !isPhoneWidth(601) && !isPhoneWidth(1600) && !isPhoneWidth(0));
// a desktop that left the panel open: a phone still starts with the sheet showing
assert.equal(panelOpen({ phone: true, phoneOpen: false, collapsed: false }), false);
assert.equal(panelOpen({ phone: false, phoneOpen: false, collapsed: false }), true);
console.log("phone panel: ok");
