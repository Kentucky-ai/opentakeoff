// The Inbox's Auto-import cell and the "mailbox connected" line tell the truth while job-mail ingestion is not added.
import assert from "node:assert/strict";
import { autoImportCell, connectedNotice } from "../frontend/src/lib/mailAutoImport.js";

// added (or the account answer has not arrived yet): the setting speaks
assert.deepEqual(autoImportCell("on", { loaded: true, added: true }), { value: "On", tone: "accent", note: "invites become projects" });
assert.equal(autoImportCell("off", { loaded: true, added: true }).value, "Off");
assert.equal(autoImportCell("actions_off", { loaded: true, added: true }).value, "Inbox actions off");
assert.equal(autoImportCell("on", { loaded: false, added: false }).value, "On");
assert.equal(autoImportCell(null, {}).value, "—");
// not added: never "On", whatever the stored setting says
for (const auto of ["on", "off", "actions_off", null]) {
  const cell = autoImportCell(auto, { loaded: true, added: false });
  assert.equal(cell.value, "Off");
  assert.equal(cell.tone, "muted");
}
// the connected line
assert.match(connectedNotice({ loaded: true, added: true }), /coming into the Inbox now/);
assert.doesNotMatch(connectedNotice({ loaded: true, added: false }), /coming into the Inbox now/);
assert.match(connectedNotice({ loaded: true, added: false }), /label or folder/);
console.log("ok mail auto-import cell");
