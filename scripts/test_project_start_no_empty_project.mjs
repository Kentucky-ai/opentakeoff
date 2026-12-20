// /projects/start (the sidebar's New project) makes no project until plans are given to it (live test 2026-12-14, T13 /
// T15: each visit saved an empty "New project"). lib/projectStart.js makes the project only for files, names it from
// the plan set only once the files are in, and the page has no create-on-mount.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { startWithPlans } from "../frontend/src/lib/projectStart.js";

const page = readFileSync(new URL("../frontend/src/pages/ProjectStart.jsx", import.meta.url), "utf8");
assert.ok(!/useEffect/.test(page), "nothing runs on mount: visiting the page saves nothing");
assert.ok(!/api\.createProject/.test(page), "the page never makes a project by itself");
assert.match(page, /<BlankCanvas /, "the same blank canvas takes the plans");

function fakeApi({ failUpload = false } = {}) {
  const calls = [];
  return {
    calls,
    createProject: async (b) => { calls.push(["create", b]); return { id: "p-new", name: b.name }; },
    uploadDocuments: async (id, files) => { calls.push(["upload", id, files.map((f) => f.name)]); if (failUpload) throw new Error("This file isn't a readable PDF"); return {}; },
    renameProject: async (id, name) => { calls.push(["rename", id, name]); return { id, name }; },
  };
}
const file = (name) => ({ name });

{ // plans given: made, uploaded, then named from the plan set
  const api = fakeApi();
  const p = await startWithPlans(api, [file("A-101 Finish Plan.pdf")]);
  assert.deepEqual(api.calls.map((c) => c[0]), ["create", "upload", "rename"]);
  assert.equal(api.calls[0][1].blank_start, true);
  assert.equal(p.name, "A-101 Finish Plan");
}
{ // nothing given: nothing made
  const api = fakeApi();
  await assert.rejects(startWithPlans(api, []));
  assert.equal(api.calls.length, 0);
}
{ // a rejected file never names the project
  const api = fakeApi({ failUpload: true });
  await assert.rejects(startWithPlans(api, [file("Fake.pdf")]), (e) => e.projectId === "p-new");
  assert.ok(!api.calls.some((c) => c[0] === "rename"));
}
console.log("project start: no project until plans are given; named only from accepted files");
