// Retest G12: the Projects page's search matched each project's hidden id, so "0" or "9" listed unrelated projects.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { projectMatches } from "../frontend/src/lib/projectsPage.js";

const p = { id: "p-90a1c0", name: "Harbor Clinic", gc: "Fictional Builders", market: "Bayview", owner: "Pat" };
assert.equal(projectMatches(p, "0"), false, "never by the id");
assert.equal(projectMatches(p, "9"), false);
assert.equal(projectMatches(p, "p-90a1c0"), false);
assert.equal(projectMatches(p, "clinic"), true);
assert.equal(projectMatches(p, " BAYVIEW "), true);
assert.equal(projectMatches(p, "fictional"), true);
assert.equal(projectMatches(p, ""), true);
assert.equal(projectMatches({ ...p, name: "Unit 9 remodel" }, "9"), true, "a digit in the name still matches");
const dash = readFileSync(new URL("../frontend/src/pages/Dashboard.jsx", import.meta.url), "utf8");
assert.match(dash, /\.filter\(\(p\) => projectMatches\(p, Q\)\)/);
assert.doesNotMatch(dash, /p\.owner, p\.id\]/);
console.log("project search: ok");
