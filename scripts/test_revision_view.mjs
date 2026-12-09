// lib/revisionView.js — the revision overlay's client half: the two-point alignment the estimator picks, the CSS
// transform of the cross-fade, the scan compare colouring, a sheet's earlier issues and the "Check after revision"
// review list. The server compare is pinned in backend/tests/test_revision_compare.py and test_slip_sheet.py.
// Run: node scripts/test_revision_view.mjs
import assert from "node:assert/strict";
import {
  applyAlignment, invertAlignment, twoPointAlignment, overlayMatrix, parseColor, colourScanCompare,
  earlierIssues, withFileRevisions, supersededNotice, revisionReviewItems, isRevisionCheck, regionView, revisionMarkupChecks, markupChecked,
} from "../frontend/src/lib/revisionView.js";
import { suggestionEvidence } from "../frontend/src/lib/suggestions.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log(`  ok  ${name}`); };
const near = (a, b, eps = 1e-6) => assert.ok(Math.abs(a - b) <= eps, `${a} ≉ ${b}`);

t("one point pair is a translation (incoming + offset = base)", () => {
  const al = twoPointAlignment([[150, 200]], [[162, 195]]);
  assert.deepEqual([al.dx, al.dy, al.scale, al.rotation], [-12, 5, 1, 0]);
});

t("two point pairs recover scale, rotation and translation", () => {
  const truth = { dx: 40, dy: -25, scale: 1.25, rotation: 1.5 };
  const inc = [[100, 100], [900, 650]];
  const base = inc.map(([x, y]) => applyAlignment(truth, x, y));
  const al = twoPointAlignment(base, inc);
  for (const k of ["dx", "dy", "scale", "rotation"]) near(al[k], truth[k]);
  assert.equal(al.method, "manual_two_point");
  const [x, y] = invertAlignment(al, ...applyAlignment(al, 333, 444));
  near(x, 333); near(y, 444);
});

t("the same point twice is refused, not divided by zero", () => {
  assert.throws(() => twoPointAlignment([[1, 1], [1, 1]], [[2, 2], [3, 3]]), /apart/);
  assert.throws(() => twoPointAlignment([[1, 1]], []), /same points/);
});

t("the cross-fade matrix puts an incoming point where the alignment says, at the display scale", () => {
  const al = { dx: 10, dy: -4, scale: 2, rotation: 90 };
  const m = overlayMatrix(al, 0.5).match(/matrix\(([^)]+)\)/)[1].split(",").map(Number);
  // element-local point = incoming canvas point × perPx
  const [lx, ly] = [3 * 0.5, 7 * 0.5];
  const shown = [m[0] * lx + m[2] * ly + m[4], m[1] * lx + m[3] * ly + m[5]];
  const [bx, by] = applyAlignment(al, 3, 7);
  near(shown[0], bx * 0.5, 1e-5); near(shown[1], by * 0.5, 1e-5);
});

t("theme colours parse in both forms getComputedStyle returns", () => {
  assert.deepEqual(parseColor("#b3321c"), [179, 50, 28]);
  assert.deepEqual(parseColor(" rgb(14, 99, 107) "), [14, 99, 107]);
  assert.deepEqual(parseColor("#fff"), [255, 255, 255]);
  assert.deepEqual(parseColor("nonsense", [1, 2, 3]), [1, 2, 3]);
});

t("a scan compare colours ink on both grey, base-only removed, incoming-only added", () => {
  const px = (...v) => new Uint8ClampedArray(v.flatMap((g) => [g, g, g, 255]));
  const base = px(0, 0, 255, 255), inc = px(0, 255, 0, 255);
  const out = colourScanCompare(base, inc, { removed: [200, 0, 0], added: [0, 0, 200], unchanged: [90, 90, 90] });
  assert.deepEqual([out.unchanged, out.removed, out.added], [1, 1, 1]);
  assert.deepEqual([...out.pixels.slice(0, 4)], [90, 90, 90, 140]);
  assert.deepEqual([...out.pixels.slice(4, 8)], [200, 0, 0, 255]);
  assert.deepEqual([...out.pixels.slice(8, 12)], [0, 0, 200, 255]);
  assert.equal(out.pixels[15], 0);   // paper on both: transparent
});

t("earlier issues walk the lineage newest first and stop on a loop", () => {
  const lin = {
    "ADD2.pdf#3": { revises: "ADD1.pdf#3", rev: 3, sheet_no: "A101" },
    "ADD1.pdf#3": { revises: "Bid.pdf#4", rev: 2, sheet_no: "A101", addendum_label: "Addendum 1" },
    "Bid.pdf#4": { rev: 1, sheet_no: "A101", logical: "Bid.pdf#4" },
  };
  assert.deepEqual(earlierIssues(lin, "ADD2.pdf#3").map((e) => e.key), ["ADD1.pdf#3", "Bid.pdf#4"]);
  assert.deepEqual(earlierIssues(lin, "Bid.pdf#4"), []);
  assert.deepEqual(earlierIssues({ "a.pdf": { revises: "b.pdf" }, "b.pdf": { revises: "a.pdf" } }, "a.pdf").map((e) => e.key), ["b.pdf"]);
});

t("the review list holds carried, flagged suggestions only, with their quantity and reason", () => {
  const carried = { from_sheet: "Bid.pdf", to_sheet: "ADD1.pdf", run_id: "slip-1" };
  const shapes = [
    { id: "s1", sheet_id: "ADD1.pdf", condition_id: "c1", measure_role: "floor_area", computed: { area_sf: 412.4 },
      origin: { reviewed: false, carried, flagged_for_revision: true, replaces_shape_id: "r2", review_reason: "Check after revision",
                intersected_change_regions: ["crg-1"] } },
    { id: "s2", sheet_id: "ADD1.pdf", condition_id: "c2", measure_role: "linear", computed: { length_lf: 20 },
      origin: { reviewed: false, carried, flagged_for_revision: true, intersected_change_regions: ["linked"] } },
    { id: "moved", sheet_id: "ADD1.pdf", condition_id: "c1", origin: { reviewed: true, carried } },
    { id: "agent", sheet_id: "ADD1.pdf", condition_id: "c1", origin: { reviewed: false, method: "mcp_agent_v1" } },
  ];
  const rows = revisionReviewItems(shapes, [{ id: "c1", name: "CPT-1" }, { id: "c2", name: "Base" }]);
  assert.deepEqual(rows.map((r) => [r.id, r.condition, r.qty, r.unit, r.from]),
    [["s2", "Base", 20, "LF", "Bid.pdf"], ["s1", "CPT-1", 412.4, "SF", "Bid.pdf"]]);
  assert.deepEqual(rows[0].regions, []);          // the cut-out group's pseudo region is not a region on the sheet
  assert.equal(isRevisionCheck(shapes[2]), false);
  assert.equal(revisionReviewItems(shapes, [], { sheetId: "Bid.pdf" }).length, 0);
});

t("a region view is padded and clamped to the page", () => {
  assert.deepEqual(regionView([0.01, 0.5, 0.2, 0.995], 0.02).map((v) => Number(v.toFixed(3))), [0, 0.48, 0.22, 1]);
});

t("a carried suggestion says why it waits and is banded for review", () => {
  const s = { id: "s1", sheet_id: "ADD1.pdf", condition_id: "c1", label: "105", measure_role: "floor_area",
    origin: { reviewed: false, carried: { from_sheet: "Bid Set.pdf#4" }, flagged_for_revision: true, replaces_shape_id: "r1",
              review_reason: "Check after revision" } };
  const ev = suggestionEvidence(s, [{ id: "c1", finish_tag: "CPT-1" }]);
  assert.equal(ev.band, "review");
  assert.ok(ev.flags.includes("Crosses linework the revision changed"));
  // the earlier sheet reads as a file and page, with its number when the carry knew it (rule changed on purpose:
  // "Bid Set#4" was a raw key; verify-a H02 / verify-b H05 replays); a carried takeoff cites no schedule row, so the card
  // does not say "(no schedule row cited)" (verify-b H05)
  assert.equal(ev.reason, "Check after revision: carried from Bid Set p.4 (room 105) → CPT-1");
  const numbered = suggestionEvidence({ ...s, origin: { ...s.origin, carried: { from_sheet: "Bid Set.pdf#4", from_sheet_no: "A2.1" } } }, [{ id: "c1", finish_tag: "CPT-1" }]);
  assert.match(numbered.reason, /^Check after revision: carried from A2\.1 Bid Set p\.4 \(room 105\)/);
});

t("flagged markups wait until checked; checking stamps who and when and never touches an unflagged markup", () => {
  const ms = [
    { id: "c", sheet_id: "ADD1.pdf", type: "cloud", text: "moved wall", carried: { from_sheet: "Bid.pdf", flagged_for_revision: true, intersected_change_regions: ["crg-1"] } },
    { id: "n", sheet_id: "ADD1.pdf", type: "text", carried: { from_sheet: "Bid.pdf" } },
    { id: "x", sheet_id: "Other.pdf", type: "cloud", carried: { flagged_for_revision: true } },
  ];
  assert.deepEqual(revisionMarkupChecks(ms, { sheetId: "ADD1.pdf#1" }).map((r) => [r.id, r.type, r.regions]), [["c", "cloud", ["crg-1"]]]);
  const done = markupChecked(ms[0], "Dana", "2026-11-20T00:00:00Z");
  assert.deepEqual(done.carried.checked, { by: "Dana", ts: "2026-11-20T00:00:00Z" });
  assert.equal(revisionMarkupChecks([done]).length, 0);
  assert.equal(markupChecked(ms[1], "Dana"), ms[1]);
});

t("a same-name re-upload offers Compare with the previous version, page for page, and keeps addendum records", () => {
  const sheets = [{ name: "a.pdf", pages: 2, superseded_by: "a-2.pdf" }, { name: "a-2.pdf", pages: 2, rev: 2, revises: "a.pdf" }];
  const lin = withFileRevisions({}, sheets);
  assert.equal(earlierIssues(lin, "a-2.pdf")[0].key, "a.pdf");
  assert.equal(earlierIssues(lin, "a-2.pdf#2")[0].key, "a.pdf#2");
  assert.equal(earlierIssues(lin, "a.pdf").length, 0);
  const rec = withFileRevisions({ "a-2.pdf": { revises: "a.pdf#2", addendum_label: "Addendum 1" } }, sheets);
  assert.equal(rec["a-2.pdf"].revises, "a.pdf#2");           // an addendum record's pair wins
  assert.equal(withFileRevisions(null, []).x, undefined);
});

t("a superseded sheet says by what, and that its takeoff still counts", () => {
  const lin = { "b.pdf": { superseded_by: "add.pdf", superseded_in: "addendum-1" }, "add.pdf": { revises: "b.pdf", addendum_label: "Addendum 1" } };
  const shapes = [{ sheet_id: "b.pdf" }, { sheet_id: "b.pdf", origin: { reviewed: false } }, { sheet_id: "other.pdf" }];
  assert.deepEqual(supersededNotice(lin, "b.pdf", shapes), { by: "add.pdf", current: "add.pdf", count: 1, fileLevel: false, label: "Addendum 1" });
  assert.equal(supersededNotice(lin, "add.pdf", shapes), null);
  assert.equal(supersededNotice({}, "b.pdf", shapes), null);
  const fl = supersededNotice(withFileRevisions({}, [{ name: "b.pdf", pages: 1 }, { name: "b-2.pdf", pages: 1, revises: "b.pdf" }]), "b.pdf", shapes);
  assert.equal(fl.by, "b-2.pdf"); assert.equal(fl.fileLevel, true);
});

console.log(`revisionView: ${pass} passed`);
