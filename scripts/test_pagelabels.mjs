// lib/pageLabels.js — a title-block sheet number belongs to the FILE it was read from.
//
// The bug this guards (found recording the public demos, 2026-09-28): open AF101, switch the
// canvas to A1-101, and the A1-101 tab and the 3D header read "AF101". The canvas kept ONE
// { page: label } map; on a file switch it dropped every entry except the lead page's, assuming
// that entry had already been re-read for the new file. The read is async, so what survived was
// AF101's page 1 — and A1-101's title block yields no number, so nothing ever replaced it.
import assert from "node:assert/strict";
import fs from "node:fs";
import { labelsOf, withPageLabel, withScannedLabels } from "../frontend/src/lib/pageLabels.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log(`  ok  ${name}`); };

const AF = "AF101 First Floor Finish Plan.pdf", A1 = "A1-101 Floor Plans and Finish Plans.pdf";

// The canvas effect's writes, in the order they happen on a file switch (TakeoffCanvas's render
// effect): the rendered page's read resolves LATER than the synchronous "new file" branch.
function switchTo(state, file, { leadPage = 1, leadLabel = null, scan = {} } = {}) {
  state = withScannedLabels(state, file, scan);          // (whole-file scan, pages other than the lead)
  return withPageLabel(state, file, leadPage, leadLabel); // (the lead page's own read, async)
}

t("switching AF101 → A1-101 (no number in its title block) does not carry AF101 over", () => {
  let s = switchTo({}, AF, { leadLabel: "AF101" });
  assert.equal(labelsOf(s, AF)[1], "AF101");
  s = switchTo(s, A1, { leadLabel: null });
  assert.equal(labelsOf(s, A1)[1], undefined, "A1-101's page 1 must not read AF101");
});

t("the old page-keyed map DID carry it over (the reducer as it was, for the record)", () => {
  // TakeoffCanvas before this fix: lead read → { ...m, [page]: lbl }; file change →
  // (m[page] ? { [page]: m[page] } : {}); the lead read for the new file resolved after.
  let m = {};
  m = { ...m, 1: "AF101" };                 // AF101 page 1 read
  m = m[1] ? { 1: m[1] } : {};              // switch to A1-101: "drop other file's labels"
  // A1-101's lead read finds no sheet number → no write
  assert.equal(m[1], "AF101");               // ← the stale label the tab and 3D header showed
});

t("a late read from the file being left lands on THAT file, not the new one", () => {
  let s = switchTo({}, AF, { leadLabel: null });
  s = switchTo(s, A1, { leadLabel: null });
  s = withPageLabel(s, AF, 1, "AF101");      // AF101's read resolves after the switch
  assert.equal(labelsOf(s, A1)[1], undefined);
  assert.equal(labelsOf(s, AF)[1], "AF101");
});

t("switching back keeps each file's own labels", () => {
  let s = switchTo({}, AF, { leadLabel: "AF101" });
  s = switchTo(s, A1, { leadLabel: "A1-101", scan: { 2: "A1-102" } });
  s = switchTo(s, AF, { leadLabel: "AF101" });
  assert.deepEqual(labelsOf(s, AF), { 1: "AF101" });
  assert.deepEqual(labelsOf(s, A1), { 1: "A1-101", 2: "A1-102" });
});

t("a scan never overwrites the page just read; a re-read does replace it", () => {
  let s = withPageLabel({}, A1, 1, "A1-101");
  s = withScannedLabels(s, A1, { 1: "WRONG", 3: "A1-103" });
  assert.deepEqual(labelsOf(s, A1), { 1: "A1-101", 3: "A1-103" });
  s = withPageLabel(s, A1, 1, "A1-101A");
  assert.equal(labelsOf(s, A1)[1], "A1-101A");
});

t("no-op writes return the same object (no re-render churn)", () => {
  const s = withPageLabel({}, A1, 1, "A1-101");
  assert.equal(withPageLabel(s, A1, 1, "A1-101"), s);
  assert.equal(withPageLabel(s, A1, 1, null), s);
  assert.equal(withScannedLabels(s, A1, {}), s);
  assert.equal(withScannedLabels(s, A1, { 1: "X" }), s);
  assert.equal(labelsOf(s, ""), labelsOf({}, A1));
});

t("the canvas reads labels through the per-file map (no page-keyed setter left)", () => {
  const src = fs.readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "utf8");
  assert.ok(!/\bsetPageLabels\(/.test(src), "TakeoffCanvas still writes a page-keyed pageLabels map");
  assert.match(src, /const pageLabels = useMemo\(\(\) => labelsOf\(pageLabelsByFile, active\)/);
});

console.log(`\ntest_pagelabels: ${pass} passed`);
