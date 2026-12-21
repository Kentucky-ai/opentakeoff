// Node tests for the suite screen every computer-vision model plugs into (owner 2026-12-01): lib/cvSuite.js adapters
// (doors from the open-source lib/os/doorSuite.ts; windows, walls and floors from GET plan-models/<kind>), what "Add to
// estimate" makes, and the gates (doors free; the Kentucky AI models only for an account with them).
// Run: node scripts/test_cv_suite.mjs   — exits non-zero on any failure.
import { readFileSync } from "node:fs";
import { readDoorSchedule, readHardwareSets } from "../frontend/src/lib/os/doorSuite.ts";
import { doorsSuite, doorsView, doorReviewAnswers, dismissId, keepId, doorSetOrder, modelView, pageToFrac, suiteTakeoff, MISSING, DOOR_NEUTRAL, WALL_KIND_COLOR, typeColor, pct, band }
  from "../frontend/src/lib/cvSuite.js";
import { doorBoxNear, doorMarkBox, isDoorCondition } from "../frontend/src/lib/doorMarker.js";

let failed = 0;
const ok = (cond, name, detail = "") => {
  if (cond) console.log(`  ✓ ${name}`);
  else { failed++; console.error(`  ✗ ${name} ${detail}`); }
};

// the open-source suite's own fixture shapes (web/test/doorSuite.test.ts)
const run = (str, x, y, w = str.length * 5, h = 8) => ({ str, x, y, w, h });
function scheduleRuns() {
  const R = [run("DOOR SCHEDULE", 100, 40, 120, 14)];
  R.push(run("DOOR", 330, 60), run("FRAME", 520, 60), run("FIRE", 600, 64), run("HARDWARE", 640, 72));
  R.push(run("IDENTITY", 360, 72), run("IDENTITY", 520, 72), run("GLASS", 470, 72), run("RATIN", 600, 72));
  const y = 82;
  R.push(run("DOOR NO.", 100, y), run("FROM ROOM", 160, y), run("TO ROOM", 230, y), run("W", 300, y, 5), run("HT", 320, y, 10),
    run("TYPE", 350, y), run("MATL", 380, y), run("FINISH", 410, y), run("TYPE", 470, y), run("TYPE", 500, y), run("MATL", 530, y), run("FINISH", 560, y),
    run("G", 605, y, 5), run("SET NO.", 645, y));
  const rows = [
    ["100A", "VESTIBULE", "", "6'-0\"", "7'-0\"", "FG 2", "HM", "PT-3", "GL-4", "-", "HM", "PT-3", "0", "1"],
    ["101", "CONFERENCE", "HALLWAY", "3'-0\"", "7'-0\"", "F", "HM", "PT-3", "-", "-", "HM", "PT-3", "20 MIN", "3"],
    ["112", "TRAINING", "DISPATCH", "3'-0\"", "7'-0\"", "F", "HM", "PT-3", "-", "-", "HM", "PT-3", "0", "8"],
  ];
  const xs = [100, 160, 230, 296, 318, 350, 380, 410, 470, 500, 530, 560, 602, 655];
  rows.forEach((r, i) => r.forEach((v, j) => { if (v) R.push(run(v, xs[j], 96 + i * 10)); }));
  return R;
}
const door = (x, y, leaves = 1, extra = {}) => ({
  box: [x, y, x + 36 * leaves, y + 36], jambLine: [[x, y], [x + 36 * leaves, y]], pair: leaves > 1, stall: false, dashed: false, confidence: 1, doubts: [],
  leaves: Array.from({ length: leaves }, (_, k) => ({ hinge: [x + k * 72, y], radiusPt: 36, tip: [x + k * 72, y + 36], drawn: "curve", sweepDeg: 90, misfitPt: 0, jambFt: 0.4, strike: true, leaf: "drawn" })),
  ...extra,
});

console.log("doors (free: the open-source Doors suite)");
const s = readDoorSchedule(scheduleRuns());
const docs = { status: "done", schedule: { key: "a.pdf#2", rows: s.rows, box: s.box, w: 800, h: 600, types: [] },
  sets: readHardwareSets("08 71 00\nA. Set 8 (ham radio, 107): hinges.\nB. Set 1 (vestibule, 100A): hinges.\nC. Set 3 (corridor, 101): hinges.\n"), setsKey: "spec.pdf" };
const doors = [door(0, 0, 2), door(200, 0), door(400, 0), door(600, 0)];
const pt = (d) => ({ frame: [d.box[0] + 5, d.box[1] + 5], hardware: [d.box[0] + 8, d.box[1] + 8], leaves: d.leaves.map((l) => [l.hinge[0] + 4, l.hinge[1] + 10]) });
const readFree = { status: "done", sheet: "a.pdf", doors, withheld: [false, false, false, false], tone: [null, null, null, "gray"], marks: ["100A", "101", "112", null],
  ambiguous: {}, fpp: 1 / 9, rot: 0, w0: 1000, h0: 500, points: doors.map(pt) };
// paid: the Plan Indexer's door takeoff (tags located on the plan, schedule rows) — the Doors panel shows it (owner 2026-12-03)
const takeoff = { located: { "100A": [[0.03, 0.03]], "101": [[0.21, 0.03]], "112": [[0.41, 0.03]] }, existing: [], walkin: [],
  rows: { "100A": { mark: "100A", size: "6'-0\" x 7'-0\"", type: "FG 2", frame: "HM", material: "HM", hand: "LH" },
          "101": { mark: "101", size: "3'-0\" x 7'-0\"", type: "F", frame: "HM", material: "HM" },
          "112": { mark: "112", size: "3'-0\" x 7'-0\"", type: "F", frame: "HM", material: "HM" } } };
const read = { ...readFree, takeoff };
{
  // free: drawn doors only, no schedule matching (owner 2026-12-03)
  const fv = doorsView({ view: doorsSuite({ docs, read: readFree, answers: {}, sheetLabel: "A101" }), docs, read: readFree, answers: {}, sheetLabel: "A101", status: {} });
  ok(fv.summary.countText === "4 openings · 5 door leaves" && fv.summary.matched === 0 && fv.summary.matchedText === null, "free: every drawn door counted, nothing matched to a schedule", JSON.stringify(fv.summary));
  ok(fv.items.every((i) => i.rowText === null && i.source === "drawn on plan") && fv.rows.list.length === 0 && fv.rows.sheet === null, "free: no schedule rows, no schedule split");
}
{
  // paid: existing-to-remain rows are left out and say why
  const r2 = { ...readFree, takeoff: { ...takeoff, existing: ["112"] } };
  const e = doorsView({ view: doorsSuite({ docs, read: r2, answers: {}, sheetLabel: "A101" }), docs, read: r2, answers: {}, sheetLabel: "A101", status: {} });
  ok(e.summary.countText === "2 openings · 3 door leaves" && e.items[2].review === "existing" && /Existing to remain/.test(e.items[2].held), "an existing-to-remain door is left out, with its reason", JSON.stringify(e.items[2]));
}
const v = doorsSuite({ docs, read, answers: {}, sheetLabel: "A101" });
const dv = doorsView({ view: v, docs, read, answers: {}, sheetLabel: "A101", scheduleLabel: "A601", status: {} });
ok(dv.title === "Doors on A101" && dv.summary.countText === "3 openings · 4 door leaves" && dv.summary.matched === 3, "summary: openings, leaves and matched, as the open-source panel says it", JSON.stringify(dv.summary));
ok(dv.add.label === "Add 3 openings to estimate", "Add N openings to estimate", dv.add.label);
ok(JSON.stringify(doorSetOrder(docs)) === JSON.stringify(["1", "3", "8"]), "hardware sets in order: the spec's, then the schedule's");
ok(dv.items[3].color === DOOR_NEUTRAL, "an untagged door neutral");
ok(dv.items[3].status === "question" && dv.open.some((q) => q.kind === "untagged" && q.tag === "Door with no number"), "an untagged door waits for an answer (To review)");
ok(dv.items.every((i) => i.plan?.kind === "door" && i.plan.leaves.length >= 1 && i.plan.bbox.length === 4), "every door carries its swing for the plan");
ok(dv.rows.list.length === 0 && dv.rows.sheet === null, "doors open no Schedules drawer: each door shows its row inline (owner 2026-12-03)");
ok(dv.rows.tab === "Schedule" && dv.types.tab === "Hardware sets (3)" && dv.allTab === "All doors (4)", "tabs: To review / All doors / Hardware sets / Schedule");
{
  // the Doors panel's one list (review 2026-12-03): Keep / Dismiss on every door, the schedule row on each, held reasons
  const sv = { ...dv, sheet: "a.pdf" };
  ok(dv.items[0].rowText.startsWith("Schedule row 100A") && dv.items[0].review === "counted" && dv.items[3].review === "check" && !!dv.items[3].held,
    "each row says its schedule row, counted / needs a check, and why a door is held", JSON.stringify(dv.items[3]));
  const keep = doorReviewAnswers(sv, dv.items[3], "keep", {});
  ok(keep.some(([id, val]) => id === "untagged:3" && val === "Count it as a new door") && keep.some(([id, val]) => id === keepId("a.pdf", 3) && val === "Kept"),
    "Keep on an untagged door counts it", JSON.stringify(keep));
  const dis = doorReviewAnswers(sv, dv.items[0], "dismiss", {});
  const ans = Object.fromEntries(dis.filter(([, val]) => val));
  ok(ans[dismissId("a.pdf", 0)] === "Dismissed", "Dismiss writes the door's dismiss answer");
  const after = doorsSuite({ docs, read, answers: ans, sheetLabel: "A101" });
  const av = doorsView({ view: after, docs, read, answers: ans, sheetLabel: "A101", status: {} });
  ok(after.counts.openings === 2 && after.counts.leaves === 2 && av.items[0].review === "dismissed", "a dismissed door leaves the count", JSON.stringify(after.counts));
  ok(doorReviewAnswers(sv, dv.items[0], "dismiss", ans).some(([id, val]) => id === dismissId("a.pdf", 0) && val === ""), "Dismiss again undoes it");
  ok(dv.unplaced.length === 0 || dv.unplaced.every((r) => r.question.startsWith("unplaced:")), "a schedule row with no door can be dismissed from the list");
}
{
  // one marker for every counted door (review 2026-12-03)
  ok(doorMarkBox([0.1, 0.1, 0.1002, 0.1002], 1000, 1000, 14).every((v, i) => Math.abs(v - [93.1, 93.1, 107.1, 107.1][i]) < 1e-6),
    "a tiny hinge box grows to the minimum marker size about its centre");
  const boxes = [[0.5, 0.5, 0.52, 0.52], [0.1, 0.1, 0.12, 0.12]];
  ok(doorBoxNear([0.53, 0.51], boxes) === boxes[0], "a count on a door's tag moves onto the nearest door");
  ok(doorBoxNear([0.9, 0.9], boxes) === null, "a count with no door near stays where it was put");
  ok(isDoorCondition({ name: "Doors" }) && isDoorCondition({ finish_tag: "DR FRAME A" }) && !isDoorCondition({ name: "Floor tile", finish_tag: "PT-1" }), "door conditions by name or tag");
}
const card = dv.card("d0");
ok(card.title === "Door 100A" && card.elevation.leaves === 2 && card.details.some(([k, val]) => k === "Material" && val === "HM"), "a door's card: schedule row and pair elevation", JSON.stringify(card.details));
{
  const answered = doorsSuite({ docs, read, answers: { "untagged:3": "Count it as a new door" }, sheetLabel: "A101" });
  ok(answered.counts.openings === 4, "an answer counts the untagged door");
  const unplacedRead = { ...read, marks: ["100A", "101", null, null] };
  const v2 = doorsView({ view: doorsSuite({ docs, read: unplacedRead, answers: {}, sheetLabel: "A101" }), docs, read: unplacedRead, answers: {}, sheetLabel: "A101", status: {} });
  ok(v2.unplaced.length === 0, "a schedule row with no door is not listed on the Doors panel (rows show inline on their doors)");
}
ok(JSON.stringify(pageToFrac({ rot: 90, w0: 100, h0: 50 }, [10, 20])) === JSON.stringify([30 / 50, 10 / 100]), "a door read on an unrotated page lands where the rotated sheet shows it");

console.log("Add to estimate");
{
  const marks = suiteTakeoff({ kind: "doors", reads: { "a.pdf": read }, view: { ...dv, sheet: "a.pdf" } });
  const tags = marks.map((m) => m.tag);
  ok(tags.filter((t) => t.startsWith("DR FRAME")).length === 3 && tags.filter((t) => t.startsWith("DR LEAF")).length === 4, "a frame per opening, a leaf per door leaf", JSON.stringify(tags));
  ok(marks.every((m) => m.measure === "count" && m.verts_norm[0][0] <= 1), "count marks in sheet fractions (hardware sets come with the schedule's set column, not read by the takeoff yet)");
}

const windows = {
  kind: "windows", linking: "schedule", sheets: ["a.pdf"],
  windows: [
    { id: "window:a.pdf:0", sheet: "a.pdf", box: [0.1, 0.1, 0.12, 0.11], kind: "window", mark: "A", via: "tag", score: 0.93, width_ft: 3 },
    { id: "window:a.pdf:1", sheet: "a.pdf", box: [0.3, 0.1, 0.38, 0.11], kind: "storefront", mark: "SF1", via: "tag", score: 0.81, width_ft: 12 },
    { id: "window:a.pdf:2", sheet: "a.pdf", box: [0.5, 0.1, 0.52, 0.11], kind: "window", mark: null, score: 0.31, width_ft: 3 },
  ],
  types: [{ mark: "A", type: "FIXED", size: "3'-0\" x 4'-0\"", found: 1, scheduled_qty: 1, row_sheet: "a.pdf#2", row_box: [0.1, 0.2, 0.5, 0.21] },
    { mark: "B", type: "CASEMENT", size: "2'-0\" x 4'-0\"", found: 0, row_sheet: "a.pdf#2", row_box: [0.1, 0.22, 0.5, 0.23] },
    { mark: "SF1", type: "STOREFRONT", size: "12'-0\" x 9'-0\"", found: 1, row_sheet: "a.pdf#2", row_box: [0.1, 0.24, 0.5, 0.25] }],
  totals: {}, questions: [{ id: "schedule:B", kind: "schedule_only", mark: "B", text: "B?" }, { id: "window:a.pdf:2", kind: "plan_only", window_id: "window:a.pdf:2", text: "low" }],
};
console.log("windows (the Kentucky AI window model)");
{
  const w = modelView({ kind: "windows", suite: windows, sheet: "a.pdf", sheetLabel: "A101", labelOf: (k) => (k === "a.pdf#2" ? "A601" : k) });
  ok(w.summary.countText === "3 windows (1 storefront)" && w.summary.matched === 2 && w.summary.matchedText === "match the window schedule", "summary: windows, storefront, matched", JSON.stringify(w.summary));
  ok(w.add.label === "Add 3 windows to estimate", "Add N windows to estimate");
  ok(w.rows.sheet === "a.pdf#2" && w.rows.source === "A601" && w.rows.list.find((r) => r.key === "B").color === MISSING, "the window schedule rows boxed on their sheet; a row with no window dashed amber");
  ok(w.unplaced.map((r) => r.key).join() === "B", "scheduled, not located: listed under All windows");
  ok(w.items[0].cells[2] === "93%" && w.items[2].dim && w.items[2].status === "question", "every window shows the model's confidence; a low one is asked about");
  ok(w.card("window:a.pdf:1").details.some(([k, val]) => k === "Confidence" && val === "81% · high"), "the card names the confidence and its band");
  const marks = suiteTakeoff({ kind: "windows", view: { ...w, sheet: "a.pdf" } });
  ok(marks.length === 3 && marks.every((m) => m.measure === "count") && marks[0].tag === "WIN A", "one count mark per non-dismissed window, even when a review question stays open", JSON.stringify(marks.map((m) => m.tag)));
}

console.log("walls and floors (LF, SF)");
{
  const walls = { kind: "walls", linking: "types", sheets: ["a.pdf"],
    walls: [{ id: "wall:a.pdf:0", sheet: "a.pdf", points: [[0.1, 0.5], [0.4, 0.5]], outline: [[0.1, 0.49], [0.4, 0.49], [0.4, 0.51], [0.1, 0.51]], kind: "interior", type: "WT-1", via: "note", score: 0.9, length_ft: 40 },
      { id: "wall:a.pdf:1", sheet: "a.pdf", points: [[0.1, 0.6], [0.4, 0.6]], kind: "exterior", type: null, score: 0.8, length_ft: 60, drawn_ft: 48, length_matched: false }],
    types: [{ label: "WT-1", text: "3-5/8\" STUD", lf: 40, runs: 1, legend_sheet: "a.pdf#3", legend_box: [0.1, 0.1, 0.2, 0.12], default_for: "interior" },
      { label: "WT-2", text: "6\" STUD", lf: 0, runs: 0, legend_sheet: "a.pdf#3", legend_box: [0.1, 0.13, 0.2, 0.15] }], totals: {}, questions: [] };
  const w = modelView({ kind: "walls", suite: walls, sheet: "a.pdf", sheetLabel: "A101" });
  ok(w.summary.countText === "2 wall runs · 100 LF" && w.add.label === "Add 100 LF to estimate", "wall runs and LF; Add N LF to estimate (no faces read: no mode switch)", w.summary.countText);
  ok(w.items[1].color === WALL_KIND_COLOR.exterior && w.items[0].color === typeColor("WT-1", ["WT-1", "WT-2"]) && WALL_KIND_COLOR.interior !== MISSING,
    "a wall with no type is coloured by its kind (exterior blue, interior teal), not one grey; a typed wall keeps its type colour");
  ok(w.rows.tab === "Legend" && w.rows.sheet === "a.pdf#3" && w.rows.list.find((r) => r.key === "WT-2").color === MISSING, "the wall-type legend boxed per type; a type with no run dashed amber");
  ok(w.items[0].plan.outline?.length === 4 && !w.items[1].plan.outline, "a wall the model outlined is drawn as its outline");
  // triage 2026-12-02: a wall typed only by the set's default note is said apart from a tagged one ("34 match the wall
  // type legend" was S6B laid on every untagged interior wall)
  ok(w.summary.matched === 1 && w.summary.matchedText === "typed: 0 by their tag, 1 by the default note (WT-1)", "typed by tag vs by the default note", w.summary.matchedText);
  const tagged = modelView({ kind: "walls", suite: { ...walls, walls: walls.walls.map((x) => ({ ...x, via: x.type ? "tag" : x.via })) }, sheet: "a.pdf", sheetLabel: "A101" });
  ok(tagged.summary.matchedText === "match the wall type legend", "all typed by their tag: the plain wording");
  const m = suiteTakeoff({ kind: "walls", view: { ...w, sheet: "a.pdf" } });
  ok(m.length === 2 && m[0].measure === "linear" && m[0].tag === "WALL WT-1" && m[1].tag === "WALL UNTYPED", "a linear run per wall, on its type's condition");
  ok(!m.some((x) => x.lengthOff) && !w.card("wall:a.pdf:1").details.some(([k]) => k === "Drawn line"),
    "no 'drawn line differs from the model's length' flag any more (Michael 2026-12-01: it fired on almost every wall)");
  // a connected run measured whole, its faces kept: centreline adds every branch, Faces adds both faces; an untyped wall
  // with an open question still goes in (Michael 2026-12-01: with no legend linked Add added nothing)
  const net = { ...walls, walls: [{ id: "wall:a.pdf:2", sheet: "a.pdf", points: [[0.1, 0.5], [0.5, 0.5]], kind: "interior", type: null, score: 0.9,
    length_ft: 70, faces_ft: 150, branches: [[[0.1, 0.5], [0.5, 0.5]], [[0.3, 0.5], [0.3, 0.7]]],
    faces: [[[0.1, 0.49], [0.5, 0.49], [0.5, 0.51], [0.1, 0.51], [0.1, 0.49]]] }],
    questions: [{ id: "untyped:a.pdf", kind: "untyped", wall_id: "wall:a.pdf:2" }] };
  const c = modelView({ kind: "walls", suite: net, sheet: "a.pdf", sheetLabel: "A101" });
  const mc = suiteTakeoff({ kind: "walls", view: { ...c, sheet: "a.pdf" } });
  ok(c.wallMode === "centreline" && c.add.label === "Add 70 LF of wall centreline" && mc.length === 2 && mc.every((x) => x.tag === "WALL UNTYPED"),
    "centreline: one run per branch of the network, an untyped wall included", JSON.stringify(mc.map((x) => x.tag)));
  const fw = modelView({ kind: "walls", suite: net, sheet: "a.pdf", sheetLabel: "A101", wallMode: "faces" });
  const mf = suiteTakeoff({ kind: "walls", view: { ...fw, sheet: "a.pdf" } });
  ok(fw.add.label === "Add 150 LF of wall faces" && mf.length === 1 && mf[0].tag === "WALL FACES UNTYPED", "faces: the wall's faces as runs");
  const h = modelView({ kind: "walls", suite: { ...net, types: [{ label: "WT-1", height_ft: 10, height_status: "carried" }] }, sheet: "a.pdf", sheetLabel: "A101", answers: { wall_height: "9" } });
  ok(h.wallHeight === 9 && h.heightFrom === "yours" && h.wallSf === 630 && suiteTakeoff({ kind: "walls", view: { ...h, sheet: "a.pdf" } })[0].height_ft === 9,
    "the wall height (yours over the legend's carried one) gives wall area and rides on the added runs");
  const floors = { kind: "floors", linking: "finishes", sheets: ["a.pdf"],
    floors: [{ id: "floor:a.pdf:0", sheet: "a.pdf", points: [[0.1, 0.1], [0.3, 0.1], [0.3, 0.3], [0.1, 0.3]], kind: "floor", type: "CPT-1", via: "room", score: 0.88, area_sf: 240 }],
    types: [{ label: "CPT-1", sf: 240, areas: 1 }], totals: {}, questions: [] };
  const f = modelView({ kind: "floors", suite: floors, sheet: "a.pdf", sheetLabel: "A101" });
  ok(f.summary.countText === "1 floor areas · 240 SF" && f.add.label === "Add 240 SF to estimate" && suiteTakeoff({ kind: "floors", view: { ...f, sheet: "a.pdf" } })[0].measure === "area", "floor areas in SF; an area per floor");
}
ok(pct(0.918) === "92%" && band(0.6) === "medium" && band(0.4) === "low" && band(undefined) === null, "confidence: percent and band");

console.log("the gates and the canvas");
{
  const cv = readFileSync(new URL("../frontend/src/components/CvSuite.jsx", import.meta.url), "utf8");
  // Michael 2026-12-04: the door suite (boxes, review, schedule match) is paid like the others; the free path is the
  // Assistant's door finding and the drawn-door reader, not the suite screen
  ok(/const on = !!active && !!projectId && !!features\.hosted_models && !!added\[kind\];/.test(cv) && !/const paid = kind !== "doors"/.test(cv), "every suite, doors included, needs the company's Kentucky AI models, and only a model the company added is offered");
  ok(/api\.doorSuiteDocs\(projectId\)/.test(cv) && /api\.doorSuiteSheet\(projectId, key\)/.test(cv), "doors read through the free open-source readers (canvas/door-suite)");
  ok(!/AddFeatureAction/.test(cv), "no upsell buttons on the suite screen");
  const panel = readFileSync(new URL("../frontend/src/components/CvSuitePanel.jsx", import.meta.url), "utf8");
  for (const t of ["Close the schedule", "Checked", "Needs a look", "To review ({{n}})", "nothing left to answer"]) ok(panel.includes(`"${t}"`), `the panel says "${t}"`);
  const canvas = readFileSync(new URL("../frontend/src/pages/TakeoffCanvas.jsx", import.meta.url), "latin1");
  ok(/<CvSuiteOverlay suite=\{cvSuite\}/.test(canvas) && /<CvSuiteDock suite=\{cvSuite\}/.test(canvas), "the canvas draws the suite on the plan and docks its panel");
  ok(/overlay=\{cvSuite\?\.view\?\.rows\?\.sheet && refKeyLive === cvSuite\.view\.rows\.sheet/.test(canvas), "the schedule split below the plan boxes the rows");
  ok(!/kind: "floors"/.test(canvas) && !/isFloorsTrade|\["floors"\]/.test(cv) && /return \[\.\.\.\(isDoorsTrade\(pkg\) \? \["doors"\] : \[\]\), \.\.\.\(isWindowsTrade\(pkg\) \? \["windows"\] : \[\]\), \.\.\.\(isWallsTrade\(pkg\) \? \["walls"\] : \[\]\)\];/.test(cv),
    "no floors suite yet: no trade opens one and the canvas mounts none (owner 2026-12-01)");
  ok(/function addSuiteToEstimate\(s\)/.test(canvas) && /dispatchShape\(\{ type: "add", shapes: add \}, \{ base \}\)/.test(canvas), "Add to estimate puts the takeoff on the canvas in undo steps");
  const os = readFileSync(new URL("../frontend/src/lib/os/doorSuite.ts", import.meta.url), "utf8");
  ok(/^\/\/ The Doors suite's reading of a plan set/.test(os), "the open-source lib/os/doorSuite.ts, verbatim");
}

// a takeoff sheet (Plan Indexer on): an existing-to-remain row with only a number and the remark is still the door's
// schedule row, left out of the openings; Keep / Dismiss settle a door's question; "need your answer" = cards to check
{
  const door = (x) => ({ box: [x, 100, x + 54, 154], jambLine: [[x, 100], [x + 54, 100]], pair: false, stall: false, dashed: false,
    leaves: [{ hinge: [x, 100], radiusPt: 54, tip: [x, 154], drawn: "curve", sweepDeg: 90, misfitPt: 0, jambFt: 3, strike: true, leaf: "drawn" }], confidence: 1, doubts: [] });
  const xs = [100, 300, 500, 700];
  const sheet = "plan.pdf#1";
  const read = { status: "done", sheet, reader: "t", doors: xs.map(door), withheld: xs.map(() => false), tone: xs.map(() => null), rot: 0, w0: 1000, h0: 1000,
    fpp: 1 / 18, marks: xs.map(() => null), ambiguous: {}, points: xs.map(() => null),
    takeoff: { rows: { 2: { mark: "2", type: "B", size: "3'-0\" x 7'-0\"", frame: "H.M.", material: "WD.", hand: "LH" } },
      located: { 1: [[0.127, 0.127]], 2: [[0.327, 0.127]] }, existing: ["1"], walkin: [] } };
  const build = (answers) => { const v = doorsSuite({ docs: null, read, answers, sheetLabel: "A1" }); return doorsView({ view: v, docs: null, read, answers, sheetLabel: "A1" }); };
  let v = build({});
  const d1 = v.items.find((i) => i.mark === "1");
  ok(d1 && d1.review === "existing" && /Schedule row 1/.test(d1.rowText) && /existing to remain/.test(d1.rowText) && /Existing to remain/.test(d1.held),
    "an existing-to-remain door is matched to its schedule row and left out", JSON.stringify(d1 && [d1.review, d1.rowText, d1.held]));
  ok(v.add.n === 1, "the existing door is not an opening to add", String(v.add.n));
  const checks = () => v.items.filter((i) => i.review === "check").length;
  ok(v.open.length === 2 && checks() === 2, "need your answer = the cards marked Needs a check", `${v.open.length}/${checks()}`);
  v = build({ [keepId(sheet, 0)]: "Kept", [keepId(sheet, 1)]: "Kept", [keepId(sheet, 3)]: "Kept" });
  // an existing-to-remain door is out of the new count until the person keeps it: Keep is their override and counts it (#1095)
  ok(v.items.find((i) => i.mark === "1").review === "kept", "Keep on an existing-to-remain door counts it (the person's override)");
  ok(v.open.length === 1 && checks() === 1 && v.items.find((i) => i.index === 3).review === "kept", "Keep settles a door's question", `${v.open.length}/${checks()}`);
  ok(v.add.n === 3, "a kept untagged door is counted, and so is the kept existing-to-remain door", String(v.add.n));
  const panel = readFileSync(new URL("../frontend/src/components/CvSuitePanel.jsx", import.meta.url), "utf8");
  ok(/data-testid="cv-need-answer"/.test(panel) && /i\.review === "check"/.test(panel), "the need-your-answer tile filters the door list to its cards");
  ok(/export function groupItemsByTiles/.test(panel) && /data-testid="cv-tile-grid"/.test(panel) && /data-testid="cv-tile-keep-next"/.test(panel),
    "16-tile (4x4) area review grid and Keep tile & next action are wired in CvSuitePanel");
}


if (failed) { console.error(`\n${failed} failed`); process.exit(1); }
console.log("\nall passed");
