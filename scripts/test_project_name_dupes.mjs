// Node tests for the duplicate project name ask (frontend/src/lib/projectNameDupes.js): a name another project already
// has (case and spacing aside) is asked about before it is saved, as the Library asks about a duplicate item name
// (confirmDialog: Save anyway / Keep editing); the project's own name, or no other project, asks nothing (P3 polish).
// Run: node scripts/test_project_name_dupes.mjs — exits non-zero on any failure.
import assert from "node:assert/strict";
import i18n from "../frontend/src/i18n/index.js";
import { checkProjectName, duplicateProjectAsk, sameNamedProjects } from "../frontend/src/lib/projectNameDupes.js";

await i18n.changeLanguage("en");
const projects = [{ id: "p1", name: "Harbor Clinic" }, { id: "p2", name: "Maple School  Level 2" }, { id: "p3", name: "" }];

assert.deepEqual(sameNamedProjects("harbor clinic ", projects).map((p) => p.id), ["p1"]);
assert.deepEqual(sameNamedProjects("Maple school level 2", projects).map((p) => p.id), ["p2"]);
assert.deepEqual(sameNamedProjects("Harbor Clinic", projects, "p1"), [], "its own name is no duplicate");
assert.deepEqual(sameNamedProjects("Harbor Clinic 2", projects), []);
assert.deepEqual(sameNamedProjects("", projects), []);

const ask = duplicateProjectAsk("Harbor Clinic");
assert.match(ask.title, /Harbor Clinic/);
assert.equal(ask.confirmLabel, "Save anyway");
assert.equal(ask.cancelLabel, "Keep editing");
assert.equal(duplicateProjectAsk("Harbor Clinic", { create: true }).confirmLabel, "Create anyway");

// checkProjectName: lists active and archived projects, asks only on a duplicate, never blocks a save on its own
let asked = 0;
const list = async (archived) => (archived ? [{ id: "a1", name: "Old Depot" }] : projects);
const yes = async () => { asked++; return true; };
const no = async () => { asked++; return false; };
assert.equal(await checkProjectName("New Job", null, { list, confirm: no }), true);
assert.equal(asked, 0);
assert.equal(await checkProjectName("harbor clinic", null, { list, confirm: no }), false);
assert.equal(await checkProjectName("harbor clinic", null, { list, confirm: yes }), true);
assert.equal(await checkProjectName("old depot", null, { list, confirm: no }), false, "an archived project's name is asked about too");
assert.equal(await checkProjectName("Harbor Clinic", "p1", { list, confirm: no }), true);
// the list could not be read: the save goes ahead without asking
asked = 0;
assert.equal(await checkProjectName("Harbor Clinic", null, { list: async () => { throw new Error("offline"); }, confirm: no }), true);
assert.equal(asked, 0);
console.log("project name duplicates: ok");
