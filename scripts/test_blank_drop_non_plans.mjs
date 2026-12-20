// Retest G1: a .txt dropped alone on the blank canvas made a project "Notes.txt" with a blank canvas and no message, and
// a zip holding only a .txt left an empty project named after the zip. Files that are not plans never make (or name) a
// project, and the blank canvas says what to drop; an upload that stored nothing removes the project it made.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { PLAN_FILE, sortBlankDrop, startWithPlans } from "../frontend/src/lib/projectStart.js";

const file = (name) => ({ name });
const names = (l) => l.map((f) => f.name);

for (const n of ["A-101.pdf", "set.ZIP", "plan.dxf", "plan.dwg", "photo.jpg", "scan.jpeg", "scan.png"]) assert.ok(PLAN_FILE.test(n), n);
for (const n of ["Notes.txt", "spec.docx", "readme.md", "prices.csv"]) assert.ok(!PLAN_FILE.test(n), n);

const sorted = sortBlankDrop([file("Notes.txt"), file("A-101.pdf"), file("Fictional prices.csv"), file("spec.docx")]);
assert.deepEqual([names(sorted.plans), names(sorted.prices), names(sorted.others)],
  [["A-101.pdf"], ["Fictional prices.csv"], ["Notes.txt", "spec.docx"]]);

function fakeApi(uploadAnswer) {
  const calls = [];
  return {
    calls,
    createProject: async (b) => { calls.push(["create", b.name]); return { id: "p-new", name: b.name }; },
    uploadDocuments: async (id, files) => { calls.push(["upload", names(files)]); return uploadAnswer; },
    renameProject: async (id, name) => { calls.push(["rename", name]); return { id, name }; },
    deleteProject: async (id) => { calls.push(["delete", id]); },
  };
}

{ // a .txt alone: nothing is made
  const api = fakeApi({ added: 1 });
  await assert.rejects(startWithPlans(api, [file("Notes.txt")]), /no files/);
  assert.deepEqual(api.calls, []);
}
{ // a zip holding only a .txt: the server stores nothing, the project goes again and is never renamed "Real"
  const api = fakeApi({ added: 0, skipped: [{ name: "Real.zip", reason: "the zip holds no plan files (PDF, DXF, PNG or JPG)" }] });
  await assert.rejects(startWithPlans(api, [file("Real.zip")]), (e) => e.nothingStored === true && /Real\.zip: the zip holds no plan files/.test(e.message));
  assert.deepEqual(api.calls.map((c) => c[0]), ["create", "upload", "delete"]);
}
{ // a plan with a .txt: only the plan goes up, the project takes the plan's name
  const api = fakeApi({ added: 1, skipped: [] });
  const p = await startWithPlans(api, [file("Notes.txt"), file("A-101 Finish Plan.pdf")]);
  assert.equal(p.name, "A-101 Finish Plan");
  assert.deepEqual(api.calls.find((c) => c[0] === "upload")[1], ["A-101 Finish Plan.pdf"]);
  assert.ok(!api.calls.some((c) => c[0] === "delete"));
}

// the blank canvas says what to drop, and says what it left out
const blank = readFileSync(new URL("../frontend/src/components/CanvasState.jsx", import.meta.url), "utf8");
assert.match(blank, /setOthers\(plans\.length \? \[\] : rest\);/);
assert.match(blank, /data-testid="canvas-drop-others"/);
assert.match(blank, /tx\("\{\{names\}\} isn't a plan file\. Drop plans to start a project: PDFs, a planset \.zip, DXF or images\."/);
assert.match(blank, /tx\("Left out: \{\{names\}\}\. Only plans \(PDF, a planset \.zip, DXF or images\) start a project\."/);
console.log("blank drop non-plans: ok");
