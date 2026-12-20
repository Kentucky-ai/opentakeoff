// Unpriced lines block the client proposal (time-to-value round 4, item 1). Six schedule lines with no price held the
// gate red and only the Internal draft downloaded. The server's "unpriced" item now carries an offer (action
// leave_out_unpriced, backend proposal_export) and the gate names the lines already left out (left_out). The readiness
// check shows the offer on "No unpriced or placeholder lines" as one click, never applied by itself, with Undo, and a
// Put back while they are out. These pin the workspace side; backend/tests/test_leave_out_unpriced.py the server side.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { leaveOutEdit, leaveOutOffer, leftOutLines, readinessChecks, readinessVerdict } from "../frontend/src/lib/projectWorkspace.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log("ok  " + name); };
const src = (p) => readFileSync(new URL(`../frontend/src/${p}`, import.meta.url), "utf8");

const keys = ["s2::fictional ceramic tile::finish", "s3::gypsum board::finish", "s4::hollow metal door::finish",
  "s4::door frame::finish", "s5::door hardware set::finish", "s5::door closer::finish"];
const unpricedLine = (k) => ({ id: k, line_key: k, item: k.split("::")[1], qty: 4, unit_price: null, extended: null });
const priced = { id: "p", line_key: "s1::sheet vinyl::finish", item: "Sheet vinyl", qty: 500, unit_price: 2.5, extended: 1250 };
const project = { gc: "Example Builders", gc_email: "bids@builders.example", bid_due_date: "2026-12-20", addenda: [] };
const model = { scope_items: [{ id: "s1", measure: { area_sf: 500 } }] };
const blocker = { key: "unpriced", severity: "block", label: "Unpriced lines", detail: "6 lines have no price.", fix: { tab: "estimate" },
  action: { kind: "leave_out_unpriced", keys, count: keys.length } };

t("the gate's offer rides on the priced check, and nothing is applied by itself", () => {
  const pricing = { lines: [priced, ...keys.map(unpricedLine)], totals: { cost: 1250, bid_total: 1600 } };
  const checks = readinessChecks({ project, model, pricing, gate: { blockers: [blocker], warnings: [] } });
  const c = checks.find((x) => x.id === "priced");
  assert.equal(c.done, false);
  assert.equal(c.blocking, true);
  assert.deepEqual(c.quick, { kind: "leave_out_unpriced", keys, count: 6 });
  assert.equal(c.leftOut, undefined);
  assert.ok(!checks.some((x) => x.id === "gate:unpriced"), "absorbed: one row, not two");
});

t("left out as by others: the check passes, and the lines stay named with Put back", () => {
  const pricing = { lines: [priced, ...keys.map((k) => ({ ...unpricedLine(k), by_others: true, left_out: true, matched_by: "by_others" }))],
    totals: { cost: 1250, bid_total: 1600 } };
  const gate = { blockers: [], warnings: [], left_out: { keys, items: ["CT Fictional ceramic tile", "GWB Gypsum board"] } };
  const checks = readinessChecks({ project, model, pricing, gate });
  const c = checks.find((x) => x.id === "priced");
  assert.equal(c.done, true);
  assert.equal(c.quick, undefined);
  assert.deepEqual(c.leftOut.keys, keys);
  assert.equal(readinessVerdict(checks, { document: "proposal" }).blocking.some((x) => x.id === "priced"), false);
});

t("the edit and its undo are the same edit, true then false", () => {
  assert.deepEqual(leaveOutEdit(keys.slice(0, 2), true), { target: "lines_by_others", fields: { keys: { [keys[0]]: true, [keys[1]]: true } } });
  assert.deepEqual(leaveOutEdit(keys.slice(0, 1), false), { target: "lines_by_others", fields: { keys: { [keys[0]]: false } } });
});

t("a malformed offer or left-out list is no offer", () => {
  assert.equal(leaveOutOffer([]), null);
  assert.equal(leaveOutOffer([{ key: "unpriced", action: { kind: "leave_out_unpriced", keys: [] } }]), null);
  assert.equal(leaveOutOffer([{ key: "placeholder_prices", action: { kind: "leave_out_unpriced", keys } }]), null);
  // an in-scope line with no quantity (Michael 2026-12-18): the same click, offered on its own check
  const noQty = [{ key: "unmeasured", severity: "block", action: { kind: "leave_out_no_quantity", keys: ["k9"], count: 1 } }];
  assert.deepEqual(leaveOutOffer(noQty, "unmeasured", "leave_out_no_quantity"), { kind: "leave_out_no_quantity", keys: ["k9"], count: 1 });
  assert.equal(leaveOutOffer(noQty), null);   // never offered as the unpriced click
  assert.match(src("components/ReadinessPanel.jsx"), /Leave out \{\{n\}\} lines with no quantity from the client copy/);
  assert.equal(leftOutLines({ left_out: { keys: [] } }), null);
  assert.equal(leftOutLines(null), null);
});

t("the readiness list renders the click with Undo and Put back, in the download dialog too", () => {
  const panel = src("components/ReadinessPanel.jsx");
  assert.match(panel, /c\.quick\?\.kind === "leave_out_unpriced" \|\| c\.quick\?\.kind === "leave_out_no_quantity"\) && <LeaveOutButton/);
  assert.match(panel, /action: \{ label: tx\("Undo"\), onClick: undo \}/);
  assert.match(panel, /data-testid="put-back-left-out"/);
  assert.match(src("pages/ProjectDetail.jsx"), /<ReadinessDialog request=\{readinessRequest\}[\s\S]{0,400}?projectId=\{id\} \/>/);
});

console.log(`\n${pass} passed`);
