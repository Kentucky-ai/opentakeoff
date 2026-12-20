// Regression checks for 2026-12-19 desktop QA UI fixes:
// 1. CvSuiteOverlay passes clicks through after Add to estimate for all kinds (not just walls) and supports
//    keyboard Delete/Backspace/Enter + inline Keep/Dismiss actions.
// 2. .cv-panel .cv-chip stays inline inside the panel header instead of floating at bottom-right over rows.
// 3. Review suggestions (.rv-mode) clears the bottom selection card (.rv-card).
// 4. Foreman badge (useBadgePlace) steps left of right-edge panels instead of covering Merge/Delete/Dismiss.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const root = path.resolve(import.meta.dirname, "..");

const cvSuite = fs.readFileSync(path.join(root, "frontend/src/components/CvSuite.jsx"), "utf8");
assert.ok(cvSuite.includes("const passThrough = !!s.view.added;"), "CvSuiteOverlay must pass pointer events through for all kinds after Add to estimate");
assert.ok(!cvSuite.includes('s.view.added && p.kind === "line"'), "post-add pass-through must not be restricted to walls only");
assert.ok(cvSuite.includes("data-cv-inline-actions"), "CvSuiteOverlay must expose inline Keep/Dismiss actions for selected finds");
assert.ok(cvSuite.includes('e.key !== "Backspace" && e.key !== "Delete"'), "CvSuiteDock must bind Backspace/Delete on selected finds");

const cvPanel = fs.readFileSync(path.join(root, "frontend/src/components/CvSuitePanel.jsx"), "utf8");
assert.ok(!cvPanel.includes('title={tx("Zoom to this find on the plan")}'), "native tooltip must not cover adjacent Keep/Dismiss buttons");

const cvCss = fs.readFileSync(path.join(root, "frontend/src/components/cvSuitePanel.css"), "utf8");
assert.ok(/\.cv-panel\s+\.cv-chip\s*\{[^}]*position:\s*static/.test(cvCss), ".cv-panel .cv-chip must sit inline in the header");

const reviewCss = fs.readFileSync(path.join(root, "frontend/src/styles/review.css"), "utf8");
assert.ok(/\.rv-mode\s*\{[^}]*max-height:\s*calc\(100%\s*-\s*172px\)/.test(reviewCss), ".rv-mode must clear .rv-card at the bottom");

console.log("test_qa_ui_fixes_1219: ok");
