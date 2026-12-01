// Settings › Account & AI "Signed in as" (frontend/src/lib/signedInAs.js): the email is shown once.
import assert from "node:assert/strict";
import { companyRole, signedInAs } from "../frontend/src/lib/signedInAs.js";
assert.equal(signedInAs({ name: "tester@example.test", email: "tester@example.test" }), "tester@example.test");
assert.equal(signedInAs({ name: "", email: "tester@example.test" }), "tester@example.test");
assert.equal(signedInAs({ name: "Pat Roofer", email: "pat@example.test" }), "Pat Roofer · pat@example.test");
assert.equal(signedInAs({ name: "Pat Roofer" }), "Pat Roofer");
assert.equal(signedInAs({}), "—");
// the company role reads as a word, not the platform's value; one the app does not know stays as sent
assert.equal(companyRole("owner"), "Owner");
assert.equal(companyRole("admin"), "Admin");
assert.equal(companyRole("member"), "Member");
assert.equal(companyRole("auditor"), "auditor");
assert.equal(companyRole(""), "—");
console.log("signed in as ok");
