// A document read the company's model cannot do (it reads text only) says so in plain words with the model picker, never the
// provider's raw error and a futile "Try again" (live test 2026-12-14). Run: node scripts/test_read_errors.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { MODEL_PICKER_PATH, jobNeedsModel, modelPickerPath } from "../frontend/src/lib/readErrors.js";

assert.equal(MODEL_PICKER_PATH, "/library#account-ai");
assert.equal(jobNeedsModel({ state: "error", code: "needs_image_model" }), true);
assert.equal(jobNeedsModel({ state: "error", message: "RuntimeError: x" }), false);
assert.equal(jobNeedsModel({ state: "done", code: "needs_image_model" }), false);
assert.equal(modelPickerPath({ fix_path: "/library#account-ai" }), "/library#account-ai");
assert.equal(modelPickerPath({ fix_path: "https://elsewhere.example/x" }), MODEL_PICKER_PATH, "only an in-app place");
assert.equal(modelPickerPath({}), MODEL_PICKER_PATH);

// the picker route is a real Library section
const nav = readFileSync(new URL("../frontend/src/lib/libraryNav.js", import.meta.url), "utf8");
assert.match(nav, /\{ id: "account-ai", label: tx\("Account & AI"\) \}/);
const docs = readFileSync(new URL("../frontend/src/pages/project/DocsTab.jsx", import.meta.url), "utf8");
const notice = docs.slice(docs.indexOf("jobNeedsModel(job)"), docs.indexOf(": <Notice tone=\"danger\"><b>{tx(\"Reading the documents"));
assert.match(notice, /<Link to=\{modelPickerPath\(job\)\}/, "a working button to the model picker");
assert.doesNotMatch(notice, /Try again/, "no futile Try again");
const detail = readFileSync(new URL("../frontend/src/pages/ProjectDetail.jsx", import.meta.url), "utf8");
assert.match(detail, /e\.detail\?\.code === "needs_image_model"/, "a refused start shows the same notice");
console.log("read errors ok");
