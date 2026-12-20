// The "More tools" tray columns (frontend/src/lib/toolTray.js). Regression: the tray dropped the whole Automate
// section, which left the hand tools "Import conditions from a schedule" and "Propose rooms from the schedule" with no
// way in from the canvas (importScheduleFromRect and proposeRooms were only reachable from that section).
import { test } from "node:test";
import assert from "node:assert/strict";
import { trayGroups, bySection, askOwner } from "../frontend/src/lib/toolTray.js";

const moreItems = [
  { section: "Measure" },
  { id: "oneclick", label: "One-click area" }, { id: "trace", label: "Trace line — click a drawn line" }, { id: "surface", label: "Wall area" },
  { section: "Check & find" }, { id: "zone", label: "Zone check" }, "divider",
  { section: "Review" }, { id: "approve", label: "Approval stamp — your ink" },
  { section: "Automate" },
  { id: "ai-takeoff", label: "AI takeoff — pick a trade and sheets…" },
  { id: "propose", label: "Propose rooms from the schedule" },
  { id: "transitions", label: "Derive transitions" },
  { id: "schedule", label: "Import conditions from a schedule" },
];
const ids = (groups, name) => (groups.find(([g]) => g === name)?.[1] || []).map((it) => it.id);

test("schedule import and the room binder stay in the tray; AI takeoff and Trace line do not", () => {
  const groups = trayGroups({ moreItems });
  const all = groups.flatMap(([, items]) => items.map((it) => it.id));
  assert.ok(all.includes("schedule"), "Import conditions from a schedule must be reachable");
  assert.ok(all.includes("propose"), "Propose rooms must be reachable");
  assert.ok(all.includes("transitions"));
  assert.ok(!all.includes("ai-takeoff"), "the assistant runs AI takeoffs; no tray tile");
  assert.ok(!all.includes("trace"), "Trace line keeps its key; Pick run is the tile");
  assert.deepEqual(ids(groups, "Measure"), ["oneclick", "surface", "propose", "transitions"]);
  assert.deepEqual(ids(groups, "Check & find"), ["schedule"]);
});

test("columns: section titles become heads, empty columns drop out, scale Check is not doubled", () => {
  const groups = trayGroups({ moreItems, markupItems: [{ section: "x" }, { id: "m-text", label: "Text" }, { id: "c", custom: 1 }],
    scaleItems: [{ id: "check", label: "Check" }, { id: "calibrate", label: "Calibrate" }], aidsItems: [] });
  assert.deepEqual(groups.map(([g]) => g), ["Measure", "Check & find", "Mark up", "Scale"]);
  assert.deepEqual(ids(groups, "Mark up"), ["m-text", "approve"]);
  assert.deepEqual(ids(groups, "Scale"), ["calibrate"]);
  assert.deepEqual(bySection([{ section: "A — long · tail" }, { id: 1 }, { note: "n" }], "T"), [["A", [{ id: 1 }]]]);
});

test("without the Plan Indexer the room binder shows the locked state and never runs; Import from schedule is free", () => {
  const ran = [], opened = [], told = [];
  const items = moreItems.map((it) => (it.id === "schedule" || it.id === "propose" ? { ...it, onSelect: () => ran.push(it.id) } : it));
  const pick = (gate, id) => trayGroups({ moreItems: items, gate }).flatMap(([, g]) => g).find((it) => it.id === id);
  const env = { addUrl: "https://example.invalid/add", open: (u) => opened.push(u), notify: (m) => told.push(m) };

  const admin = pick({ ...env, planIndexer: false, isAdmin: true }, "propose");
  assert.deepEqual(admin.locked, { note: "Needs Plan Indexer", action: "Add" });
  admin.onSelect();
  assert.deepEqual(opened, ["https://example.invalid/add"]);

  const member = pick({ ...env, planIndexer: false, isAdmin: false, ownerName: "Olive Owner" }, "propose");
  assert.equal(member.locked.action, "Ask Olive Owner to add this");
  member.onSelect();
  assert.equal(told[0], "Needs Plan Indexer. Ask Olive Owner to add this.");
  // no owner name known (signed out of Kentucky AI): the role, never a blank
  assert.equal(pick({ ...env, planIndexer: false, isAdmin: false }, "propose").locked.action, "Ask your company owner to add this");
  assert.equal(askOwner("  "), "Ask your company owner to add this");
  assert.deepEqual(ran, [], "a locked tile never runs the tool");
  assert.equal(pick({ ...env, planIndexer: false }, "transitions").locked, undefined, "transitions reads no schedule");

  // Import from schedule: the open-source app reads a boxed schedule for free (os_reading.py), so it is never locked
  const free = pick({ ...env, planIndexer: false, isAdmin: false }, "schedule");
  assert.equal(free.locked, undefined); free.onSelect(); assert.deepEqual(ran, ["schedule"]);
  const on = pick({ ...env, planIndexer: true, isAdmin: false }, "propose");
  assert.equal(on.locked, undefined); on.onSelect(); assert.deepEqual(ran, ["schedule", "propose"]);
});
