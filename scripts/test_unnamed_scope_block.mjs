// Owner decision on W10 d: a priced condition no item names blocks the client copy (backend proposal_export
// unnamed_scope, severity block). The workspace's readiness list shows it as blocking, in the app's words, and its one
// click opens the estimate line where the item is named ("Description on the proposal"). Fictional data.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { readinessChecks, checkAction } from "../frontend/src/lib/projectWorkspace.js";
import { codedLabel, scopeText } from "../frontend/src/lib/proposalScope.js";

const read = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");
const en = JSON.parse(read("locales/en.json"));
const item = { key: "unnamed_scope", severity: "block", label: "Scope with no item named", items: ["G-1"],
  detail: "G-1: priced, but no item names it.", lines: [{ id: "g1-m", tag: "G-1" }], fix: { tab: "estimate", label: "Open the estimate" } };
const checks = readinessChecks({ project: { id: "p1", status: "in_review" }, gate: { blockers: [item], warnings: [] } });
const c = checks.find((x) => x.id === "gate:unnamed_scope");
assert.ok(c, "the block is on the list");
assert.equal(c.blocking, true, "it blocks the client copy");
assert.equal(c.label, "Scope with no item named");
assert.deepEqual(c.target, { stage: "estimate", section: "line/g1-m", focus: "eg-line-description" },
  "one click: the line's inspector, on the field that names the item");
assert.equal(checkAction(c), "Name the item");
for (const k of ["Name the item", "Scope with no item named"]) assert.equal(en[k], k, `${k} is in the catalogue`);
// a warning (unpriced) still goes to the estimate as before
const warn = readinessChecks({ project: { id: "p1" }, gate: { blockers: [], warnings: [{ ...item, severity: "warn", lines: undefined }] } })
  .find((x) => x.id === "gate:unnamed_scope");
assert.equal(warn.blocking, false);
assert.deepEqual(warn.target, { stage: "estimate", section: "" });
// the field the link lands on
const grid = read("components/EstimateWorkbench.jsx");
assert.match(grid, /<input id="eg-line-description" className="ot-input ot-input-sm" defaultValue=\{selected\.description \|\| ""\}/);
// beside the block, the unpriced ones' warning has its own key and reads in the app's language too
const both = readinessChecks({ project: { id: "p1" }, gate: { blockers: [item], warnings: [{ ...item, key: "unnamed_scope_unpriced", severity: "warn", items: ["D-2"], lines: undefined }] } });
assert.equal(both.find((x) => x.id === "gate:unnamed_scope_unpriced")?.blocking, false);
assert.equal(both.find((x) => x.id === "gate:unnamed_scope")?.blocking, true);
const ws = read("lib/projectWorkspace.js");
assert.match(ws, /unnamed_scope_unpriced: "Scope with no item named"/, "its label is translated like the block's");
// a duplicated condition's tag ("A-1 — Verify6 Twin") on its own line is no item name (live check of c95e4050c), in
// Fill from the scope as on the server; a real item name on the line still names it
assert.equal(codedLabel("A-1 — Verify6 Twin"), true);
assert.equal(codedLabel("G-1 — 2nd Floor"), true);
for (const t of ["Flex duct", "Carpet tile — 2nd Floor", "A-1"]) assert.equal(codedLabel(t), false, t);
const twin = (item) => {
  const si = { id: "g1", finish_tag: "A-1 — Verify6 Twin", trade: "general" };
  return scopeText(si, { scope_items: [si], estimate_lines: [{ scope_item_ref: "g1", item, role: "finish" }] });
};
assert.equal(twin("A-1 — Verify6 Twin"), "", "a tag and a duplicate label: unnamed");
assert.equal(twin("Corner guards, stainless"), "Corner guards, stainless");
console.log("unnamed scope block: ok");
