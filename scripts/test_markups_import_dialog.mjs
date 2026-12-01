// The "Import from Bluebeam / PlanSwift / OST…" entry (imports lane, 2026-11-21): the Takeoff stage offers it (and hints at it
// on an empty project), the dialog is a named modal with the preview's parts, native project files get the "export a CSV or
// Excel" message inline, and the API client calls the tested routes. Source checks; the browser run is e2e/bluebeam-markups-import.mjs.
import fs from "node:fs";
import assert from "node:assert/strict";
const read = (p) => fs.readFileSync(new URL(`../${p}`, import.meta.url), "utf8");
const dialog = read("frontend/src/components/ImportMarkupsDialog.jsx");
const stage = read("frontend/src/pages/project/TakeoffStage.jsx");
const api = read("frontend/src/api.js");
const detail = read("frontend/src/pages/ProjectDetail.jsx");

assert(/Import from Bluebeam \/ PlanSwift \/ OST…/.test(stage), "the Takeoff stage offers the import");
assert(/data-testid="markups-empty-hint"/.test(stage) && /!canvasState\.conditions/.test(stage), "an empty project is told about it");
assert(/onImportedMarkups=\{readCanvas\}/.test(detail), "the canvas state is re-read after an import");
assert(/role="dialog" aria-modal="true" aria-label=\{tx\("Import from Bluebeam, PlanSwift or OST"\)\}/.test(dialog), "a named modal");
for (const part of ["by_page", "left_out", "exists", "onConflict", "Undo", "undoMarkupsImport"]) assert(dialog.includes(part), `dialog uses ${part}`);
assert(/\(ost\|pdfx\|bax\|bpx\|xfdf\|ptx\|job\|otd\|pdf\)/.test(dialog) && /Export a CSV or Excel file from/.test(dialog), "native files say what to export");
assert(/\/import\/bluebeam-markups/.test(api) && /method: "DELETE"/.test(api.split("undoMarkupsImport")[1].slice(0, 160)), "api client");
console.log("markups import dialog: ok");
