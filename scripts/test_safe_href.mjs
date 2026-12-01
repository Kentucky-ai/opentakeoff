// lib/safeHref.js: web-sourced links are https only; script and data schemes become plain text.
import assert from "node:assert/strict";
import { safeWebHref } from "../frontend/src/lib/safeHref.js";

assert.equal(safeWebHref("https://example.test/spec.pdf"), "https://example.test/spec.pdf");
for (const bad of ["javascript:alert(1)", "JaVaScRiPt:alert(1)", " javascript:alert(1)", "java\tscript:alert(1)", "data:text/html,<script>1</script>",
  "file:///etc/passwd", "http://example.test/", "//example.test/x", "/relative", "https://", "", null, undefined, 5, "vbscript:x"]) {
  assert.equal(safeWebHref(bad), "", String(bad));
}
console.log("safe href: ok");
