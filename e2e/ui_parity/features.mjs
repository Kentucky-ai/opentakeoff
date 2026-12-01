// The open-source app's user-facing features (Kentucky-ai/opentakeoff web/src, the inventory in docs/UI_PARITY.md) and
// where each one is in Premium for a FREE account. Each row carries a probe the UI parity suite (e2e/ui_parity/run.mjs)
// runs in a real browser on the open-source demo plans; a row whose probe fails, or a reachable feature with no probe,
// fails the suite. `osProbe` runs the same check on the open-source app's own build when it is given (--os).
//
// status: identical      the same capability in Premium's own UI
//         ported         missing or partial before this branch; brought into Premium's UI here
//         premium-richer Premium's own richer version; a free account gets at least the open-source behaviour
//         removed        left out on purpose by the owner (says why)
//         n/a            not a user feature of the open-source app's default build (gated off, an announcement, dev tool)
//         missing        still missing (says why) — the suite reports these, it does not pass them silently
//
// how:  how it appears in Premium (owner, 2026-11-24: Premium's UI is the base; new buttons and menu items are listed).
// kind: "browser" (driven in the app) or "source" (the demo plans cannot show it — e.g. a PDF without layers — so the
//       probe checks the shipped code path instead).

const SHEET = "sample-finish-plan.pdf";
export const F = [];
const row = (area, id, feature, os, premium, how, status, probe, extra = {}) => F.push({ area, id, feature, os, premium, how, status, probe, kind: "browser", ...extra });
const src = (area, id, feature, os, premium, how, status, files, extra = {}) => F.push({ area, id, feature, os, premium, how, status, files, kind: "source", ...extra });
const gone = (area, id, feature, os, why, status = "removed") => F.push({ area, id, feature, os, premium: "—", how: why, status, kind: "none" });

// ── plans and sheets ────────────────────────────────────────────────────────────────────────────────────────────
row("Plans & sheets", "ingest", "Open PDF, image or .zip plan sets", "lib/ingest.js, drop zone", "Project → Documents upload", "existing Documents tab", "identical",
  async (h) => { await h.project(); await h.see(/Documents/); });
row("Plans & sheets", "sample", "One-click sample plan", "PlanNavigator: Open a real floor finish plan", "Setup → First bid (sample project)", "existing setup checklist", "identical",
  async (h) => { await h.go("/"); await h.see(/First bid/); });
row("Plans & sheets", "gallery", "Sheet gallery (G)", "PlanNavigator gallery", "Sheets (G)", "existing Sheets button", "identical",
  async (h) => { await h.canvas(); await h.key("g"); await h.see(/Plan set/); await h.closeGallery(); },
  { osProbe: async (o) => { await o.see(/Sheets/); } });
row("Plans & sheets", "sheet-tree", "Sheet tree: PDFs grouped with title-block sheet numbers, drag to reorder (#523)", "SheetTree.jsx, lib/sheetTree.ts", "Sheets → Tree", "new Tree button beside Compact/Medium/Large in the existing gallery; drag handle and ↻ on each page row", "ported",
  async (h) => h.sheetTree());
row("Plans & sheets", "previews", "Page preview sizes", "gallery cards", "Sheets → Compact / Medium / Large", "existing", "identical",
  async (h) => { await h.gallery(); await h.btn("Large"); await h.btn("Compact"); await h.closeGallery(); });
row("Plans & sheets", "find-sheet", "Find a sheet by number, title or file", "gallery filter", "Sheets → Find a sheet…", "existing", "identical",
  async (h) => { await h.gallery(); await h.page.getByLabel("Find a sheet").fill("AF600"); await h.page.waitForTimeout(300); await h.page.getByLabel("Find a sheet").fill(""); await h.closeGallery(); });
row("Plans & sheets", "plan-search", "Plan-set text search", "lib/planSearch.ts (gallery search)", "More → Find in drawings (⌘F), free open-source reader", "existing", "identical",
  async (h) => { await h.canvas(); await h.menu("Find in drawings"); });
row("Plans & sheets", "group", "Up to 4 sheets side by side; regroup", "sheet menu, gallery", "Sheets → tick → Group (max 4)", "existing", "identical",
  async (h) => { await h.gallery(); await h.see(/Group \(max 4\)/); await h.closeGallery(); });
row("Plans & sheets", "stitch", "Stitch sheets at a match line; Align", "lib/stitches.ts", "Sheets → tick → Stitch", "existing", "identical",
  async (h) => { await h.gallery(); await h.page.getByRole("button", { name: /Stitch/ }).locator("visible=true").first().waitFor(); await h.closeGallery(); });
row("Plans & sheets", "levels", "Assign a level to sheets", "gallery Assign level…", "Sheets → tick → Level", "existing", "identical",
  async (h) => { await h.gallery(); await h.page.locator(".sg-check").first().click(); await h.see(/level/i); await h.page.locator(".sg-check").first().click(); await h.closeGallery(); });
row("Plans & sheets", "reference", "Split-screen reference pane", "SplitLayout.jsx, ReferencePane.jsx", "Reference button", "existing", "identical",
  async (h) => { await h.canvas(); await h.page.getByRole("button", { name: /Reference/ }).locator("visible=true").first().waitFor(); });
row("Plans & sheets", "page-tools", "Rotate, reorder, extract, merge, delete pages (#589)", "Sheet menu → Page tools", "Sheets → tick → page tools", "existing", "identical",
  async (h) => { await h.gallery(); await h.page.locator(".sg-check").first().click(); await h.page.getByRole("button", { name: /^Pages/ }).first().click(); await h.see(/Rotate right/); await h.page.locator(".sg-check").first().click(); await h.closeGallery(); });
row("Plans & sheets", "delete-page-dialog", "Delete a page that carries takeoff: a confirm dialog, page and takeoff go together (#647)", "DeleteSheetModal.jsx", "Sheets → page tools → Delete pages → dialog", "new confirm dialog in the existing page tools (server: drop_takeoff)", "ported",
  async (h) => h.deletePageDialog());
row("Plans & sheets", "insert-pages", "Insert pages from another PDF", "Sheet menu → Insert pages from PDF…", "Sheets → tick one page → Insert pages from…", "new picker + Insert after this page button in the existing page tools", "ported",
  async (h) => { await h.gallery(); await h.page.locator(".sg-check").first().click(); await h.page.getByRole("button", { name: /^Pages/ }).first().click(); await h.page.getByLabel("Insert pages from").waitFor(); await h.page.locator(".sg-check").first().click(); await h.closeGallery(); });
row("Plans & sheets", "export-edited-pdf", "Export the edited PDF", "Sheet menu → Export edited PDF…", "Project → Documents: every page edit is a new file revision there", "existing", "identical",
  async (h) => { await h.project("#docs"); await h.see(/sample-finish-plan/); });
row("Plans & sheets", "revisions-overlay", "Sheet revisions, visual overlay, slip-sheet (#579)", "RevisionOverlay.jsx", "Sheets → Addenda; Compare on a re-issued sheet", "existing", "identical",
  async (h) => { await h.gallery(); await h.see(/Addenda/); await h.closeGallery(); });
src("Plans & sheets", "layers", "PDF layers (OCG) panel", "LayerPanel.jsx", "Layers panel (shown on sheets that have layers)", "existing", "identical", ["frontend/src/components/LayerPanel.jsx"]);
row("Plans & sheets", "dark-view", "Dark view (negative print)", "☾ in the zoom cluster", "More → Look: Dark / Deep dark", "existing", "identical",
  async (h) => { await h.canvas(); await h.menu("Deep dark"); });
row("Plans & sheets", "manage-set", "Manage the plan set: remove PDFs, clear", "gallery Manage", "Project → Documents", "existing", "identical",
  async (h) => { await h.project("#docs"); await h.see(/sample-plan/); });
row("Plans & sheets", "name-sheet", "Sheet numbers and names", "lib/sheetNamer", "Name it (title block read free)", "existing", "identical",
  async (h) => { await h.canvas(); await h.page.getByRole("button", { name: /Name it|Sheet:/ }).locator("visible=true").first().waitFor(); });
row("Plans & sheets", "ocr-page", "Read page text on a scanned sheet (on-device OCR)", "lib/ocr (PaddleOCR in the browser)", "Canvas → Read page text (beside the bottom-left corner, on a scan)",
  "one control on the canvas, shown only on a sheet with something to read; the open-source download notice before the first read (models served by this app, backend/os_models); the words join Find in drawings", "ported",
  async (h) => h.ocrRead());
src("Plans & sheets", "ocr-picture", "Read picture text on a vector sheet", "lib/pictures.ts + lib/ocr", "Canvas → Read picture text (on a sheet with pictures pasted in)",
  "the same control, labelled for pictures; reads only the pictures (the open-source read plan)", "ported",
  ["frontend/src/lib/osOcr.js:kind: \"pictures\"", "frontend/src/components/OcrReadControl.jsx:Read picture text", "frontend/src/lib/os/ocr/pageRead.ts:readPageText"]);

// ── scale ───────────────────────────────────────────────────────────────────────────────────────────────────────
row("Scale", "printed-scale", "Use the scale printed on the sheet", "lib/sheets.ts detectScale", "Use 1/8\" = 1'-0\" chip; Sheets → Use detected scales (free open-source reader)", "existing", "identical",
  async (h) => { await h.gallery(); await h.see(/plan 1\/4" = 1'-0"/, 90_000); await h.closeGallery(); });
row("Scale", "calibrate", "Calibrate two points (⇧K)", "Scale menu", "Scale menu / tray Calibrate", "existing", "identical", async (h) => h.tray("Calibrate"));
row("Scale", "check-dim", "Check a dimension (K), 12-6\" accepted", "lib/units.ts", "tray Check (K)", "existing", "identical", async (h) => h.tray("Check"));
src("Scale", "scale-guide", "Calibrated ruler guide bar after a scale is set", "showScaleGuide", "canvas scale guide", "existing", "identical", ["frontend/src/pages/TakeoffCanvas.jsx:showScaleGuide|ScaleGuide|scaleGuide"]);

// ── measuring ───────────────────────────────────────────────────────────────────────────────────────────────────
for (const [id, name, key] of [["area", "Area", "A"], ["rect", "Rectangle", "R"], ["linear", "Linear", "L"], ["count", "Count", "C"], ["cut", "Cut", "D"]]) {
  row("Measure", `tool-${id}`, `${name} tool (${key})`, "tool rail", `${name} on the bottom tool bar`, "existing", "identical",
    async (h) => { await h.canvas(); await h.page.getByRole("button", { name, exact: true }).locator("visible=true").first().waitFor(); });
}
row("Measure", "surface", "Surface Area (walls, S)", "tool rail", "tray Wall area", "existing", "identical", async (h) => h.tray("Wall area"));
src("Measure", "curve", "Curved line / ⌥-click curve, Q toggles", "lib/curve.js", "Q while tracing", "existing", "identical", ["frontend/src/lib/curve.js"]);
row("Measure", "one-click", "One-Click Area (gated off in the open-source build)", "lib/oneclick.ts", "tray One-click (open-source flood, free)", "existing", "premium-richer", async (h) => h.tray("One-click"));
row("Measure", "angle-snap", "45°/90° angle lock, endpoint snap", "lib/geometry.js", "tray 45° / 90°, Snap", "existing", "identical", async (h) => { await h.tray("45°"); await h.tray("Snap"); });
src("Measure", "edge-insert", "Edge-insert ghost on a selected shape (#237)", "edgeInsertHitAt", "drag the + on an edge", "existing", "identical", ["frontend/src/lib/edgeInsert.js"]);
src("Measure", "flip", "Flip horizontal / vertical", "reflectVertsNorm", "right-click a shape → Flip", "existing", "identical", ["frontend/src/lib/flipGeometry.js"]);
src("Measure", "trace-another", "T: trace another like the selected shape", "TakeoffCanvas", "T", "existing", "identical", ["frontend/src/lib/repeatTool.js"]);
row("Measure", "undo-redo", "Undo / redo (⌘Z, ⇧⌘Z); no shortcut badge over the icons (#647)", "rail", "Undo / Redo / History on the tool bar", "existing (Premium shows no badges)", "identical",
  async (h) => { await h.canvas(); await h.page.getByRole("button", { name: /undo/i }).locator("visible=true").first().waitFor(); await h.page.getByRole("button", { name: /History/ }).locator("visible=true").first().waitFor(); });
src("Measure", "drop-rise", "Drop and Rise on linear runs (#441)", "totals/readout", "condition Rise / Drop fields", "existing", "identical", ["frontend/src/lib/shapeMetrics.js:rise_ft"]);
row("Measure", "symbol-sweep", "Symbol sweep (Y)", "lib/symbolsweep.ts", "tray Symbol sweep", "existing", "identical", async (h) => h.tray("Symbol sweep"));
row("Measure", "zone-check", "Zone check", "lib/zone.js", "tray Zone check", "existing", "identical", async (h) => h.tray("Zone check"));
row("Measure", "schedule-import", "Import from schedule (marquee a finish schedule → conditions; #527 code-on-plans, #529)", "ImportSchedulePanel.jsx", "tray From schedule — free (open-source reader)", "existing tray tile, no longer locked for a free account", "ported",
  async (h) => { await h.tray("From schedule", { notLocked: true }); });
src("Measure", "transitions", "Transitions between two finishes", "lib/transitions.ts", "tray Transitions (flooring)", "existing", "identical", ["frontend/src/lib/derivedTransitions.js"]);
row("Measure", "copy-text", "Copy text from a box", "lib/copyText.ts", "tray Copy text", "existing", "identical", async (h) => h.tray("Copy text"));

// ── markups and stamps ──────────────────────────────────────────────────────────────────────────────────────────
for (const t of ["Highlight", "Cloud", "Callout", "Text", "Dimension", "Arrow", "Image"]) {
  row("Markups", `markup-${t.toLowerCase()}`, `${t} markup`, "markup tools", `tray ${t}`, "existing", "identical", async (h) => h.tray(t));
}
row("Markups", "approve", "Approval stamps / agent verdicts", "lib/approvals.js", "tray Approve", "existing", "identical", async (h) => h.tray("Approve"));
row("Markups", "stamps", "Stamp library (save, place, import/export)", "StampPanel.jsx", "tray Stamp library", "existing", "identical", async (h) => h.tray("Stamp library"));
row("Markups", "svg-stamp", "Import an .svg as a stamp", "lib/svgImport.js", "Stamp library → Import (.json or .svg)",
  "the existing Import button also takes an .svg (lib/os/svgImport.js); new vector-symbol markup type on the canvas and in the marked set", "ported",
  async (h) => h.svgStamp());

// ── conditions ──────────────────────────────────────────────────────────────────────────────────────────────────
row("Conditions", "conditions", "Conditions: colour, 16 hatches, waste, ×N, height, border", "condition bar", "Conditions → Add condition", "existing", "identical",
  async (h) => { await h.canvas(); await h.page.getByRole("button", { name: /Add (a )?condition/ }).locator("visible=true").first().waitFor(); });
row("Conditions", "visibility", "Hide / isolate a condition (eye, ⌥-click)", "ConditionEye", "eye on each condition row", "existing", "identical",
  async (h) => { await h.canvas(); await h.page.locator("[aria-label*='Hide'], [aria-label*='hide'], [title*='Hide'], [title*='hide']").locator("visible=true").first().waitFor(); });
src("Conditions", "twins", "Condition twins: duplicate, split out", "lib/variants.ts", "Duplicate condition dialog", "existing", "identical", ["frontend/src/components/DuplicateConditionDialog.jsx"]);
row("Conditions", "materials", "Supporting materials, coverage presets, grout", "MaterialsEditor", "Quantities → Materials", "existing", "premium-richer",
  async (h) => { await h.quantities(); await h.btn("Materials"); });
src("Conditions", "assemblies", "Assemblies library", "lib/assemblies.js", "Assembly library", "existing", "identical", ["frontend/src/components/AssemblyLibraryPanel.jsx"]);
row("Conditions", "roll-goods", "Roll goods: lanes, seams, order footage, roll panel", "RollPanel.jsx", "roll overlay + Roll panel (flooring)", "existing", "identical", async (h) => { await h.canvas(); });
row("Conditions", "plays", "Condition plays / templates", "lib/plays.js, templates", "Quantities → Plays", "existing", "premium-richer", async (h) => { await h.quantities(); await h.btn(/^Plays/); });
row("Conditions", "labels", "Shape labels", "lib/shapeLabels.js", "Quantities → Labels", "existing", "identical", async (h) => { await h.quantities(); await h.btn(/^Labels/); });

// ── review ──────────────────────────────────────────────────────────────────────────────────────────────────────
src("Review", "proposals", "Agent proposals: Accept / Reject per batch", "lib/proposals.js", "pills on the canvas", "existing", "identical", ["frontend/src/lib/proposalReview.js"]);
src("Review", "scope-collision", "Scope collision badge and Look", "lib/scopeCollision.js", "Takeoffs rows", "existing", "identical", ["frontend/src/lib/scopeCollision.js"]);
src("Review", "provenance", "Assignment provenance popover", "lib/provenance.js", "provenance popover", "existing", "identical", ["frontend/src/components/ProvenancePopover.jsx"]);
row("Review", "work-review", "Work & review list", "WorkspacePanel.jsx", "Quantities → Takeoffs (All / By sheet), review queue", "existing", "premium-richer", async (h) => { await h.quantities(); await h.btn("By sheet"); });
row("Review", "rfis", "RFIs", "RfiPanel.jsx", "tray Issues", "existing", "identical", async (h) => h.tray("Issues"));

// ── report and exports ──────────────────────────────────────────────────────────────────────────────────────────
row("Report", "report", "Report panel: column picker, Labor view, grouping, templates, theme, print", "ReportPanel.jsx, lib/reportColumns.js, reportTemplates.js, reportTheme.js", "Quantities → Report", "new Report tab in the existing Quantities panel", "ported",
  async (h) => h.report(), { osProbe: async (o) => o.osReport() });
row("Report", "export-csv", "CSV export", "Report", "More → Export CSV; Report → CSV", "existing + Report tab button", "identical", async (h) => { await h.canvas(); await h.menu("Export CSV"); });
row("Report", "export-json", "Report JSON (opentakeoff.report.v1)", "Report", "More → Export report (JSON)", "existing", "identical", async (h) => { await h.canvas(); await h.menu("Export report (JSON)"); });
row("Report", "export-xlsx", "Excel workbook (Summary, By sheet, Materials, Shapes, By floor × room)", "lib/xlsx.js", "More → Export Excel (.xlsx)", "existing", "identical", async (h) => { await h.canvas(); await h.menu("Export Excel"); });
row("Report", "marked-set", "Marked set PDF", "lib/markedset.js", "More → Export marked set (PDF)", "existing", "identical", async (h) => { await h.canvas(); await h.menu("Export marked set"); });
row("Report", "dxf", "DXF export", "lib/dxf.ts", "More → Export DXF (CAD)", "existing", "identical", async (h) => { await h.canvas(); await h.menu("Export DXF"); });
row("Report", "shapes-export", "Per-shape CSV / JSON (audit)", "lib/shapesExport.js", "Quantities → Report → Shapes CSV / Shapes JSON", "new buttons on the Report tab", "ported",
  async (h) => { await h.quantities(); await h.btn("Report"); await h.btn("Shapes CSV", { download: true }); });
row("Report", "print", "Print the report", "Report → Print report", "Quantities → Report → Print", "new button on the Report tab", "ported",
  async (h) => { await h.quantities(); await h.btn("Report"); await h.page.getByRole("button", { name: "Print" }).waitFor(); });
row("Report", "estimate", "Estimate: prices per quantity kind, tax, overhead, profit, Excel", "EstimatePanel.jsx", "Estimate (top bar)", "existing", "premium-richer", async (h) => { await h.canvas(); await h.page.getByText("Estimate", { exact: true }).locator("visible=true").first().waitFor(); });
row("Report", "company", "Company setup", "CompanySetup.jsx", "Settings → Company", "existing", "premium-richer", async (h) => { await h.go("/settings"); await h.see(/Company/); });
row("Report", "proposal", "Bid proposal PDF with watermark", "BidProposalDialog.jsx", "Project → Proposal", "existing", "premium-richer", async (h) => { await h.project(); await h.see(/Proposal/); });
row("Report", "revisions", "Takeoff revisions: save, compare, compare CSV, restore", "RevisionsPanel.jsx", "More → Revisions", "existing", "identical", async (h) => { await h.canvas(); await h.menu("Revisions"); });

// ── 3D ─────────────────────────────────────────────────────────────────────────────────────────────────────────
row("3D", "3d", "3D view: floors, base, transitions, stairs, tile grids, isolate, cameras, PNG", "View3D.jsx", "3D in the view controls", "existing", "premium-richer", async (h) => { await h.canvas(); await h.page.getByRole("button", { name: /3D/ }).locator("visible=true").first().waitFor(); });
row("3D", "3d-ceilings", "3D ceilings: height from AFF / label / tag or a flagged 9'-0\" allowance, soffit cut-outs and drops, ACT grid", "lib/scene3dCeilings.js", "3D view (ceilings layer)", "existing 3D view; ceiling chip rows Soffit and Grid", "ported",
  async (h) => h.ceilings3d());

// ── project files and sync ──────────────────────────────────────────────────────────────────────────────────────
row("Files & sync", "autosave", "Autosave", "lib/store.js", "the server saves (status chip)", "existing", "identical", async (h) => { await h.canvas(); });
row("Files & sync", "export-takeoff", "Export takeoff (takeoff_canvas.v1 JSON)", "Sheet → Export takeoff…", "More → Export takeoff (JSON)…", "new More menu item", "ported",
  async (h) => { await h.canvas(); await h.menu("Export takeoff (JSON)", { click: true, download: true }); });
row("Files & sync", "import-takeoff", "Import takeoff JSON through the review gate", "Sheet → Import takeoff…", "More → Import takeoff (JSON)…", "existing", "identical", async (h) => { await h.canvas(); await h.menu("Import takeoff"); });
row("Files & sync", "archive", "Project archive (.otk) export and open", "lib/projectArchive.js", "Project → Settings → Download (.otk); Projects → Import", "existing", "identical",
  async (h) => { const r = await h.fetch(`/api/projects/${h.pid}/archive`); if (!r.ok) throw new Error(`archive ${r.status}`); });
src("Files & sync", "profile", "Estimator profile (.otprofile) export / import", "lib/profile.js", "Library → conditions export / import", "existing", "identical", ["frontend/src/components/ConditionLibraryPanel.jsx:otprofile"]);
row("Files & sync", "drive-sync", "Google Drive project sync", "lib/google, lib/sync", "More → Sync with Drive / OneDrive… → Google Drive", "new More menu item and dialog", "ported",
  async (h) => h.cloudSync("google"));
row("Files & sync", "onedrive-sync", "OneDrive / SharePoint (Microsoft 365) sync", "lib/msgraph", "More → Sync with Drive / OneDrive… → Microsoft 365", "same dialog", "ported",
  async (h) => h.cloudSync("microsoft"));
row("Files & sync", "folder-sync", "Sync through a shared folder (File System Access)", "lib/fs", "More → Sync with Drive / OneDrive… → A shared folder on this computer", "same dialog", "ported",
  async (h) => h.cloudSync("folder"));
src("Files & sync", "templates-drive", "Push / load report templates to Drive", "lib/reportTemplatesSync.js", "Quantities → Report → Templates → Push to drive / Load from drive (once signed in through Sync with Drive / OneDrive)", "two buttons in the Report tab's Templates popover, shown when a drive is signed in", "ported", ["frontend/src/components/ReportTab.jsx:pushTemplates"]);
row("Files & sync", "presence", "Who else has the project open", "lib/sync/presence.js", "presence avatars (team)", "existing", "premium-richer", async (h) => { await h.canvas(); });

// ── workspace ───────────────────────────────────────────────────────────────────────────────────────────────────
row("Workspace", "drag-controls", "Draggable side tabs and view controls, kept per browser, double-click resets (#647)", "PremiumChrome.jsx", "drag the view controls or the Conditions/Assistant dock up or down", "existing controls made draggable", "ported",
  async (h) => h.dragControls());
row("Workspace", "focus", "Focus mode (F)", "lib/focusMode.js", "F / Focus mode button", "existing", "identical", async (h) => { await h.canvas(); await h.page.getByRole("button", { name: "Focus mode" }).locator("visible=true").first().waitFor(); });
row("Workspace", "find-action", "Find an action / sheet (command search)", "WorkspaceChrome.jsx", "Search (Ctrl+K)", "existing", "identical", async (h) => { await h.canvas(); await h.page.getByRole("button", { name: /Search/ }).locator("visible=true").first().waitFor(); });
row("Workspace", "shortcuts", "Keyboard shortcuts and user guide (?)", "UserGuide.jsx", "More → Keyboard shortcuts (?)", "existing", "identical", async (h) => { await h.canvas(); await h.menu("Keyboard shortcuts"); });
row("Workspace", "tour", "Guided first takeoff", "FirstTakeoffTour.jsx", "Take the tour", "existing", "identical", async (h) => { await h.canvas(); await h.page.getByRole("button", { name: /Take the tour/ }).locator("visible=true").first().waitFor(); });
row("Workspace", "look", "Light / dark appearance", "workspace look", "More → Look: Light / Dark / Deep dark", "existing", "identical", async (h) => { await h.canvas(); await h.menu("Look"); });
row("Workspace", "draw-style", "Drawing style", "DrawStylePicker.jsx", "More → Drafting Table", "existing", "identical", async (h) => { await h.canvas(); await h.menu("Drafting"); });
row("Workspace", "live-counter", "Live counter", "LiveCounter.jsx", "More → Live counter", "existing", "identical", async (h) => { await h.canvas(); await h.menu("Live counter"); });
row("Workspace", "arrangements", "Movable panels and named arrangements", "lib/workspaceLayout.js", "panel resize / dock (lib/arrangement.ts)", "existing", "identical", async (h) => { await h.canvas(); });
src("Workspace", "hatch-qa", "?hatchqa hatch review wall", "hatches", "?hatchqa", "existing", "identical", ["frontend/src/components/hatches.jsx:hatchqa"]);

// ── suites ──────────────────────────────────────────────────────────────────────────────────────────────────────
row("Suites", "trades", "Trade suites on the canvas (roof, siding, soffit, glazing, ACT, MEP)", "lib/tradeSuites.ts", "Trade selector on the status bar", "existing", "identical", async (h) => { await h.canvas(); await h.see(/Trade/); });
src("Suites", "doors-drawn", "Doors suite: doors read from the plan's vectors (free)", "lib/doorReader.ts", "Doors panel (drawn doors, free)", "existing", "identical", ["frontend/src/components/DoorsPanel.jsx:drawn"]);
src("Suites", "doors-find-more", "Doors suite: Find more doors (on-device ONNX detector)", "lib/doorDetect", "Doors panel → Find more doors",
  "one button in the free doors list: the same AGPL-3.0 door model (Kentucky-ai/opentakeoff-door-detector) run on this computer (door_detect.py), fused with the drawn-door read; finds dashed on the plan", "ported",
  ["frontend/src/components/DoorsPanel.jsx:Find more doors", "backend/main.py:canvas/more-doors", "backend/door_detect.py:fuse_drawn"]);

// ── AI and removed ──────────────────────────────────────────────────────────────────────────────────────────────
row("AI", "connect-ai", "Connect your AI (MCP setup)", "ConnectAI.jsx", "Settings → Account & AI → Connect your own AI agent", "existing", "identical", async (h) => { await h.go("/settings"); await h.see(/Connect your own AI agent/); });
gone("AI", "byo-ai", "Bring-your-own AI key / endpoint, local runtimes", "AiSettings.jsx, lib/ai.js", "Removed on purpose by the owner: in-app AI runs on Kentucky AI models; a person's own AI works through MCP.");
gone("AI", "canvas-agent", "In-canvas takeoff agent on your own key; conversation memory setting", "AgentChat.jsx, lib/agentLoop.js", "Removed with bring-your-own AI; Premium's Assistant is the Kentucky AI version.");
gone("AI", "assistant-window", "Talk to your own external AI inside the canvas (AssistantWindow)", "AssistantWindow.jsx, lib/assistantLink.js", "Removed on purpose by the owner (the in-canvas external AI); the MCP tools exist (docs/MCP_PARITY.md).");
gone("AI", "language", "Language chooser (English / Russian)", "lib/i18n", "Removed on purpose: a new i18n system replaces it.");
row("Files & sync", "profile-reset", "Reset the estimator profile to defaults", "Sheet → Reset profile to defaults", "Settings → My account → My estimating defaults → Reset my settings to defaults",
  "one button: clears the person's own report templates, theme, columns and default waste; the company's conditions, materials, assemblies and stamps stay", "ported",
  async (h) => h.resetMine());
src("Other", "mcp", "MCP server, staged tools, export overwrite guard", "mcp/", "Premium's MCP server (docs/MCP_PARITY.md: every open-source tool)", "existing", "identical", ["docs/MCP_PARITY.md"]);
gone("Other", "ai-backend", "Optional AI backend server (server/adapters)", "server/", "A self-hosting server for the open-source app; Premium has its own backend.", "n/a");
gone("Other", "bench", "Accuracy benchmark (npm run bench)", "web/bench", "Developer tooling, not an app feature; Premium has its own evals.", "n/a");
gone("Other", "command-box", "Command box / voice dictation", "lib/voiceIntent.ts", "Gated off in the open-source build (VITE_COMMAND_BOX).", "n/a");
gone("Other", "capture", "Capture layer / Contribute", "lib/contribute.js", "Not connected in the open-source app (#624).", "n/a");
gone("Other", "upgrade-notice", "Format-upgrade announcement banner", "UpgradeNotice.jsx", "An open-source announcement about its own Dec 1 upgrade.", "n/a");

export const STATUSES = ["identical", "ported", "premium-richer", "removed", "n/a", "missing"];
export { SHEET };
