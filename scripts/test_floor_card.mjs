// The Floors & Rooms card (frontend/src/components/FloorModelPanel.jsx, lib/floorResult.js).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import * as F from "../frontend/src/lib/floorResult.js";
import { modelLockOf } from "../frontend/src/lib/modelLock.js";
import { checkFailed } from "../frontend/src/lib/modelCheck.js";

const panel = readFileSync(new URL("../frontend/src/components/FloorModelPanel.jsx", import.meta.url), "utf8");

// "Rooms ready" lists the rooms with name and SF and the total (bug 2026-12-15: only the count, "32 rooms", was shown)
const done = { state: "done", room_count: 3, total_sf: 1500.4,
  rooms: [{ name: "101", sf: 812.2 }, { name: "", sf: 400 }, { name: "103", sf: 288.2 }] };
const got = F.roomsSummary(done);
assert.deepEqual(got.rows, [{ name: "101", sf: "812 SF" }, { name: "Unnamed room", sf: "400 SF" }, { name: "103", sf: "288 SF" }]);
assert.equal(got.total, "· 1,500 SF");
assert.equal(got.more, 0);
const many = { state: "done", rooms: Array.from({ length: 32 }, (_, i) => ({ name: String(100 + i), sf: 10 })) };
const m = F.roomsSummary(many);
assert.equal(m.rows.length, 12);
assert.equal(m.more, 20);
assert.equal(m.total, "· 320 SF", "the total SF sums the rooms when the server sends none");
assert.deepEqual(F.roomsSummary({ state: "done", room_count: 0 }), { rows: [], more: 0, total: "" });
assert.match(panel, /roomsSummary\(preview, allRooms \? Infinity : 12\)/);
assert.match(panel, /data-testid="floor-model-rooms"/);
console.log("floor room list ok");

// The elapsed counter stops at the finish (bug 2026-12-15: 839 s shown for a run that finished in about 7 min): the card's
// own ticks count only while the job runs; a finished job shows the server's run time (finished - created)
assert.equal(F.floorElapsed({ state: "running", elapsed_seconds: 30 }, 5, true), 35);
assert.equal(F.floorElapsed({ state: "done", elapsed_seconds: 420 }, 419, false), 420, "no ticks after the finish");
assert.equal(F.floorElapsed({ state: "not_started" }, 3, false), null);
assert.match(panel, /floorElapsed\(status, tick, active\)/);
console.log("floor elapsed ok");

// A run refused for money shows only the lock (2026-12-15, as the HVAC card): a refusal for the card or the spending
// limit in any status reaches the card as the lock (backend floor_model._raise: kentucky_ai.PAID_REFUSAL_CODES), never
// as a looked-up sheet "Ready to find rooms on this sheet" with the refusal's words under it
const ready = { state: "not_started", sheet_id: "a.pdf#1", scale_set: true };
const cardLock = { code: "paid_feature_locked", feature: "hosted_models", reason: "payment_required", message: "Add a card first to run this model." };
assert.equal(F.floorCardState({ locked: cardLock, status: ready }), "locked", "a lock wins over the ready sheet it was refused on");
assert.equal(F.floorCardState({ locked: cardLock, status: { state: "done" }, error: "boom" }), "locked");
assert.equal(F.floorCardState({ locked: null, status: ready }), "status");
assert.equal(F.floorCardState({ locked: null, status: null, error: "Could not reach the floor model" }), "status");
assert.equal(F.floorCardState({}), "checking");
// what the server now answers for the refusal (402 paid_feature_locked) is read as the lock, on a run and on a look
const refused = Object.assign(new Error("Add a card first to run this model."), { status: 402, detail: cardLock, paidFeature: cardLock });
assert.equal(modelLockOf(refused)?.reason, "payment_required");
assert.equal(F.floorCardState({ locked: modelLockOf(refused), status: ready }), "locked");
// the old answer (a 409 with only words) was no lock: a look turned it into the ready line with those words under it
const old = Object.assign(new Error("Add a card first to run this model."), { status: 409, detail: "Add a card first to run this model." });
assert.equal(modelLockOf(old), null);
assert.equal(checkFailed(old, "").state, "not_started", "why the card read \"Ready to find rooms\" above the card words");
// the card renders from the state choice: the lock returns alone, the status block only for "status"
assert.match(panel, /if \(floorCardState\(fm\) === 'locked'\) return <PaidFeatureLocked/);
assert.match(panel, /\{floorCardState\(fm\) === 'status' \? \(/);
console.log("floor locked card ok");

// The add's done state (bug 2026-12-15): once the rooms landed the button reads "28 rooms on the sheet" from the add's
// own count and is not busy; busy belongs to the job whose add is in flight, never to the panel
const key = F.floorJobKey("p1", "a.pdf#1", { state: "done", job_id: "j1" });
assert.equal(key, "p1|a.pdf#1|j1");
assert.equal(F.floorJobKey("p1", "a.pdf#1", { state: "done" }), "p1|a.pdf#1|done");
assert.equal(F.roomsAddedCount({ proposed_count: 28, already_count: 0 }), 28);
assert.equal(F.roomsAddedCount({ proposed_count: 0, already_count: 28 }), 28, "a second add: the rooms already there");
assert.equal(F.roomsAddedCount({ proposed_count: 3, already_count: 25 }), 28);
assert.equal(F.roomsAddedCount({ proposed_count: 0, already_count: 0, status: "running" }), null);
assert.equal(F.roomsAddedCount(null), null);
assert.deepEqual(F.floorAddButton({ key }), { state: "ready", label: "Add rooms to sheet", disabled: false });
assert.deepEqual(F.floorAddButton({ busyKey: key, key }), { state: "busy", label: "Adding rooms…", disabled: true });
const landed = { key, count: F.roomsAddedCount({ proposed_count: 28 }) };
assert.deepEqual(F.floorAddButton({ busyKey: "", added: landed, key }), { state: "added", label: "28 rooms on the sheet", disabled: false },
  "the done state, still pressable as before (re-adding answers the rooms already there)");
assert.equal(F.floorAddButton({ busyKey: "p1|b.pdf#2|j9", added: landed, key }).state, "added", "another sheet's add never busies this card");
assert.equal(F.floorAddButton({ added: landed, key: "p1|a.pdf#1|j2" }).state, "ready", "a new job on the sheet is not the one added");
// the auto-add runs once per job, never again for a job whose rooms landed (an open from Run models resets only its guard)
const auto = { done: true, busy: false, watched: true, wantAutoRun: false, key, lastKey: "", added: null };
assert.equal(F.shouldAutoAdd(auto), true);
assert.equal(F.shouldAutoAdd({ ...auto, busy: true }), false);
assert.equal(F.shouldAutoAdd({ ...auto, lastKey: key }), false);
assert.equal(F.shouldAutoAdd({ ...auto, watched: false }), false, "a look at a finished sheet adds nothing by itself");
assert.equal(F.shouldAutoAdd({ ...auto, watched: false, wantAutoRun: true, added: landed }), false,
  "Run models on a sheet already added shows the done state, it does not run the add again");
assert.equal(F.shouldAutoAdd({ ...auto, watched: false, wantAutoRun: true }), true);
assert.equal(F.shouldAutoAdd({ ...auto, done: false }), false);
// the panel keys both states on the job and renders the button from floorAddButton
assert.match(panel, /floorAddButton\(\{ busyKey: proposingKey, added: landed, key: jobKey(, adding: serverAdd)?(, waiting: waitIndex)? \}\)/);
assert.match(panel, /if \(count\) setAdded\(\{ key, count, at: Date\.now\(\) \}\)/);
assert.match(panel, /setProposingKey\(\(k\) => \(k === key \? '' : k\)\)/);
assert.match(panel, /shouldAutoAdd\(\{/);
assert.doesNotMatch(panel, /takeOffBusy/);
console.log("floor add done state ok");

// "N more" only opens the room list (bug 2026-12-15): its own type="button" whose click toggles the list and stops there,
// never the add; the add button calls the add with no event
assert.equal(F.roomsSummary(many, Infinity).rows.length, 32);
assert.equal(F.roomsSummary(many, Infinity).more, 0);
const more = panel.match(/<button type="button" className="fm-line fm-more"[^>]*>/s)?.[0] || "";
assert.ok(more, "the \"N more\" line is its own button");
const onMore = panel.match(/data-testid="floor-model-rooms-more"\s*onClick=\{([^\n]*)\}>/)?.[1] || "";
assert.match(onMore, /e\.stopPropagation\(\)/);
assert.match(onMore, /setAllRooms\(\(v\) => !v\)/);
assert.doesNotMatch(onMore, /onTakeOff|propose|run\(/, "the toggle never adds rooms");
assert.match(panel, /roomsSummary\(preview, allRooms \? Infinity : 12\)/);
// the toggle sits in the room list, outside the actions row with the add button
const list = panel.indexOf('data-testid="floor-model-rooms"'), actions = panel.indexOf('className="fm-actions"');
assert.ok(list > 0 && panel.indexOf('floor-model-rooms-more') > list && panel.indexOf('floor-model-rooms-more') < actions);
assert.match(panel, /data-testid="floor-model-add"/);
console.log("floor rooms more toggle ok");

// A plan drawn twice on one sheet (QA 2026-12-15: the model traced both copies and the area came out about 2x): the card
// finds two groups of rooms with paper between them whose rooms pair up (same area ±3%, same shape, one shift), warns
// before the add, and adds the copy the person keeps
{
  const plan = [   // one floor plan, x 0.05-0.43 (boxes in the sheet's visual_norm frame)
    { name: "101", sf: 420, box: [0.05, 0.10, 0.20, 0.30] }, { name: "102", sf: 300, box: [0.20, 0.10, 0.31, 0.30] },
    { name: "103", sf: 250.5, box: [0.31, 0.10, 0.43, 0.25] }, { name: "104", sf: 96, box: [0.05, 0.30, 0.12, 0.38] },
    { name: "105", sf: 610, box: [0.12, 0.30, 0.43, 0.45] }, { name: "106", sf: 44, box: [0.31, 0.25, 0.36, 0.30] },
  ];
  const shift = (rooms, dx, dy, k = 1) => rooms.map((r) => ({ ...r, sf: Math.round(r.sf * k * 10) / 10,
    box: [r.box[0] + dx, r.box[1] + dy, r.box[2] + dx, r.box[3] + dy] }));
  // the model's areas wobble a little between the copies (within 3%), and it missed one small room in the second
  const twice = [...plan, ...shift(plan, 0.5, 0.02, 1.02).filter((r) => r.name !== "106")];
  const dup = F.duplicatePlan(twice);
  assert.ok(dup, "the plan drawn twice is found");
  assert.equal(dup.axis, "x");
  assert.deepEqual(dup.copies.map((c) => c.count), [6, 5]);
  assert.deepEqual(F.duplicatePlan([...twice, { ...twice[0], held: true }]), dup, "held details do not inflate the choice");
  assert.ok(dup.copies[0].box[2] < 0.5 && dup.copies[1].box[0] > 0.5, "each copy's box takes in only its own rooms");
  for (const r of plan) {
    const cx = (r.box[0] + r.box[2]) / 2, cy = (r.box[1] + r.box[3]) / 2, b = dup.copies[0].box;
    assert.ok(cx >= b[0] && cx <= b[2] && cy >= b[1] && cy <= b[3], `${r.name} is in the left copy`);
  }
  assert.equal(F.duplicatePlan(shift(twice, 0, 0).map((r) => ({ ...r, box: [r.box[1], r.box[0], r.box[3], r.box[2]] }))).axis, "y",
    "one copy above the other");
  const choices = F.duplicateChoices(dup);
  assert.deepEqual(choices.map((c) => c.label), ["Left copy", "Right copy", "Both copies"]);
  assert.equal(choices[0].detail, "6 rooms · 1,721 SF");
  assert.equal(choices[2].keep_box, null, "both: every room");
  assert.deepEqual(choices[1].keep_box, dup.copies[1].box);
  assert.equal(F.defaultCopy(dup), "0", "the copy with more rooms first");
  assert.equal(F.defaultCopy(null), "both");
  // the copy the person kept, remembered with the job (live 2026-12-16, ADU3: after the browser closed the card opened on
  // the top copy although "Bottom copy" was chosen, and the add pressed again put both copies on the sheet)
  const [a, b] = dup.copies;
  assert.equal(F.defaultCopy(dup, b.box), "1", "the kept copy, not the larger one");
  assert.equal(F.defaultCopy(dup, a.box), "0");
  // round 4 (live, A2-101): "Both copies" pre-selected put the floor on the sheet twice in one press; never the default
  assert.equal(F.defaultCopy(dup, null), "0", "both copies chosen once: the default is still one copy");
  const tagged = { ...dup, copies: [{ ...dup.copies[0], tags: 0 }, { ...dup.copies[1], tags: 4 }] };
  assert.equal(F.defaultCopy(tagged), "1", "the finish plan's copy, the one printing the schedule's room numbers");
  assert.equal(F.defaultCopy(tagged, tagged.copies[0].box), "0", "the copy the person kept still comes first");
  assert.equal(F.serverCopies({ copies: [{ box: [0, 0, 0.5, 1], count: 4, tags: 0 }, { box: [0.5, 0, 1, 1], count: 4, tags: 4 }] }).copies[1].tags, 4);
  assert.equal(F.defaultCopy(dup, undefined), "0", "nothing kept yet: the copy with more rooms");
  assert.match(panel, /defaultCopy\(duplicate, status\?\.keep_box\)/);
  // not a plan drawn twice
  assert.equal(F.duplicatePlan(plan), null, "one plan");
  assert.equal(F.duplicatePlan(plan.map(({ box, ...r }) => r)), null, "rooms without boxes (an older server)");
  assert.equal(F.duplicatePlan(null), null);
  assert.equal(F.duplicatePlan([...plan, ...shift(plan, 0.5, 0, 1.2)]), null, "areas 20% apart are not twins (an enlarged plan)");
  const other = [{ sf: 900, box: [0.55, 0.1, 0.75, 0.3] }, { sf: 120, box: [0.75, 0.1, 0.8, 0.2] }, { sf: 333, box: [0.55, 0.3, 0.7, 0.4] },
    { sf: 75, box: [0.7, 0.3, 0.74, 0.35] }, { sf: 510, box: [0.8, 0.1, 0.95, 0.3] }, { sf: 61, box: [0.74, 0.3, 0.78, 0.33] }];
  assert.equal(F.duplicatePlan([...plan, ...other]), null, "two different plans on one sheet");
  // identical units side by side share a party wall: no paper between them, so one building, not two copies
  const unit = [{ sf: 200, box: [0.1, 0.1, 0.2, 0.3] }, { sf: 150, box: [0.2, 0.1, 0.3, 0.25] }, { sf: 90, box: [0.2, 0.25, 0.3, 0.3] }];
  assert.equal(F.duplicatePlan([...unit, ...shift(unit, 0.2, 0)]), null, "a duplex of identical units");
  // a sheet that may show the plan twice is never added by itself: the person picks a copy first
  assert.equal(F.shouldAutoAdd({ ...auto, duplicate: true }), false);
  assert.match(panel, /duplicatePlan\(status\?\.rooms\)/);
  assert.match(panel, /tx\("This sheet may show the floor plan twice — check the area before adding"\)/);
  assert.match(panel, /api\.floorCvPropose\(projectId, sheet, keepBox[,)]/);
  assert.match(panel, /duplicate: !!duplicate/);
  console.log("floor plan drawn twice ok");
}

// After a reload (bug 2026-12-15): the card re-POSTed the add and sat on "Adding rooms…" for 14-23 s, then closed with a
// toast. The look says how many of the job's rooms an earlier add put on the sheet (on_sheet); the card shows the done
// state from it, and neither the watched run nor an open from Run models adds again
{
  const reloaded = { state: "done", job_id: "j1", on_sheet: 28 };
  const k = F.floorJobKey("p1", "a.pdf#1", reloaded);
  const l = F.landedFor({ added: null, status: reloaded, key: k });
  assert.deepEqual(l, { key: k, count: 28 });
  assert.deepEqual(F.floorAddButton({ added: l, key: k }), { state: "added", label: "28 rooms on the sheet", disabled: false });
  assert.equal(F.shouldAutoAdd({ done: true, wantAutoRun: true, key: k, added: l }), false, "no POST after a reload");
  assert.equal(F.landedFor({ added: null, status: { state: "done", job_id: "j1" }, key: k }), null, "nothing added yet");
  assert.equal(F.landedFor({ added: null, status: { state: "running", on_sheet: 5 }, key: k }), null);
  const own = { key: k, count: 30 };
  assert.equal(F.landedFor({ added: own, status: reloaded, key: k }), own, "this page's own add wins");
  assert.match(panel, /landedFor\(\{ added, status, key: jobKey, statusAt: fm\.statusAt \}\)/);
  assert.match(panel, /added: landed, duplicate: !!duplicate/);
  assert.match(panel, /if \(done && wantAutoRun && landed\?\.key === jobKey\)/);
  console.log("floor add remembered across a reload ok");
}

// Dismissed rooms (retest 2026-12-16): after "Dismiss all 17" the card still said "17 rooms on the sheet" and the rooms
// could not be added back. The look says how many of the job's rooms are still there (on_sheet, 0 when all went) and how
// many were dismissed; a look after this page's add wins over the add's own count; the card never puts dismissed rooms
// back by itself, and its own Add press does (backend floor_model_api._reopen_dismissed).
{
  const k = "p1|a.pdf|j1";
  const mine = { key: k, count: 17, at: 1000 };
  const after = { state: "done", job_id: "j1", on_sheet: 0, dismissed: 17 };
  assert.equal(F.landedFor({ added: mine, status: after, key: k, statusAt: 2000 }), null, "all dismissed: not on the sheet");
  assert.deepEqual(F.floorAddButton({ added: F.landedFor({ added: mine, status: after, key: k, statusAt: 2000 }), key: k }).label, "Add rooms to sheet");
  assert.equal(F.landedFor({ added: mine, status: after, key: k, statusAt: 500 }), mine, "a look from before the add is older");
  assert.deepEqual(F.landedFor({ added: mine, status: { ...after, on_sheet: 5, dismissed: 12 }, key: k, statusAt: 2000 }), { key: k, count: 5 });
  assert.equal(F.shouldAutoAdd({ done: true, wantAutoRun: true, key: k, dismissed: 17 }), false, "never put back by itself");
  assert.match(panel, /setAdded\(\{ key, count, at: Date\.now\(\) \}\)/);
  assert.match(panel, /useEffect\(\(\) => \{ if \(open && done && !busy\) run\(false\); \}, \[open\]\)/);
  assert.match(panel, /dismissed: Number\(status\?\.dismissed\) \|\| 0/);
  console.log("floor dismissed rooms ok");
}

// A floor taken off twice (retest 2026-12-16: an ADU's 17 rooms were added on both its finish plan and its floor plan,
// 1,418 SF for ~700 SF, and the card added them by itself). Before the add the look says what is already there; the card
// warns, waits for the person's press ("Add anyway"), and opens to ask when a watched run finishes.
{
  const run = { state: "done", job_id: "j2", room_count: 17, total_sf: 709 };
  assert.equal(F.floorOverlap(run), null, "nothing there: no question");
  assert.deepEqual(F.floorOverlap({ ...run, rooms_here: 4 }), { kind: "here", count: 4 });
  const other = { ...run, rooms_elsewhere: [{ sheet_id: "A2.pdf", label: "A-201", count: 17, sf: 709 }] };
  assert.deepEqual(F.floorOverlap(other), { kind: "elsewhere", sheet: "A-201", count: 17, sf: 709 });
  assert.equal(F.floorOverlap({ ...run, rooms_elsewhere: [{ label: "A-301", count: 40, sf: 2400 }] }), null, "another level is not asked about");
  assert.equal(F.floorOverlap({ ...run, rooms_elsewhere: [{ label: "A-201", count: 16, sf: 2000 }] }), null, "same count, far other area");
  assert.ok(F.floorOverlap({ ...run, rooms_elsewhere: [{ label: "A-201", count: 15 }] }), "no area known: the count decides");
  assert.equal(F.floorOverlap({ ...other, on_sheet: 17 }), null, "after the add: not asked again");
  assert.equal(F.overlapText(F.floorOverlap(other)),
    "A-201 already has 17 rooms (709 SF) from the model: it may be the same floor drawn again. Adding these would count it twice.");
  assert.equal(F.overlapText({ kind: "here", count: 4 }), "This sheet already has 4 floor areas. Adding the model's rooms may count the floor twice.");
  const k = "p1|b.pdf|j2";
  assert.equal(F.askBeforeAdd({ done: true, watched: true, key: k, needsChoice: true }), true, "a watched run opens the card to ask");
  assert.equal(F.askBeforeAdd({ done: true, watched: true, key: k, lastKey: k, needsChoice: true }), false, "asked once per job");
  assert.equal(F.askBeforeAdd({ done: true, watched: true, key: k, needsChoice: false }), false);
  assert.equal(F.shouldAutoAdd({ done: true, watched: true, key: k, duplicate: true }), false);
  assert.match(panel, /duplicate: !!duplicate \|\| !!overlap/, "never added by itself while the question stands");
  assert.match(panel, /needsChoice: !!duplicate \|\| !!overlap/);
  assert.match(panel, /tx\("Add anyway"\)/);
  assert.match(panel, /data-testid="floor-model-overlap"/);
  console.log("floor taken off twice ok");
}

// An add the browser left (live 2026-12-16, ADU3: closing the browser while the card said "Adding rooms" lost the add, and
// reopening the card ran it again next to the first). The add runs on the server; the look says it is under way and the
// reopened card shows it running, polls until it lands, and never adds again meanwhile.
{
  const k = "p1|adu3.pdf|j1";
  const look = { state: "done", job_id: "j1", adding: true };
  assert.equal(F.serverAdding(look), true);
  assert.equal(F.serverAdding({ state: "done" }), false);
  assert.equal(F.serverAdding({ state: "running", adding: true }), false, "only a finished job is added");
  assert.deepEqual(F.floorAddButton({ key: k, adding: true }), { state: "busy", label: "Adding rooms…", disabled: true });
  assert.equal(F.shouldAutoAdd({ done: true, watched: true, key: k, busy: true }), false);
  assert.match(panel, /const serverAdd = serverAdding\(status\)/);
  assert.match(panel, /floorAddButton\(\{ busyKey: proposingKey, added: landed, key: jobKey, adding: serverAdd(, waiting: waitIndex)? \}\)/);
  assert.match(panel, /busy: !!proposingKey \|\| serverAdd/, "never added by itself while the server adds");
  assert.match(panel, /if \(serverAdd( \|\| waitIndex)?\) return;/, "never asked again while the server adds");
  assert.match(panel, /setInterval\(\(\) => run\(false\), POLL_MS\)/);
  assert.match(panel, /const adding = state === 'done' && status\?\.adding === true;/, "the look is polled while the server adds");
  console.log("floor add on the server ok");
}

// A plan drawn twice read from the sheet's room numbers (live check 2026-12-16, A3-101: the finish plan's copy had living
// and kitchen as one room, the rooms did not pair up, and the card added both copies by itself, with no question).
{
  const look = { state: "done", copies: [{ box: [0, 0, 1, 0.48], count: 3, sf: 700 }, { box: [0, 0.48, 1, 1], count: 4, sf: 715 }] };
  const dup = F.serverCopies(look);
  assert.equal(dup.axis, "y");
  assert.deepEqual(F.duplicateChoices(dup).map((c) => c.label), ["Top copy", "Bottom copy", "Both copies"]);
  assert.equal(F.serverCopies({ state: "done" }), null);
  assert.equal(F.serverCopies({ copies: [{ box: [0, 0, 0.5, 1] }] }), null);
  assert.equal(F.serverCopies({ copies: [{ box: [0, 0, 0.5, 1], count: 2 }, { box: [0.5, 0, 1, 1], count: 2 }] }).axis, "x");
  assert.equal(F.shouldAutoAdd({ done: true, watched: true, key: "k", duplicate: true }), false, "never added by itself");
  assert.match(panel, /serverCopies\(status\) \|\| duplicatePlan\(status\?\.rooms\)/);
  assert.match(panel, /api\.floorCvPropose\(projectId, sheet, keepBox, !!duplicate && copy === 'both'\)/);
  assert.match(panel, /res\?\.status === 'choose_copy'/);
  console.log("floor plan drawn twice from the room numbers ok");
}

// Round 4 (live): run between "Done reading" and the drawing index being ready, every page read was refused and the
// card's add by itself put 9 unnamed rooms on the sheet with no copy question. The card waits while the look says the
// index is finishing: Add disabled with a note, nothing added or asked, the look polled until it is ready.
{
  const k = "p1|a2.pdf|j1";
  assert.equal(F.indexPending({ state: "done", index_pending: true }), true);
  assert.equal(F.indexPending({ state: "done" }), false);
  assert.deepEqual(F.floorAddButton({ key: k, waiting: true }), { state: "waiting", label: "Add rooms to sheet", disabled: true });
  assert.equal(F.floorAddButton({ key: k, waiting: true, adding: true }).state, "busy", "an add under way still shows busy");
  assert.match(panel, /if \(serverAdd \|\| waitIndex\) return;/, "nothing is added or asked while the index finishes");
  assert.match(panel, /adding: serverAdd, waiting: waitIndex/);
  assert.match(panel, /if \(!adding && !waitIndex\) return undefined;/, "the look is polled until the index is ready");
  assert.match(panel, /res\?\.status === 'index_pending'/);
  // round 5 (live): Add stayed disabled about 111 s after "Done reading" with no word of how long: the note says it
  assert.match(panel, /tx\("The drawing index is still finishing; this usually takes a minute or two\. The rooms can be added when it is ready\."\)/);
  console.log("floor card waits for the index ok");
}

// Round 5 (live): "5 rooms · 524 SF" was offered and 4 landed (514 SF), with no word why. The add says what it left out.
{
  assert.equal(F.leftOutText({}), "");
  assert.equal(F.leftOutText({ left_out: [{ room: "", sf: 9.6, why: "small untagged model piece" }] }),
    "1 piece the model traced was not added (10 SF): too small or not clearly a room.");
  assert.equal(F.leftOutText({ left_out: [{ sf: 6 }, { sf: 6.4 }] }),
    "2 pieces the model traced were not added (12 SF): too small or not clearly rooms.");
  assert.match(panel, /if \(leftOutText\(res\)\) toast\.info\(leftOutText\(res\)\)/);
  console.log("floor add says what it left out ok");
}

// Round 5 (live, A3-101): Bottom "2 GROUND FLOOR PLAN" (10 rooms) was pre-selected over Top "1 GROUND FLOOR FINISH PLAN"
// (9 rooms): both print the room numbers. The copy titled FINISH PLAN comes first.
{
  const look = { copies: [{ box: [0, 0, 1, 0.48], count: 9, tags: 10, finish_plan: true }, { box: [0, 0.48, 1, 1], count: 10, tags: 10, finish_plan: false }] };
  assert.equal(F.defaultCopy(F.serverCopies(look)), "0", "the finish plan, though the other copy has more rooms");
  assert.equal(F.defaultCopy(F.serverCopies(look), [0, 0.48, 1, 1]), "1", "the copy kept before still wins");
  console.log("floor card opens on the finish plan ok");
}


{
  const rooms = [{ box: [.1,.1,.2,.2], sf: 45 }, { box: [.1,.6,.2,.7], sf: 53 }, { box: [.5,.6,.6,.7], sf: 5, held: true }];
  const job = { rooms, room_count: 3, total_sf: 103, copies: [
    { box: [0,0,1,.5], count: 1, sf: 45 }, { box: [0,.5,1,1], count: 1, sf: 53 },
  ] };
  for (const [choice, expected] of [["0",[45]], ["1",[53]], ["both",[45,53]]]) {
    const view = F.floorCopyPreview(job, F.serverCopies(job), choice);
    assert.deepEqual(view.rooms.map(r => r.sf), expected);
    assert.equal(view.room_count, expected.length);
    assert.equal(view.total_sf, expected.reduce((a,b) => a+b));
  }
  assert.equal(job.room_count, 3);
}

{
  const top = [0,0,1,.5], bottom = [0,.5,1,1];
  const job = { copies: [{ box: top, sf: 145, count: 3 }, { box: bottom, sf: 158, count: 3 }],
    rooms: [
      { name: "Living", box: top, sf: 45 }, { name: "LIVING", box: bottom, sf: 58 },
      { name: "Living", box: bottom, sf: 101, held: true },
      ...[10,90].map(sf => ({ name: "CL", box: top, sf })),
      ...[90,10].map(sf => ({ name: "CL", box: bottom, sf })),
    ] };
  const compare = () => F.floorCopyDifference(job, F.serverCopies(job));
  assert.equal(compare(), "Copies differ by 13 SF. Check Living (45 vs 58 SF).");
  job.rooms[1].name = "";
  assert.equal(compare(), "Copies differ by 13 SF.");
  job.copies[1].sf = 145.2;
  assert.equal(compare(), "");
  assert.equal(F.floorCopyDifference(job, null), "");
}

const checkedPreview = F.checkedFloorPreview({ state: "done", room_count: 3, total_sf: 65,
  rooms: [{ name: "Bath", sf: 42 }, { sf: 6, held: true }] });
assert.equal(checkedPreview.room_count, 1);
assert.equal(checkedPreview.total_sf, 42);
assert.equal(F.roomsSummary(checkedPreview).rows.length, 1);
