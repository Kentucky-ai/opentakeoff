// A sheet NUMBER on several pages (the bid set's E1.1 and the addendum page that re-issues it) is never resolved to the
// first page silently: compare_sheets refuses with the candidates (audit B39, plan 0.14). A number on one page still
// resolves, and a page key always does.
import { test } from "node:test";
import assert from "node:assert/strict";
import { connect, fakeApp } from "./helpers.mjs";

const pages = ["clinic_bid_set.pdf", "clinic_bid_set.pdf#5", "addendum_02.pdf#4", "addendum_01.pdf#2", "clinic_bid_set.pdf#3"];
const answers = {
  get_annotations: { is_error: false, json: { rev: 1, sheets: [], source_pages: pages.map((sheet_id) => ({ sheet_id })) } },
  name_sheets: { is_error: false, json: { sheets: [
    { sheet_id: "clinic_bid_set.pdf#5", number: "E1.1" }, { sheet_id: "addendum_02.pdf#4", number: "E1.1" },
    { sheet_id: "clinic_bid_set.pdf#3", number: "A2.1" }, { sheet_id: "addendum_01.pdf#2", number: "A2.1" },
    { sheet_id: "clinic_bid_set.pdf", number: "A0.1" }] } },
  list_sheet_revisions: { is_error: false, json: { lineage: {
    "clinic_bid_set.pdf#5": { superseded_by: "addendum_02.pdf#4" }, "addendum_02.pdf#4": { revises: "clinic_bid_set.pdf#5" } } } },
  compare_sheets: (a) => ({ is_error: false, json: { base: a.sheet_a, incoming: a.sheet_b, regions: [] } }),
};

test("compare_sheets refuses an ambiguous sheet number and lists both pages, with what supersedes what", async () => {
  const app = fakeApp({ answers });
  const m = await connect({ client: app, staged: false });
  const r = await m.call("compare_sheets", { project_id: "p1", sheet_a: "addendum_02.pdf#4", sheet_b: "E1.1" });
  assert.equal(r.isError, true, r.text);
  assert.match(r.text, /Sheet number "E1\.1" is on 2 pages/);
  assert.match(r.text, /clinic_bid_set\.pdf#5 \(superseded by addendum_02\.pdf#4\)/);
  assert.match(r.text, /addendum_02\.pdf#4 \(re-issues clinic_bid_set\.pdf#5\)/);
  assert.equal(app.calls.filter((c) => c.name === "compare_sheets").length, 0, "nothing was compared");
  const same = await m.call("compare_sheets", { project_id: "p1", sheet_a: "A2.1", sheet_b: "A2.1" });
  assert.equal(same.isError, true);
  assert.match(same.text, /"A2\.1" is on 2 pages/);
});

test("a number on one page and page keys still resolve", async () => {
  const app = fakeApp({ answers });
  const m = await connect({ client: app, staged: false });
  const r = await m.call("compare_sheets", { project_id: "p1", sheet_a: "clinic_bid_set.pdf#3", sheet_b: "addendum_01.pdf#2" });
  assert.equal(r.isError, undefined, r.text);
  const sent = app.calls.filter((c) => c.name === "compare_sheets").at(-1).args;
  assert.deepEqual([sent.sheet_a, sent.sheet_b], ["clinic_bid_set.pdf#3", "addendum_01.pdf#2"]);
  const one = await m.call("compare_sheets", { project_id: "p1", sheet_a: "A0.1", sheet_b: "addendum_01.pdf#2" });
  assert.equal(app.calls.filter((c) => c.name === "compare_sheets").at(-1).args.sheet_a, "clinic_bid_set.pdf");
  assert.ok(!one.isError);
});
