// A suite is on only when the server says the company has it on for a trade it bids (owner 2026-10-31: nothing of a
// trade the company did not pick shows, Flooring included; unknown is off).
import assert from "node:assert/strict";
import { isSuiteOn, setSuites } from "../frontend/src/lib/suites.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log("ok  " + name); };

t("unknown (not loaded yet) is off, flooring included", () => assert.equal(isSuiteOn("flooring"), false));
t("a server list without the suite keeps it off", () => { setSuites([]); assert.equal(isSuiteOn("flooring"), false); });
t("a server list with the suite turns it on", () => { setSuites(["flooring"]); assert.equal(isSuiteOn("flooring"), true); });
t("a response without a list (undefined) is unknown: off", () => { setSuites(undefined); assert.equal(isSuiteOn("flooring"), false); });
t("unknown company state cannot enable Drywall or arbitrary suites", () => {
  assert.equal(isSuiteOn("drywall"), false); assert.equal(isSuiteOn("hvac"), false);
});
t("an explicit grant enables Drywall", () => { setSuites(["flooring", "drywall"]); assert.equal(isSuiteOn("drywall"), true); });
t("an unknown suite is off once a list is loaded", () => { setSuites(["flooring"]); assert.equal(isSuiteOn("hvac"), false); });
console.log(`${pass} passed`);
