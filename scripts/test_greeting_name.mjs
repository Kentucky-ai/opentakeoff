// The dashboard's first-run greeting must never call the person by the local seat's placeholder name.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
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
t("an account email standing in for the name gives no greeting (live test 2026-12-15)", () => {
  assert.equal(greetingName("pat@example.com"), "");
  assert.equal(greetingName("  dana.whitfield@example.org "), "");
  assert.equal(greetingName("Dana Whitfield"), "Dana", "a named account still greets by first name");
});
t("the Projects page greets with the name the sidebar shows, through greetingName", () => {
  const dash = readFileSync(new URL("../frontend/src/pages/Dashboard.jsx", import.meta.url), "utf8");
  assert.match(dash, /const first = greetingName\(sidebarPerson\(user, account\)\.name\);/);
});
console.log(`${pass} passed`);
