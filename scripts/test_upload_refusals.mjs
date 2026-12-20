// Live test 80: a text file renamed .pdf, or a 0-byte file, dropped as plans read "Couldn't import takeoff: that file is
// not valid JSON" and the project was named after it ("Fake"); the same PDF twice was ignored without a word.
// The plans upload's answer is read by lib/uploadRefusals.js: plain words for each refusal, and the first-plans rename
// takes its name only from a file the server accepted.
// Run: node scripts/test_upload_refusals.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { uploadOutcome, namingFile, refusalKind, refusalWords } from "../frontend/src/lib/uploadRefusals.js";
import { isPlansFile, parseTakeoffImport } from "../frontend/src/lib/importTakeoff.js";
import { nameFromFile } from "../frontend/src/lib/projectName.js";
import { refusedWords } from "../frontend/src/lib/projectUpload.mjs";

const fake = { name: "Fake.pdf" }, empty = { name: "empty.pdf" }, good = { name: "A-101 Finish Plan.pdf" };

// a refused text file renamed .pdf (the 422 api.uploadDocuments turns into a skipped row)
{
  const r = { added: 0, skipped: [{ name: "Fake.pdf", reason: "this is not a PDF, or it is damaged", unreadable: true, code: "unreadable_pdf" }] };
  const o = uploadOutcome(r, [fake]);
  assert.equal(o.stored, false);
  assert.equal(o.message, "This file isn't a readable PDF.");
  assert.doesNotMatch(o.message, /JSON/);
  assert.equal(namingFile(o), null, "a refused file never names the project");
  assert.equal(nameFromFile(namingFile(o)), "", "…so the rename has no name to take");
}
// an older answer with no code still reads plainly
assert.equal(refusalKind({ name: "empty.pdf", reason: "damaged", unreadable: true }), "unreadable");
assert.equal(uploadOutcome({ added: 0, skipped: [{ name: "empty.pdf", reason: "x", unreadable: true }] }, [empty]).message, "This file isn't a readable PDF.");

// the same PDF again: said, not silent
{
  const r = { added: 0, skipped: [{ name: "A-101 Finish Plan.pdf", reason: "it is already in this project, so nothing was added", code: "duplicate" }] };
  const o = uploadOutcome(r, [good]);
  assert.equal(o.stored, false);
  assert.equal(o.message, "Already in this project.");
  assert.equal(refusalWords({ reason: "it is already in this project, so nothing was added" }), "Already in this project", "known by its words too");
}

// W12a: the same content under another name says which document already holds it
{
  const row = { name: "Copy of A101.pdf", reason: "it is already in this project, so nothing was added", code: "duplicate", same_as: "A101.pdf" };
  assert.equal(refusalWords(row), "Same file as A101.pdf, already in this project");
  assert.equal(uploadOutcome({ added: 0, skipped: [row] }, [{ name: "Copy of A101.pdf" }]).message, "Same file as A101.pdf, already in this project.");
  // the Documents tab's notice reads the same words (pages/ProjectDetail.jsx uploadMore)
  const detail = readFileSync(new URL("../frontend/src/pages/ProjectDetail.jsx", import.meta.url), "utf8");
  assert.match(detail, /refusalKind\(k\) === "other" \? k\.reason : refusalWords\(k\)/);
}

// a bad file beside a good one: the good one names the project, the bad one is named with its reason
{
  const r = { added: 1, skipped: [{ name: "Fake.pdf", reason: "damaged", code: "unreadable_pdf" }] };
  const o = uploadOutcome(r, [fake, good]);
  assert.equal(o.stored, true);
  assert.deepEqual(o.accepted, [good]);
  assert.equal(namingFile(o), good);
  assert.equal(nameFromFile(namingFile(o)), "A-101 Finish Plan");
  assert.equal(o.message, "Fake.pdf: This file isn't a readable PDF.");
}
// everything stored: no message, the first plan file names it
{
  const o = uploadOutcome({ added: 2 }, [{ name: "notes.png" }, good]);
  assert.equal(o.stored, true); assert.equal(o.message, ""); assert.equal(namingFile(o), good);
}
// another reason passes through as the server said it
assert.equal(refusalWords({ name: "a.dwg", reason: "export it as DXF or PDF" }), "export it as DXF or PDF");

// New project's notice reads the codes plainly too
assert.equal(refusedWords([{ name: "Fake.pdf", reason: "damaged", code: "unreadable_pdf" }]), "Not stored: Fake.pdf — This file isn't a readable PDF.");
assert.equal(refusedWords([{ name: "A.pdf", reason: "it is already in this project", code: "duplicate" }]), "Not stored: A.pdf — Already in this project.");

// a plans file picked for Import takeoff is plans, never parsed as JSON
assert.ok(isPlansFile(fake) && isPlansFile({ name: "set.ZIP" }) && isPlansFile({ name: "x.dxf" }));
assert.ok(!isPlansFile({ name: "takeoff.json" }));
assert.throws(() => parseTakeoffImport("hello"), /not valid JSON/, "a .json that is not JSON still says so");

// the canvas wires it: the first-plans upload checks what was stored before it renames, and names only from accepted files
const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
const first = canvas.slice(canvas.indexOf("const uploadFirstPlans = async"), canvas.indexOf("const [loadNonce, setLoadNonce]"));
assert.ok(first.indexOf("if (!outcome.stored)") > 0 && first.indexOf("if (!outcome.stored)") < first.indexOf("api.renameProject"),
  "nothing stored returns before the rename");
assert.match(first, /nameFromFile\(namingFile\(outcome\)\)/);
const imp = canvas.slice(canvas.indexOf("async function importTakeoffFile"));
assert.ok(imp.indexOf("isPlansFile(file)") > 0 && imp.indexOf("isPlansFile(file)") < imp.indexOf("parseTakeoffImport("),
  "a plans file is routed before the JSON parse");

console.log("upload refusals: ok");
