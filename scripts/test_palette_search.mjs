// ⌘K search (frontend/src/lib/paletteSearch.js, fix round F3 P1-17): it finds sheets, estimate lines, library items,
// conditions and pages — not only projects. The review typed "A121", "estimate", "R-100" and "TPO" and got nothing.
import assert from "node:assert/strict";
import { matchRank, paletteResults, tagged } from "../frontend/src/lib/paletteSearch.js";

let pass = 0;
const t = (name, fn) => { fn(); pass++; console.log("ok  " + name); };

const project = { id: "county", name: "Riverside County Clinic" };
const src = {
  project,
  projects: [{ id: "county", name: "Riverside County Clinic", gc: "Example Builders GC" }, { id: "office", name: "Office Building Library" }],
  sheets: [{ sheet_id: "bid.pdf#15", sheet_no: "A121", title: "ROOF PLAN", file: "bid.pdf", page: 15 },
    { sheet_id: "bid.pdf#1", sheet_no: "G000", title: "COVER SHEET", file: "bid.pdf", page: 1 },
    { sheet_id: "bid.pdf#40", sheet_no: "E101", title: "Electrical plan", file: "bid.pdf", page: 40 }],
  lines: [
    { id: "EL-1", finish_tag: "R-100", item: "Fictional TPO membrane 60 mil", role: "material", qty: 5661.15, unit: "sf" },
    { id: "EL-2", finish_tag: "R-100", item: "Fictional TPO membrane 60 mil", role: "labor", qty: 5146.5, unit: "sf" },
    { id: "EL-3", finish_tag: "E-100", item: "Fictional duplex receptacle 20A", role: "material", qty: 5, unit: "ea" },
  ],
  scope: [{ id: "SI-1", finish_tag: "R-100", trade: "roofing", description: "TPO roof" }, { id: "SI-2", finish_tag: "X-9", excluded: true }],
  items: [{ id: "it1", code: "R-100", name: "Fictional TPO membrane 60 mil", unit: "sf" }, { id: "it2", code: "R-100", name: "Fictional TPO membrane 60 mil", unit: "sf" },
    { id: "it3", code: "E-200", name: "Fictional EMT conduit 3/4in", unit: "lf", aliases: ["EMT"] }],
  conditions: [{ id: "c1", code: "R-100", name: "TPO roof membrane", trade: "roofing" }],
};

t("A121 finds the sheet and opens it on the canvas", () => {
  const r = paletteResults("A121", src);
  const sheet = r.find((x) => x.group === "Sheets");
  assert.equal(sheet.label, "A121 · Roof plan");
  assert.equal(sheet.href, "/projects/county/canvas?sheet=bid.pdf%2315");
  assert.equal(paletteResults("a 121", src).filter((x) => x.group === "Sheets")[0]?.label, "A121 · Roof plan");
  assert.equal(paletteResults("roof plan", src).filter((x) => x.group === "Sheets")[0]?.label, "A121 · Roof plan");
  // page 1 is the bare file name, as the canvas keys it
  assert.equal(paletteResults("G000", src).find((x) => x.group === "Sheets").href, "/projects/county/canvas?sheet=bid.pdf");
});

t("estimate finds the project's Estimate stage", () => {
  const r = paletteResults("estimate", src);
  const stage = r.find((x) => x.id === "st:estimate");
  assert.ok(stage, "the stage is a result");
  assert.equal(stage.href, "/projects/county#estimate");
  assert.equal(stage.group, "Pages");
});

t("R-100 finds its estimate lines, its condition and its library item (one result per item)", () => {
  for (const q of ["R-100", "r100", "r-100"]) {
    const r = paletteResults(q, src);
    const lines = r.filter((x) => x.group === "Estimate lines");
    assert.equal(lines.length, 2, `${q}: the material and the labor line`);
    assert.equal(lines[0].href, "/projects/county#estimate/line/EL-1");
    assert.ok(r.some((x) => x.group === "Conditions" && x.id === "sc:SI-1"), `${q}: the project condition`);
    assert.ok(r.some((x) => x.group === "Conditions" && x.id === "lc:c1"), `${q}: the library condition`);
    assert.equal(r.filter((x) => x.group === "Library items").length, 1, `${q}: one library item, not its material and labor twice`);
    assert.equal(r.find((x) => x.group === "Library items").href, "/library?tab=cost_items&item=it1");
  }
});

t("TPO finds lines and items by name; an alias finds its item", () => {
  const r = paletteResults("TPO", src);
  assert.ok(r.some((x) => x.group === "Estimate lines"));
  assert.ok(r.some((x) => x.group === "Library items"));
  assert.ok(paletteResults("emt", src).some((x) => x.id === "it:it3"));
});

t("results group in a fixed order, exact codes first, a removed condition never shows", () => {
  const r = paletteResults("R-100", src);
  const order = [...new Set(r.map((x) => x.group))];
  assert.deepEqual(order, ["Estimate lines", "Conditions", "Library items"]);
  assert.equal(paletteResults("X-9", src).filter((x) => x.group === "Conditions").length, 0);
  assert.equal(matchRank("A121", { code: "A121", label: "A121 · Roof plan" }), 0);
  assert.equal(matchRank("roof", { code: "A121", label: "Roof plan" }), 1);
  assert.equal(matchRank("plan", { code: "A121", label: "Roof plan" }), 2);
  assert.equal(matchRank("zzz", { label: "Roof plan" }), -1);
});

t("outside a project: pages, library and projects only; an empty query returns nothing", () => {
  const r = paletteResults("county", { ...src, project: null });
  assert.ok(r.every((x) => x.group === "Projects" || x.group === "Pages"));
  assert.equal(r[0].href, "/projects/county");
  assert.equal(paletteResults("library items", { ...src, project: null })[0].href, "/library?tab=cost_items");
  assert.equal(paletteResults("", src).length, 0);
  assert.equal(paletteResults("   ", src).length, 0);
  // admin-only pages stay hidden from other seats
  assert.ok(!paletteResults("team", { admin: false }).some((x) => x.id === "pg:team"));
  // Team is a hosted workspace's only (lib/hostedWorkspace.js): the desktop app's palette offers no Team, even to an admin
  assert.ok(!paletteResults("team", { admin: true }).some((x) => x.id === "pg:team"));
  assert.ok(paletteResults("team", { admin: true, hosted: true }).some((x) => x.id === "pg:team"));
});

t("a code is printed once: never 'R-100 · R-100' (G3)", () => {
  assert.equal(tagged("R-100", "R-100"), "R-100");
  assert.equal(tagged("R-100", "R-100 TPO membrane"), "R-100 · TPO membrane");
  assert.equal(tagged("R-100", "TPO membrane"), "R-100 · TPO membrane");
  assert.equal(tagged("", "TPO membrane"), "TPO membrane");
  const r = paletteResults("R-100", { conditions: [{ id: "c9", tag: "R-100", trade: "roofing" }],
    lines: [{ id: "L9", finish_tag: "R-100", description: "R-100 · TPO roof", role: "material" }], project, scope: [] });
  assert.ok(r.every((x) => !/R-100 · R-100/.test(x.label)), r.map((x) => x.label).join(" / "));
});

t("outside a project the most recent one stands in: 'estimate', 'proposal' and 'A121' still land (G3)", () => {
  const away = { ...src, project: null, recent: project };
  assert.equal(paletteResults("estimate", away)[0].href, "/projects/county#estimate");
  assert.equal(paletteResults("proposal", away)[0].href, "/projects/county#proposal");
  assert.equal(paletteResults("A121", away).find((x) => x.group === "Sheets").href, "/projects/county/canvas?sheet=bid.pdf%2315");
  // there is no Takeoff tab any more: the canvas is the takeoff
  assert.ok(!paletteResults("takeoff", { ...src }).some((x) => x.id === "st:takeoff"));
  assert.ok(paletteResults("takeoff", { ...src }).some((x) => x.id === "st:canvas"));
});

console.log(`${pass} passed`);
