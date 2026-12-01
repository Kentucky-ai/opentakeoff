// The dashboard's first-run greeting must never call the person by the local seat's placeholder name.
import assert from "node:assert/strict";
import { greetingName } from "../frontend/src/lib/greetingName.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log("ok  " + name); };

t("the local seat's placeholder name gives no greeting", () => {
  assert.equal(greetingName("Local estimator"), "");
  assert.equal(greetingName("  local   Estimator "), "");
  assert.equal(greetingName(""), "");
  assert.equal(greetingName(undefined), "");
});
t("a real name greets with the first name", () => {
  assert.equal(greetingName("Dana Whitfield"), "Dana");
  assert.equal(greetingName("  Sam  "), "Sam");
});
console.log(`${pass} passed`);
